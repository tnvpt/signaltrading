"""Tests for the causal hourly trend long/short model."""

import unittest
from decimal import Decimal as D

from signaltrading import trend_regime
from signaltrading.capital_profile import CapitalProfile
from signaltrading.trend_regime import HOUR, Bar


def make_bars(closes, start=0):
    bars = []
    for index, close in enumerate(closes):
        opening = closes[index - 1] if index else close
        bars.append(Bar(start + index * HOUR, opening,
                        max(opening, close) + 0.5,
                        min(opening, close) - 0.5, close, 1.0))
    return bars


def flat_then_jump():
    return make_bars([100.0] * 6 + [101.0, 102.0])


def profile_for(initial_usdt):
    return CapitalProfile(capital_vnd=int(float(initial_usdt) * 25000),
                          vnd_per_usdt=D("25000"))


def config(**overrides):
    values = {
        "ema_hours": 3,
        "hold_hours": 1,
        "atr_hours": 1,
        "stop_atr": "3",
        "target_r": "3",
        "momentum_hours": 0,
        "fee": "0",
        "slip": "0",
        "initial": "10000",
        "direction_mode": "long_short",
        "regime_filter": False,
    }
    values.update(overrides)
    return trend_regime.Config.from_mapping(values)


class SignalTests(unittest.TestCase):
    def test_signal_is_causal_and_enters_next_open(self):
        bars = make_bars([100.0, 101.0, 102.0, 103.0, 104.0, 105.0])
        signals = trend_regime.build_signals(bars, config())
        self.assertNotIn(2 * HOUR, signals)
        self.assertIn(3 * HOUR, signals)
        self.assertEqual(signals[3 * HOUR]["direction"], 1)
        self.assertEqual(signals[3 * HOUR]["decision_ms"], 3 * HOUR)

    def test_short_only_rejects_long_signals(self):
        bars = make_bars([110.0, 109.0, 108.0, 107.0, 106.0, 105.0])
        signals = trend_regime.build_signals(
            bars, config(direction_mode="short_only"))
        self.assertTrue(signals)
        self.assertTrue(all(row["direction"] == -1 for row in signals.values()))

    def test_momentum_filter_blocks_counter_trend_entry(self):
        bars = make_bars([100.0, 101.0, 102.0, 103.0, 104.0, 105.0])
        blocked = trend_regime.build_signals(bars, config(momentum_hours=24))
        self.assertEqual(blocked, {})

    def test_regime_filter_requires_aligned_btc_regime(self):
        bars = make_bars([100.0, 101.0, 102.0, 103.0, 104.0, 105.0])
        regime = {bar.close_ms: -1 for bar in bars}
        signals = trend_regime.build_signals(
            bars, config(regime_filter=True, regime_ema_hours=2,
                         regime_slope_hours=1), regime)
        self.assertEqual(signals, {})


class SimulationTests(unittest.TestCase):
    def test_long_trade_uses_next_open_and_time_exit(self):
        bars = make_bars([100.0, 101.0, 102.0, 103.0, 104.0, 105.0])
        dataset = trend_regime.DataSet("TEST", bars, [])
        model = config(hold_hours=2)
        state = trend_regime.prepare_states([dataset], model)[0]
        result = trend_regime.simulate_phase(
            [state], model, profile_for(10000), ("test", 0, 6 * HOUR))
        self.assertEqual(result["trades"], 1)
        trade = result["ledger"][0]
        self.assertEqual(trade["direction"], 1)
        self.assertEqual(trade["entry_ms"], 3 * HOUR)
        self.assertEqual(trade["exit_ms"], 5 * HOUR)
        self.assertEqual(trade["reason"], "TIME")
        self.assertGreater(trade["pnl"], 0)

    def test_short_trade_in_falling_market(self):
        bars = make_bars([110.0, 109.0, 108.0, 107.0, 106.0, 105.0])
        dataset = trend_regime.DataSet("TEST", bars, [])
        model = config(direction_mode="short_only", hold_hours=2)
        state = trend_regime.prepare_states([dataset], model)[0]
        result = trend_regime.simulate_phase(
            [state], model, profile_for(10000), ("test", 0, 6 * HOUR))
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["ledger"][0]["direction"], -1)
        self.assertGreater(result["ledger"][0]["pnl"], 0)

    def test_stop_wins_when_bar_hits_stop_and_target(self):
        bars = make_bars([100.0, 101.0, 102.0, 103.0, 104.0, 105.0])
        bars[3] = Bar(3 * HOUR, 102.0, 200.0, 50.0, 105.0, 1.0)
        dataset = trend_regime.DataSet("TEST", bars, [])
        model = config(stop_atr="1", target_r="1", hold_hours=2)
        state = trend_regime.prepare_states([dataset], model)[0]
        result = trend_regime.simulate_phase(
            [state], model, profile_for(10000), ("test", 0, 6 * HOUR))
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["ledger"][0]["reason"], "STOP")
        self.assertLess(result["ledger"][0]["pnl"], 0)

    def test_min_notional_rejection_is_reported(self):
        bars = flat_then_jump()
        dataset = trend_regime.DataSet("TEST", bars, [])
        model = config(stop_atr="4", initial="40")
        state = trend_regime.prepare_states([dataset], model)[0]
        result = trend_regime.simulate_phase(
            [state], model, profile_for(40), ("test", 0, 8 * HOUR))
        self.assertEqual(result["trades"], 0)
        self.assertEqual(result["rejections"].get("BELOW_MIN_NOTIONAL"), 1)

    def test_stop_too_wide_for_liquidation_is_rejected(self):
        bars = flat_then_jump()
        dataset = trend_regime.DataSet("TEST", bars, [])
        model = config(stop_atr="8", initial="10000")
        state = trend_regime.prepare_states([dataset], model)[0]
        result = trend_regime.simulate_phase(
            [state], model, profile_for(10000), ("test", 0, 8 * HOUR))
        self.assertEqual(result["trades"], 0)
        self.assertEqual(result["rejections"].get("STOP_TOO_WIDE_FOR_LEVERAGE"), 1)

    def test_no_signal_keeps_equity_flat(self):
        bars = make_bars([100.0] * 8)
        dataset = trend_regime.DataSet("TEST", bars, [])
        model = config()
        state = trend_regime.prepare_states([dataset], model)[0]
        result = trend_regime.simulate_phase(
            [state], model, profile_for(10000), ("test", 0, 7 * HOUR))
        self.assertEqual(result["trades"], 0)
        self.assertAlmostEqual(result["return_pct"], 0.0)
        self.assertAlmostEqual(result["max_drawdown_pct"], 0.0)


class BenchmarkTests(unittest.TestCase):
    def test_buy_and_hold_matches_price_change_without_costs(self):
        bars = make_bars([100.0, 101.0, 102.0, 103.0, 104.0, 105.0])
        dataset = trend_regime.DataSet("TEST", bars, [])
        model = config()
        state = trend_regime.prepare_states([dataset], model)[0]
        result = trend_regime.simulate_static(
            [state], model, ("test", 0, 6 * HOUR), direction=1)
        self.assertAlmostEqual(result["return_pct"], 5.0, places=6)
        self.assertFalse(result["ruin"])

    def test_short_and_hold_loses_when_price_rises(self):
        bars = make_bars([100.0, 101.0, 102.0, 103.0, 104.0, 105.0])
        dataset = trend_regime.DataSet("TEST", bars, [])
        model = config()
        state = trend_regime.prepare_states([dataset], model)[0]
        result = trend_regime.simulate_static(
            [state], model, ("test", 0, 6 * HOUR), direction=-1)
        self.assertLess(result["return_pct"], 0)


class DatasetTests(unittest.TestCase):
    def test_loader_rejects_hourly_gap(self):
        payload = {
            "symbol": "TEST",
            "bars": [[0, 100, 101, 99, 100, 1],
                     [2 * HOUR, 100, 101, 99, 100, 1]],
            "funding": [],
        }
        with self.assertRaisesRegex(ValueError, "gap"):
            trend_regime.dataset_from_dict(payload)

    def test_loader_accepts_contiguous_bars(self):
        payload = {
            "symbol": "TEST",
            "bars": [[0, 100, 101, 99, 100, 1],
                     [HOUR, 100, 101, 99, 100, 1]],
            "funding": [[0, 0.0001]],
        }
        dataset = trend_regime.dataset_from_dict(payload)
        self.assertEqual(dataset.symbol, "TEST")
        self.assertEqual(len(dataset.bars), 2)

    def test_config_rejects_unknown_direction_mode(self):
        with self.assertRaises(ValueError):
            config(direction_mode="both")


if __name__ == "__main__":
    unittest.main()
