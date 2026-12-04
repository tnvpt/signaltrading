import unittest

from signaltrading.price_action import (Bar, Costs, Signal, engulfing, pin_bar, pivots, simulate,
                                        account)


def b(i, o, h, l, c, v=1.0):
    return Bar(i * 3_600_000, o, h, l, c, v)


class CandleTests(unittest.TestCase):
    def test_pin_bar_needs_wick_twice_body(self):
        self.assertTrue(pin_bar(b(0, 100, 101, 94, 100.5), 1))
        self.assertFalse(pin_bar(b(0, 100, 101, 99, 100.5), 1))
        self.assertTrue(pin_bar(b(0, 100, 106, 99, 99.5), -1))

    def test_engulfing(self):
        self.assertTrue(engulfing(b(0, 101, 101.5, 99.5, 100), b(1, 99.8, 102, 99.5, 101.5), 1))
        self.assertFalse(engulfing(b(0, 100, 101, 99, 101), b(1, 99.8, 102, 99.5, 101.5), 1))

    def test_pivot_known_only_k_bars_later(self):
        bars = [b(i, 100, 100 + (5 if i == 4 else 0), 99, 100) for i in range(10)]
        highs = [p for p in pivots(bars, 3) if p[0] == "H"]
        self.assertEqual(highs[0][1:], (4, 105, 7))


class SimulationTests(unittest.TestCase):
    costs = Costs(taker_fee=0.0, slippage=0.0)

    def test_enters_next_open_and_hits_target(self):
        bars = [b(0, 100, 100, 100, 100), b(1, 100, 101, 99.5, 100.5), b(2, 100.5, 103, 100, 102.5)]
        t = simulate(bars, Signal("trend", 1, 0, 99.0, 2.0, 10), self.costs, 3_600_000)
        self.assertEqual((t["entry"], t["reason"], t["net_r"]), (100, "target", 2.0))

    def test_stop_wins_same_bar_tie(self):
        bars = [b(0, 100, 100, 100, 100), b(1, 100, 103, 98, 100)]
        t = simulate(bars, Signal("trend", 1, 0, 99.0, 2.0, 10), self.costs, 3_600_000)
        self.assertEqual((t["reason"], t["net_r"]), ("stop", -1.0))

    def test_short_gap_through_stop_fills_at_open(self):
        bars = [b(0, 100, 100, 100, 100), b(1, 100, 100.5, 99.5, 100), b(2, 103, 104, 102, 103)]
        t = simulate(bars, Signal("trend", -1, 0, 101.0, 2.0, 10), self.costs, 3_600_000)
        self.assertEqual((t["exit"], t["net_r"]), (103, -3.0))

    def test_incomplete_window_is_dropped(self):
        bars = [b(0, 100, 100, 100, 100), b(1, 100, 100.5, 99.5, 100)]
        self.assertIsNone(simulate(bars, Signal("trend", 1, 0, 99.0, 2.0, 10), self.costs, 3_600_000))

    def test_retest_without_touch_is_not_filled(self):
        bars = [b(0, 100, 105, 100, 105)] + [b(i, 105, 106, 101, 105) for i in range(1, 12)]
        sig = Signal("retest", 1, 0, 97.0, 2.0, 10, limit=100.0, cancel_below=97.0)
        self.assertIsNone(simulate(bars, sig, self.costs, 3_600_000))

    def test_fees_reduce_r(self):
        bars = [b(0, 100, 100, 100, 100), b(1, 100, 103, 99.5, 102)]
        t = simulate(bars, Signal("trend", 1, 0, 99.0, 2.0, 10), Costs(0.0005, 0.0), 3_600_000)
        self.assertAlmostEqual(t["net_r"], 2.0 - 0.0005 * 202)

    def test_partial_then_breakeven(self):
        bars = [b(0, 100, 100, 100, 100), b(1, 100, 101.2, 99.5, 101), b(2, 101, 101.1, 99.9, 100)]
        t = simulate(bars, Signal("trend", 1, 0, 99.0, 2.0, 10), self.costs, 3_600_000, exit_mode="partial")
        self.assertEqual((t["reason"], t["partial"], t["net_r"]), ("breakeven", True, 0.5))

    def test_partial_runner_hits_three_r(self):
        bars = [b(0, 100, 100, 100, 100), b(1, 100, 101.2, 99.5, 101), b(2, 101, 103.5, 100.5, 103)]
        t = simulate(bars, Signal("trend", 1, 0, 99.0, 2.0, 10), self.costs, 3_600_000, exit_mode="partial")
        self.assertEqual((t["reason"], t["net_r"]), ("target", 2.0))

    def test_trailing_stop_locks_profit(self):
        bars = [b(0, 100, 100, 100, 100), b(1, 100, 104, 99.5, 103.5), b(2, 103.5, 103.6, 101, 101.5)]
        atr = [1.0] * 3
        t = simulate(bars, Signal("trend", 1, 0, 99.0, 2.0, 10), self.costs, 3_600_000, exit_mode="trail", atr=atr)
        self.assertEqual((t["reason"], t["exit"]), ("trail", 102.5))

    def test_mae_recorded_for_liquidation(self):
        bars = [b(0, 100, 100, 100, 100), b(1, 100, 101, 99.2, 100.8)] + [b(i, 100.8, 100.9, 100.7, 100.8) for i in range(2, 12)]
        t = simulate(bars, Signal("trend", 1, 0, 99.0, 2.0, 10), self.costs, 3_600_000)
        self.assertAlmostEqual(t["mae_pct"], 0.008)

    def test_leverage_cap_reduces_size(self):
        trade = {"entry_ms": 0, "exit_ms": 1, "risk_pct": 0.001, "net_r": 1.0}
        acc = account([trade], equity=10_000, risk_fraction=0.01, max_leverage=5)
        self.assertEqual((acc["leverage_capped"], acc["final_equity"]), (1, 10_050.0))


if __name__ == "__main__":
    unittest.main()
