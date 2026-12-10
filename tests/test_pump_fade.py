"""Unit tests for the causal pump-fade research module."""

from decimal import Decimal as D
import unittest

from signaltrading import pump_fade
from signaltrading.candles import Candle

MINUTE = 60_000
TICK = D("0.01")


def make_bar(index, open_, high, low, close, volume="1"):
    return Candle(
        "TESTUSDT", "1m", index * MINUTE, (index + 1) * MINUTE,
        D(str(open_)), D(str(high)), D(str(low)), D(str(close)), D(str(volume)),
    )


def pump_series(pump_volume="2", signal_close="108.9"):
    bars = []

    def add(open_, high, low, close, volume):
        bars.append(make_bar(len(bars), open_, high, low, close, volume))

    for _ in range(180):
        add("100", "100", "100", "100", "1")
    for step in range(59):
        open_ = 100 + step * 0.15
        close = open_ + 0.15
        add(str(open_), str(close + 0.05), str(open_ - 0.05), str(close), pump_volume)
    add("109.3", "109.7", "109.2", "109.6", pump_volume)          # strong pump close
    add("109.4", str(D(str(signal_close)) + D("0.6")),
        str(D(str(signal_close)) - D("0.1")), signal_close, pump_volume)  # rejection
    add("108.85", "108.9", "108.7", "108.8", "1")                 # entry bar
    add("108.8", "108.8", "107.0", "107.5", "1")                  # target hit
    add("107.5", "107.6", "107.4", "107.5", "1")                  # spare future bar
    return bars


CFG = dict(pump_fade.DEFAULTS, tick=TICK, hold=2)


def candidate_indices(bars, cfg, regime=None):
    return [index for index, _ in pump_fade.candidates(bars, cfg, regime)]


class RollingExtremeTest(unittest.TestCase):
    def test_rolling_min(self):
        values = [D(value) for value in (5, 3, 4, 2, 6)]
        self.assertEqual(pump_fade.rolling_min_low(values, 2),
                         [None, None, D(3), D(2), D(2)])

    def test_rolling_max(self):
        values = [D(value) for value in (1, 4, 2, 5, 3)]
        self.assertEqual(pump_fade.rolling_max_high(values, 2),
                         [None, None, D(4), D(5), D(5)])


class CandidateTest(unittest.TestCase):
    def test_detects_rejection_after_strong_pump(self):
        self.assertIn(240, candidate_indices(pump_series(), CFG))

    def test_requires_volume_expansion(self):
        self.assertEqual(candidate_indices(pump_series(pump_volume="1"), CFG), [])

    def test_requires_close_near_trailing_high(self):
        cfg = dict(CFG, near_top="0.001")
        self.assertEqual(candidate_indices(pump_series(), cfg), [])

    def test_requires_red_break_of_previous_low(self):
        bars = pump_series()
        # A green signal bar cannot be the rejection entry.
        bars[240] = make_bar(240, "108.9", "109.6", "108.8", "109.5", "2")
        self.assertNotIn(240, candidate_indices(bars, CFG))

    def test_candidates_are_causal(self):
        bars = pump_series()
        altered = bars[:241] + [
            make_bar(241, "200", "260", "150", "250", "9"),
            make_bar(242, "250", "260", "240", "245", "9"),
            make_bar(243, "245", "250", "240", "242", "9"),
            make_bar(244, "242", "243", "240", "241", "9"),
        ]
        before = [index for index in candidate_indices(bars, CFG) if index <= 240]
        after = [index for index in candidate_indices(altered, CFG) if index <= 240]
        self.assertEqual(before, after)
        self.assertIn(240, before)


class RegimeTest(unittest.TestCase):
    def test_absent_reference_allows(self):
        self.assertTrue(pump_fade.regime_ok(None, 0, D("0.003")))

    def test_threshold_rejects_strong_market(self):
        regime = {1_000: D("0.01"), 2_000: D("0.0")}
        self.assertFalse(pump_fade.regime_ok(regime, 1_000, D("0.003")))
        self.assertTrue(pump_fade.regime_ok(regime, 2_000, D("0.003")))
        self.assertFalse(pump_fade.regime_ok(regime, 3_000, D("0.003")))

    def test_regime_map_uses_trailing_window(self):
        bars = [make_bar(index, str(100 + index), str(100 + index + 1),
                         str(100 + index - 1), str(100 + index)) for index in range(62)]
        regime = pump_fade.regime_map(bars, window=60)
        self.assertEqual(regime[bars[61].close_ms], D("161") / D("101") - 1)


class ReplayTest(unittest.TestCase):
    def test_stop_takes_precedence_when_both_hit(self):
        bars = [
            make_bar(0, "100", "101", "99", "100"),
            make_bar(1, "100", "100.5", "99.5", "100"),
            make_bar(2, "100", "102.5", "97.5", "99"),  # both stop and target
        ]
        cfg = dict(CFG, max_risk="0.05", target_pct="0.02", slip="0", fee="0")
        result = pump_fade.replay(bars, {}, [(0, D("102"))], cfg, TICK)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["ledger"][0]["reason"], "SL")
        self.assertLess(result["pnl_vnd"], 0)

    def test_target_hit_records_tp(self):
        bars = [
            make_bar(0, "100", "101", "99", "100"),
            make_bar(1, "100", "100.5", "99.5", "100"),
            make_bar(2, "100", "100.6", "97.5", "98"),
        ]
        cfg = dict(CFG, max_risk="0.05", target_pct="0.02", slip="0", fee="0")
        result = pump_fade.replay(bars, {}, [(0, D("102"))], cfg, TICK)
        self.assertEqual(result["ledger"][0]["reason"], "TP")
        self.assertGreater(result["pnl_vnd"], 0)


if __name__ == "__main__":
    unittest.main()
