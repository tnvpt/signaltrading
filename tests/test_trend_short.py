"""Unit tests for the causal hourly trend-short research module."""

from decimal import Decimal as D
import unittest

from signaltrading import trend_short
from signaltrading.candles import Candle

MINUTE = 60_000
HOUR = 3_600_000


def bar(index, open_, high=None, low=None, close=None, volume="1"):
    high = open_ if high is None else high
    low = open_ if low is None else low
    close = open_ if close is None else close
    return Candle("TESTUSDT", "1m", index * MINUTE, (index + 1) * MINUTE,
                  D(str(open_)), D(str(high)), D(str(low)), D(str(close)), D(str(volume)))


def flat_segments(segments):
    """[(minutes, price)], one flat 1m bar per minute."""
    bars = []
    for minutes, price in segments:
        bars.extend(bar(len(bars), price) for _ in range(minutes))
    return bars


def dataset(bars, funding=None, periods=(), symbol="TESTUSDT"):
    return trend_short.DataSet(symbol, bars, funding or [], list(periods))


def padded(bars, minutes=120):
    price = float(bars[-1].close)
    return bars + [bar(len(bars) + index, price) for index in range(minutes)]


BASE = {"ema_hours": 2, "hold_hours": 1, "fee": "0", "slip": "0",
        "require_24h_down": False, "initial": "1000"}


class EmaTest(unittest.TestCase):
    def test_ema_matches_manual_values(self):
        values = [1.0, 2.0, 3.0, 4.0]
        result = trend_short.ema(values, 2)
        self.assertEqual(result[:1], [None])
        self.assertAlmostEqual(result[1], 1.0 * (1 / 3) + 2.0 * (2 / 3))
        self.assertAlmostEqual(result[2], result[1] * (1 / 3) + 3.0 * (2 / 3))

    def test_signals_use_last_completed_minute(self):
        bars = flat_segments([(120, 100), (60, 90), (60, 80), (60, 70)])
        result = trend_short.signals(bars, trend_short.Config.from_mapping(BASE))
        self.assertEqual(result[3 * HOUR][0], 90.0)   # close of bar 179
        self.assertEqual(result[4 * HOUR][0], 80.0)   # close of bar 239
        self.assertLess(result[4 * HOUR][0], result[4 * HOUR][1])

    def test_signal_is_causal(self):
        bars = flat_segments([(120, 100), (60, 90), (60, 80), (60, 70)])
        changed = bars[:241] + [bar(241, 999, 999, 999, 999)]
        config = trend_short.Config.from_mapping(BASE)
        before = trend_short.signals(bars, config)
        after = trend_short.signals(changed, config)
        self.assertEqual(before[4 * HOUR], after[4 * HOUR])
        self.assertNotIn(before.get(4 * HOUR), (None,))


class ExecutionTest(unittest.TestCase):
    def run_phase(self, bars, funding=None, **overrides):
        config = trend_short.Config.from_mapping({**BASE, **overrides})
        bars = padded(bars)
        periods = [("full", 0, len(bars) * MINUTE)]
        data = dataset(bars, funding, periods)
        return trend_short.simulate_phase(trend_short.prepare_states([data], config),
                                          config, periods[0])

    def test_entry_is_next_open_and_time_exit(self):
        bars = flat_segments([(120, 100), (60, 90), (60, 80), (60, 70), (60, 70)])
        result = self.run_phase(bars)
        first = result["ledger"][0]
        self.assertEqual(first["entry_ms"], 3 * HOUR)       # decision boundary
        self.assertEqual(first["entry"], 80.0)              # open of the next minute
        self.assertEqual(first["exit_ms"], 4 * HOUR)
        self.assertEqual(first["exit"], 70.0)
        self.assertEqual(first["reason"], "TIME")
        self.assertAlmostEqual(first["net"], 0.125)

    def test_stop_fills_at_stop_or_worse(self):
        bars = flat_segments([(120, 100), (60, 90), (60, 80), (60, 70), (60, 70)])
        bars[180] = bar(180, 80, 90, 79, 85)   # entry bar spikes through the stop
        result = self.run_phase(bars, stop_pct="0.05")
        first = result["ledger"][0]
        self.assertEqual(first["reason"], "STOP")
        self.assertEqual(first["exit"], 84.0)  # 80 * 1.05
        self.assertAlmostEqual(first["net"], (80 - 84) / 80)

    def test_positive_funding_helps_a_short(self):
        bars = flat_segments([(120, 100), (60, 90), (60, 80), (60, 70), (60, 70)])
        funding = [(3 * HOUR + 30 * MINUTE, D("0.01"))]
        result = self.run_phase(bars, funding=funding)
        self.assertAlmostEqual(result["ledger"][0]["net"], 0.125 + 0.01)

    def test_negative_funding_hurts_a_short(self):
        bars = flat_segments([(120, 100), (60, 90), (60, 80), (60, 70), (60, 70)])
        funding = [(3 * HOUR + 30 * MINUTE, D("-0.01"))]
        result = self.run_phase(bars, funding=funding)
        self.assertAlmostEqual(result["ledger"][0]["net"], 0.125 - 0.01)

    def test_one_position_per_symbol(self):
        bars = flat_segments([(120, 100), (60, 90), (60, 80), (60, 70), (60, 70), (60, 70)])
        result = self.run_phase(bars, hold_hours=2)
        entries = [trade["entry_ms"] for trade in result["ledger"]]
        self.assertIn(3 * HOUR, entries)
        self.assertNotIn(4 * HOUR, entries)  # a 2h position is still open
        for previous, current in zip(result["ledger"], result["ledger"][1:]):
            self.assertGreaterEqual(current["entry_ms"], previous["exit_ms"])

    def test_entry_requires_full_hold_inside_phase(self):
        bars = flat_segments([(120, 100), (60, 90), (60, 80), (60, 70)])
        config = trend_short.Config.from_mapping({**BASE, "hold_hours": 2})
        periods = [("phase", 3 * HOUR, 4 * HOUR + 30 * MINUTE)]
        data = dataset(bars, periods=periods)
        result = trend_short.simulate_phase(trend_short.prepare_states([data], config),
                                            config, periods[0])
        self.assertEqual(result["trades"], 0)


class FilterTest(unittest.TestCase):
    def run_phase(self, bars, **overrides):
        config = trend_short.Config.from_mapping({**BASE, **overrides})
        bars = padded(bars)
        periods = [("full", 0, len(bars) * MINUTE)]
        data = dataset(bars, periods=periods)
        return trend_short.simulate_phase(trend_short.prepare_states([data], config),
                                          config, periods[0])

    def test_24h_down_filter_blocks_a_bearish_signal_in_an_uptrend(self):
        bars = flat_segments([(300, 80), (1200, 100), (60, 95), (60, 95)])
        permissive = self.run_phase(bars, require_24h_down=False)
        strict = self.run_phase(bars, require_24h_down=True)
        self.assertGreater(permissive["trades"], 0)
        self.assertEqual(strict["trades"], 0)

    def test_24h_funding_filter_blocks_negative_carry(self):
        bars = padded(flat_segments([(120, 100), (60, 90), (60, 80), (60, 70), (60, 70)]))
        funding = [(2 * HOUR + 10 * MINUTE, D("-0.0003"))]
        config = trend_short.Config.from_mapping({**BASE, "min_funding_24h": "0"})
        periods = [("full", 0, len(bars) * MINUTE)]
        data = dataset(bars, funding, periods)
        result = trend_short.simulate_phase(trend_short.prepare_states([data], config),
                                            config, periods[0])
        self.assertEqual(result["trades"], 0)


class PeriodTest(unittest.TestCase):
    def test_intersection_is_conservative(self):
        a = dataset([], periods=[("development", 0, 100), ("validation", 100, 200)])
        b = dataset([], periods=[("development", 10, 120), ("validation", 90, 180)],
                    symbol="OTHERUSDT")
        self.assertEqual(trend_short.intersect_periods([a, b]),
                         [("development", 10, 100), ("validation", 100, 180)])

    def test_config_rejects_bad_values(self):
        with self.assertRaises(ValueError):
            trend_short.Config.from_mapping({"hold_hours": 0})
        with self.assertRaises(ValueError):
            trend_short.Config.from_mapping({"stop_pct": "-1"})
        with self.assertRaises(ValueError):
            trend_short.Config.from_mapping({"fraction": "2"})


if __name__ == "__main__":
    unittest.main()
