"""Recovered VWAP fixture API plus explicit numeric and execution regressions."""
from dataclasses import replace
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from signaltrading.candles import Candle, CandleGap
from signaltrading.session_vwap_research import (
    Config, DAY, MINUTE, SessionVWAP, aggregate_minutes, candidates, features,
    cached_rows, metrics, round_level, setup, simulate, stable_json,
)


def bar(i, opening="100", high="101", low="99", close="100", volume="1", interval="1m"):
    duration = MINUTE if interval == "1m" else 5 * MINUTE
    return Candle("BTCUSDT", interval, i * duration, (i + 1) * duration,
                  *map(D, (opening, high, low, close, volume)))


def signal(direction=1):
    return {"symbol": "BTCUSDT", "hypothesis": "range", "direction": direction,
            "side": "long" if direction == 1 else "short", "decision_ms": MINUTE,
            "trigger": D(100), "stop": D(98 if direction == 1 else 102),
            "vwap": D(104 if direction == 1 else 96), "sigma": D(2), "execution_eligible": False}


class VWAPTests(unittest.TestCase):
    def test_weighted_mean_and_variance(self):
        engine = SessionVWAP()
        engine.update(bar(0, "100", "100", "100", "100", "1", "5m"))
        value = engine.update(bar(1, "104", "104", "104", "104", "3", "5m"))
        self.assertEqual(value["vwap"], D(103))
        self.assertEqual(value["sigma"], D(3).sqrt())
        self.assertTrue(value["complete_anchor"])

    def test_midnight_reset_and_partial_first_day(self):
        engine = SessionVWAP()
        self.assertFalse(engine.update(bar(1, interval="5m"))["complete_anchor"])
        self.assertTrue(engine.update(bar(288, interval="5m"))["complete_anchor"])
        self.assertEqual(engine.weight, D(1))

    def test_aggregation_only_complete_aligned_groups(self):
        values = aggregate_minutes([bar(i) for i in range(1, 12)])
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0].open_ms, 5 * MINUTE)
        self.assertEqual(values[0].volume, D(5))

    def test_gap_duplicate_zero_volume_rejected(self):
        for values in ([bar(0), bar(2)], [bar(0), bar(0)], [bar(0, volume="0")]):
            with self.assertRaises(CandleGap):
                aggregate_minutes(values)

    def test_current_volume_excluded_from_own_baseline(self):
        bars = [bar(i, interval="5m") for i in range(30)]
        bars[20] = replace(bars[20], volume=D(100))
        self.assertEqual(features(bars)[20]["volume_ratio"], D(100))

    def test_future_prefix_invariance(self):
        bars = [bar(i, interval="5m", high="103", close=str(100 + i % 3)) for i in range(80)]
        full = features(bars)
        self.assertEqual(features(bars[:60]), full[:60])
        self.assertEqual(candidates(bars[:60], full[:60]),
                         [s for s in candidates(bars, full) if s["decision_ms"] <= bars[59].close_ms])

    def test_range_reentry_both_sides(self):
        for d in (1, -1):
            bars = ([bar(0, "94", "95", "93", "94", interval="5m"),
                     bar(1, "94", "99", "93", "98", interval="5m")] if d == 1 else
                    [bar(0, "106", "107", "105", "106", interval="5m"),
                     bar(1, "106", "107", "101", "102", interval="5m")])
            old = {"complete_anchor": True, "session": 0, "vwap": D(100), "sigma": D(2)}
            now = {**old, "atr": D(2), "volume_ratio": D(2), "regime": "RANGE"}
            found = setup(bars, [old, now], 1)
            self.assertEqual(found["direction"], d)
            self.assertFalse(found["execution_eligible"])

    def test_trend_retest_both_sides(self):
        for d in (1, -1):
            bars = ([bar(0, "101", "102", "100", "101", interval="5m"),
                     bar(1, "100", "102", "100", "101", interval="5m")] if d == 1 else
                    [bar(0, "99", "100", "98", "99", interval="5m"),
                     bar(1, "100", "100", "98", "99", interval="5m")])
            old = {"complete_anchor": True, "session": 0, "vwap": D(100), "sigma": D(2)}
            now = {**old, "atr": D(2), "volume_ratio": D(2), "regime": "UP" if d == 1 else "DOWN"}
            self.assertEqual(setup(bars, [old, now], 1)["direction"], d)

    def test_zero_volume_invalidates_until_next_midnight(self):
        engine = SessionVWAP()
        engine.update(bar(0, interval="5m"))
        self.assertIsNone(engine.update(bar(1, volume="0", interval="5m")))
        self.assertFalse(engine.update(bar(2, interval="5m"))["complete_anchor"])
        self.assertTrue(engine.update(bar(288, interval="5m"))["complete_anchor"])

    def test_gap_invalidates_session_anchor(self):
        engine = SessionVWAP()
        engine.update(bar(0, interval="5m"))
        self.assertFalse(engine.update(bar(2, interval="5m"))["complete_anchor"])

    def test_cooldown_is_ten_setup_bars(self):
        bars = [bar(i, interval="5m") for i in range(25)]
        with patch("signaltrading.session_vwap_research.setup",
                   side_effect=lambda bars, values, i, cfg: {**signal(), "decision_ms": bars[i].close_ms}):
            found = candidates(bars, [{}] * len(bars))
        self.assertEqual([s["decision_ms"] for s in found], [bars[i].close_ms for i in (0, 10, 20)])

    def test_strict_volume_equality_is_not_a_setup(self):
        bars = [bar(0, interval="5m"), bar(1, interval="5m")]
        old = {"complete_anchor": True, "session": 0, "vwap": D(100), "sigma": D(2)}
        now = {**old, "atr": D(2), "volume_ratio": D("1.2"), "regime": "UP"}
        self.assertIsNone(setup(bars, [old, now], 1))


class ExecutionTests(unittest.TestCase):
    def test_extra_minute_delay_target_and_fee_arithmetic(self):
        bars = [bar(i) for i in range(70)]
        bars[2] = bar(2, high="105")
        cfg = Config(fee=D(".0005"), slippage=D(0))
        trade, reason = simulate(bars, 0, signal(), "vwap", D(".01"), [], 70 * MINUTE, cfg)
        self.assertIsNone(reason)
        self.assertEqual(trade["entry_ms"], 2 * MINUTE)
        self.assertEqual(trade["pnl_usdt"], trade["quantity"] * (D(4) - D(".102")))

    def test_stop_wins_both_barriers(self):
        bars = [bar(i) for i in range(70)]
        bars[2] = bar(2, high="108", low="97")
        trade, _ = simulate(bars, 0, signal(), "fixed2r", D(".01"), [], 70 * MINUTE)
        self.assertEqual(trade["reason"], "stop")

    def test_gap_stop_uses_worse_open(self):
        bars = [bar(i) for i in range(70)]
        bars[3] = bar(3, "96", "97", "95", "96")
        trade, _ = simulate(bars, 0, signal(), "vwap", D(".01"), [], 70 * MINUTE,
                            Config(fee=D(0), slippage=D(0)))
        self.assertEqual(trade["exit"], D(96))

    def test_waiting_stop_and_target_cancel(self):
        for high, low, expected in (("101", "97", "STOP_BEFORE_ENTRY"),
                                    ("105", "99", "TARGET_BEFORE_ENTRY")):
            bars = [bar(i) for i in range(70)]
            bars[1] = bar(1, high=high, low=low)
            self.assertEqual(simulate(bars, 0, signal(), "vwap", D(".01"), [], 70 * MINUTE)[1], expected)

    def test_full_horizon_required_even_with_visible_early_target(self):
        bars = [bar(0), bar(1), bar(2, high="108")]
        self.assertEqual(simulate(bars, 0, signal(), "vwap", D(".01"), [], 3 * MINUTE)[1],
                         "INCOMPLETE_OR_CROSS_SESSION_HORIZON")

    def test_funding_sign_and_component_reconciliation(self):
        bars = [bar(i) for i in range(70)]
        funding = [{"fundingTime": 3 * MINUTE, "fundingRate": ".001", "markPrice": "100"}]
        for d in (1, -1):
            trade, reason = simulate(bars, 0, signal(d), "vwap", D(".01"), funding, 70 * MINUTE)
            self.assertIsNone(reason)
            self.assertEqual(trade["funding_usdt"], -d * D(".1") * trade["quantity"])
            self.assertAlmostEqual(trade["pnl_usdt"],
                                   trade["price_pnl_after_slippage_usdt"] - trade["fees_usdt"] + trade["funding_usdt"], places=20)

    def test_rounding_stop_and_target_direction(self):
        self.assertEqual(round_level(D("99.999"), D(".01"), False), D("99.99"))
        self.assertEqual(round_level(D("99.991"), D(".01"), True), D("100.00"))

    def test_horizon_cannot_cross_midnight(self):
        bars = [bar(i) for i in range(1430, 1510)]
        found = {**signal(), "decision_ms": bars[0].close_ms}
        self.assertEqual(simulate(bars, 0, found, "vwap", D(".01"), [], 1510 * MINUTE)[1],
                         "INCOMPLETE_OR_CROSS_SESSION_HORIZON")

    def test_decision_time_must_match_closed_minute(self):
        bars = [bar(i) for i in range(70)]
        with self.assertRaisesRegex(ValueError, "decision minute"):
            simulate(bars, 0, {**signal(), "decision_ms": 0}, "vwap", D(".01"), [], 70 * MINUTE)

    def test_invalid_tick_and_cost_scenarios_rejected(self):
        bars = [bar(i) for i in range(70)]
        for tick in (D(0), D(-1), D("NaN")):
            with self.assertRaises(ValueError):
                simulate(bars, 0, signal(), "vwap", tick, [], 70 * MINUTE)
        with self.assertRaises(ValueError):
            simulate(bars, 0, signal(), "vwap", D(".01"), [], 70 * MINUTE, cost=3)

    def test_gaps_and_zero_volume_in_exit_path_are_rejected(self):
        bars = [bar(i) for i in range(70)]
        bars[4] = bar(5)
        self.assertEqual(simulate(bars, 0, signal(), "vwap", D(".01"), [], 70 * MINUTE)[1], "DATA_GAP")
        bars[4] = bar(4, volume="0")
        self.assertEqual(simulate(bars, 0, signal(), "vwap", D(".01"), [], 70 * MINUTE)[1], "DATA_INVALID")

    def test_target_is_frozen_before_actual_entry(self):
        bars = [bar(i) for i in range(70)]
        bars[2] = bar(2, "100.2", "111", "100", "101")
        found = {**signal(), "vwap": D(110)}
        trade, error = simulate(bars, 0, found, "vwap", D(".01"), [], 70 * MINUTE,
                                Config(fee=D(0), slippage=D(0)))
        self.assertIsNone(error)
        self.assertEqual(trade["target"], D(110))

    def test_opposite_sigma_targets_both_sides(self):
        for d, high, low, target in ((1, "109", "99", 108), (-1, "101", "91", 92)):
            bars = [bar(i) for i in range(70)]
            bars[2] = bar(2, high=high, low=low)
            trade, error = simulate(bars, 0, signal(d), "opposite2", D(".01"), [], 70 * MINUTE,
                                    Config(fee=D(0), slippage=D(0)))
            self.assertIsNone(error)
            self.assertEqual(trade["target"], D(target))

    def test_exit_candle_funding_debit_not_optimistic_credit(self):
        for d, high, low in ((1, "105", "99"), (-1, "101", "95")):
            bars = [bar(i) for i in range(70)]
            bars[2] = bar(2, high=high, low=low)
            funding = [{"fundingTime": 150000, "fundingRate": ".001", "markPrice": "100"}]
            trade, error = simulate(bars, 0, signal(d), "vwap", D(".01"), funding, 70 * MINUTE,
                                    Config(fee=D(0), slippage=D(0)))
            self.assertIsNone(error)
            self.assertEqual(trade["funding_usdt"], -D(".1") * trade["quantity"] if d == 1 else D(0))


class InputTests(unittest.TestCase):
    def test_cache_is_offline_and_missing_does_not_fall_back_to_network(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = {}
            with self.assertRaises(FileNotFoundError):
                cached_rows("/fapi/v1/klines", {}, directory, manifest)
            params = {"symbol": "BTCUSDT"}
            digest = hashlib.sha256(json.dumps(["/fapi/v1/klines", params], sort_keys=True).encode()).hexdigest()
            file = Path(directory) / (digest + ".json")
            file.write_text("[]")
            self.assertEqual(cached_rows("/fapi/v1/klines", params, directory, manifest), [])
            self.assertIn(str(file.resolve()), manifest)

    def test_manifest_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.json"
            path.write_text("[]")
            manifest = {}
            stable_json(path, manifest)
            path.write_text("[1]")
            with self.assertRaisesRegex(ValueError, "changed"):
                stable_json(path, manifest)

    def test_invalid_config_and_empty_metrics(self):
        with self.assertRaises(ValueError):
            Config(volume_multiple=D("NaN"))
        self.assertEqual(metrics([])["trades"], 0)
        self.assertIsNone(metrics([])["profit_factor"])


if __name__ == "__main__":
    unittest.main()