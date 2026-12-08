import asyncio
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from signaltrading.candles import CandleGap
from signaltrading.m1_watch import AlertStore, Scanner, monitor, preview, render, universe
from signaltrading.notifications import deliver_one
from test_m1_pullback import bar


META = {"tick": D(".01"), "step": D(".01"), "minimum": D(".01"),
        "max_quantity": D(1000), "min_notional": D(5)}


class WatchTests(unittest.TestCase):
    def test_monitor_once_completes_without_network_or_telegram(self):
        with tempfile.TemporaryDirectory() as directory:
            args = SimpleNamespace(telegram=False, experimental_watch=False,
                     env_file=None, symbols=["TESTUSDT"], top=1, mode="break",
                     equity=D(128), output=Path(directory), once=True, duration=1)
            with patch("signaltrading.m1_watch.request_json", return_value={}), \
                 patch("signaltrading.m1_watch.universe", return_value={"TESTUSDT": META}), \
                 patch("signaltrading.m1_watch.scan_cycle", return_value=[]), \
                 patch("builtins.print"):
                self.assertEqual(asyncio.run(monitor(args)), 1)
            self.assertTrue((Path(directory)/"status.jsonl").exists())
            self.assertTrue((Path(directory)/"sessions.jsonl").exists())

    def test_telegram_requires_explicit_experimental_opt_in_before_network(self):
        args = SimpleNamespace(telegram=True, experimental_watch=False)
        with patch("signaltrading.m1_watch.request_json") as fetch:
            with self.assertRaisesRegex(ValueError, "experimental"):
                asyncio.run(monitor(args))
            fetch.assert_not_called()

    def signal(self):
        return {"setup_id": "fixture", "symbol": "TESTUSDT", "decision_ms": 60000,
                "expires_ms": 90000, "direction": 1, "side": "long", "mode": "break",
                "trigger": "100", "stop": "98", "target": "106", "atr": "10", "pattern": "pin_bar"}

    def quote(self):
        return {"symbol": "TESTUSDT", "time": 61000, "bidPrice": "99.99", "askPrice": "100.01",
                "bidQty": "100", "askQty": "100"}

    def test_preview_and_no_live_eligibility(self):
        ready, reason = preview(self.signal(), self.quote(), META, 62000, D(128))
        self.assertIsNone(reason)
        self.assertFalse(ready["execution_eligible"])
        self.assertIn("WATCH_ONLY", render(ready))
        self.assertLessEqual(ready["paper"]["stressed_loss"], D("1.28"))

    def test_expiry_stale_spread_drift(self):
        self.assertEqual(preview(self.signal(), self.quote(), META, 90000, D(128))[1], "EXPIRED")
        self.assertEqual(preview(self.signal(), self.quote(), META, 65000, D(128))[1], "STALE_QUOTE")
        q = {**self.quote(), "askPrice": "101"}
        self.assertEqual(preview(self.signal(), q, META, 62000, D(128))[1], "WIDE_SPREAD")
        q = {**self.quote(), "bidPrice": "100.99", "askPrice": "101"}
        self.assertEqual(preview(self.signal(), q, META, 62000, D(128))[1], "PRICE_MOVED")

    def test_warmup_never_returns_historical_signal_and_gap_blocks(self):
        scanner = Scanner({"TESTUSDT": META})
        self.assertIsNone(scanner.update("TESTUSDT", [bar(i) for i in range(350)], 350*60000))
        self.assertIsNone(scanner.engines["TESTUSDT"].setup)
        with self.assertRaises(CandleGap):
            scanner.update("TESTUSDT", [bar(351)], 352*60000)
        self.assertNotIn("TESTUSDT", scanner.engines)

    def test_revised_closed_tail_is_audited_and_blocks(self):
        scanner = Scanner({"TESTUSDT": META})
        bars = [bar(i) for i in range(350)]
        scanner.update("TESTUSDT", bars, 350*60000)
        bars[-1] = replace(bars[-1], volume=D(11))
        with self.assertRaisesRegex(CandleGap, "CLOSED_BAR_CONFLICT.*incoming.*previous"):
            scanner.update("TESTUSDT", bars, 350*60000)
        self.assertNotIn("TESTUSDT", scanner.engines)

    def test_durable_dedup_and_expired_not_sent(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory)/"watch.sqlite3"
            store = AlertStore(db)
            self.assertTrue(store.put(self.signal(), "WATCH_ONLY", ("123",)))
            self.assertFalse(store.put(self.signal(), "WATCH_ONLY", ("123",)))
            calls = []
            async def execute():
                return await deliver_one(store, "unused", ("123",), now_ms=90000,
                    send=lambda *args: calls.append(args))
            self.assertIsNone(asyncio.run(execute()))
            self.assertFalse(calls)
            store.close()
            store = AlertStore(db)
            self.assertFalse(store.put(self.signal(), "WATCH_ONLY", ("123",)))
            store.close()

    def test_delivery_accepted_once_and_unknown_not_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AlertStore(Path(directory)/"watch.sqlite3")
            store.put(self.signal(), "WATCH_ONLY", ("123",))
            calls = []
            def send(*args):
                calls.append(args)
                return {"status": "API_ACCEPTED", "message_id": 7}
            async def execute():
                first = await deliver_one(store, "unused", ("123",), now_ms=62000, send=send)
                second = await deliver_one(store, "unused", ("123",), now_ms=63000, send=send)
                return first, second
            self.assertEqual(asyncio.run(execute()), ("API_ACCEPTED", None))
            self.assertEqual(len(calls), 1)
            store.put({**self.signal(), "setup_id": "second"}, "WATCH_ONLY", ("123",))
            async def unknown():
                first = await deliver_one(store, "unused", ("123",), now_ms=62000,
                                          send=lambda *args: {"status": "DELIVERY_UNKNOWN"})
                second = await deliver_one(store, "unused", ("123",), now_ms=63000, send=send)
                return first, second
            self.assertEqual(asyncio.run(unknown()), ("DELIVERY_UNKNOWN", None))
            self.assertEqual(len(calls), 1)
            store.close()

    def test_universe_ranks_volume_not_future_returns(self):
        filters = [{"filterType": "PRICE_FILTER", "tickSize": ".01"},
                   {"filterType": "LOT_SIZE", "stepSize": ".01", "minQty": ".01", "maxQty": "1000"},
                   {"filterType": "MIN_NOTIONAL", "notional": "5"}]
        def contract(symbol):
            return {"symbol": symbol, "status": "TRADING", "contractType": "PERPETUAL",
                    "quoteAsset": "USDT", "marginAsset": "USDT", "underlyingType": "COIN", "filters": filters}
        meta = {"symbols": [contract("AAAUSDT"), contract("BBBUSDT")]}
        tickers = [{"symbol": "AAAUSDT", "quoteVolume": "10000001"},
                   {"symbol": "BBBUSDT", "quoteVolume": "20000000"}]
        self.assertEqual(tuple(universe(meta, tickers, 1)), ("BBBUSDT",))


if __name__ == "__main__":
    unittest.main()