from decimal import Decimal as D
import json
import unittest
from pathlib import Path
import tempfile
from urllib.error import HTTPError
from unittest.mock import patch

from signaltrading.candles import Candle
from signaltrading.weekly_backtest import DAY, RateLimited, account, cached, context, main, select_days, trade_path


def bar(i, opening="100", high="100.5", low="99.5", close="100"):
    return Candle("TESTUSDT", "1m", i*60000, (i+1)*60000,
                  *map(D, (opening, high, low, close, "1")))


class WeeklyTests(unittest.TestCase):
    def test_explicit_tradifi_case_study(self):
        contract = {"symbol": "MVLLUSDT", "status": "TRADING", "contractType": "TRADIFI_PERPETUAL",
                    "quoteAsset": "USDT", "marginAsset": "USDT", "underlyingType": "EQUITY"}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)/"report.json"
            with patch("sys.argv", ["weekly_backtest", "--symbol", "MVLLUSDT", "--output", str(output),
                                    "--cache", str(Path(directory)/"cache")]), patch(
                    "signaltrading.weekly_backtest.request_json", side_effect=[
                        {"serverTime": 10*DAY}, {"symbols": [contract]}]), patch(
                    "signaltrading.weekly_backtest.get_rows", return_value=[]), patch(
                    "signaltrading.weekly_backtest.cached", return_value=[]), patch("builtins.print"):
                main()
            result = json.loads(output.read_text())
            self.assertEqual(result["instrument_metadata"]["MVLLUSDT"]["contractType"], "TRADIFI_PERPETUAL")

    def test_single_symbol_does_not_fetch_market_daily_ranking(self):
        contract = {"symbol": "FIGHTUSDT", "status": "TRADING", "contractType": "PERPETUAL",
                    "quoteAsset": "USDT", "marginAsset": "USDT", "underlyingType": "COIN",
                    "onboardDate": 1}
        with tempfile.TemporaryDirectory() as directory:
            output, cache = Path(directory)/"report.json", Path(directory)/"cache"
            with patch("sys.argv", ["weekly_backtest", "--symbol", "FIGHTUSDT", "--output", str(output),
                                    "--cache", str(cache)]), patch(
                    "signaltrading.weekly_backtest.request_json", side_effect=[
                        {"serverTime": 10*DAY}, {"symbols": [contract]}]), patch(
                    "signaltrading.weekly_backtest.get_rows", return_value=[]) as rows, patch(
                    "signaltrading.weekly_backtest.cached", return_value=[]), patch("builtins.print"):
                main()
            self.assertEqual([call.args[1] for call in rows.call_args_list], ["1m", "1m"])
            self.assertEqual(json.loads(output.read_text())["selection_mode"], "user_selected_case_study")

    def test_rate_limit_stops_without_retry_or_cache(self):
        error = HTTPError("https://fapi.binance.com", 429, "rate limit", {"Retry-After": "60"}, None)
        with tempfile.TemporaryDirectory() as directory:
            with patch("signaltrading.weekly_backtest.time.sleep"), patch(
                    "signaltrading.weekly_backtest.request_json", side_effect=error) as request:
                with self.assertRaises(RateLimited):
                    cached("/fapi/v1/klines", {}, Path(directory))
                self.assertEqual(request.call_count, 1)
                self.assertEqual(list(Path(directory).iterdir()), [])

    def test_ranking_uses_previous_day_not_future_winner(self):
        daily = {"A": [[0, "100", 0, 0, "120"], [DAY, "120", 0, 0, "60"]],
                 "B": [[0, "100", 0, 0, "110"], [DAY, "110", 0, 0, "300"]]}
        self.assertEqual(select_days(daily, DAY, 2*DAY, top=1)[DAY][0]["symbol"], "A")

    def test_context_ignores_incomplete_aggregate(self):
        bars = [bar(i, high="101", close="101" if i == 9 else "100") for i in range(14)]
        self.assertEqual(context(bars, 13, 5), "UP")
        bars[13] = bar(13, "100", "200", "99", "199")
        self.assertEqual(context(bars, 13, 5), "UP")
        self.assertEqual(context(bars[:8], 7, 15), "UNKNOWN")

    def test_forced_close_wins_ambiguous_target(self):
        bars = [bar(i) for i in range(35)]
        bars[2] = bar(2, "100", "103", "99.5", "101")
        marks = {i*60000: [i*60000, "100", "101", "95"] for i in range(35)}
        signal = {"side": "long", "stop": "99", "trigger": "100", "decision_ms": 60000}
        trade, error = trade_path(bars, 0, signal, marks, [], 35*60000, D(0), D(0))
        self.assertIsNone(error)
        self.assertEqual(trade["reason"], "forced_close_proxy")
        self.assertEqual(D(trade["net_notional_return"]), D("-.04"))

    def test_funding_is_charged_on_notional(self):
        bars = [bar(i) for i in range(35)]
        marks = {i*60000: [i*60000, "100", "101", "99"] for i in range(35)}
        signal = {"side": "long", "stop": "99", "trigger": "100", "decision_ms": 60000}
        funding = [{"fundingTime": 3*60000, "fundingRate": ".001", "markPrice": "100"}]
        trade, _ = trade_path(bars, 0, signal, marks, funding, 35*60000, D(0), D(0))
        self.assertEqual(D(trade["net_notional_return"]), D("-.001"))

    def test_compounding_and_single_account_occupancy(self):
        signal = {"side": "long", "symbol": "TESTUSDT", "decision_ms": 60000,
                  "context_5m": "UP", "context_15m": "UP"}
        trade = {"entry_ms": 120000, "exit_ms": 300000,
                 "net_notional_return": ".01", "reason": "target"}
        with patch("signaltrading.weekly_backtest.trade_path", return_value=(trade.copy(), None)):
            result = account([([], 0, signal), ([], 0, signal)], {"TESTUSDT": {}},
                             {"TESTUSDT": []}, 0, DAY)
        self.assertEqual(D(result["final_vnd"]), D("10500000"))
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["rejected"]["ACCOUNT_OCCUPIED"], 1)

    def test_short_context_rejects_uptrend(self):
        signal = {"side": "short", "symbol": "TESTUSDT", "decision_ms": 60000,
                  "context_5m": "UP", "context_15m": "UP"}
        result = account([([], 0, signal)], {}, {}, 0, DAY, aligned=True)
        self.assertEqual(result["trades"], 0)
        self.assertEqual(result["rejected"]["CONTEXT_NOT_ALIGNED"], 1)


if __name__ == "__main__":
    unittest.main()