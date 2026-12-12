"""Unit tests for purged walk-forward windows and promotion gates."""

import unittest

from signaltrading import walk_forward
from signaltrading.walk_forward import DAY, HOUR


class WindowTests(unittest.TestCase):
    def test_rolling_windows_are_purged_and_contiguous(self):
        windows = walk_forward.rolling_windows(
            0, 100, train=20, test=10, step=10, embargo=5)
        self.assertEqual(len(windows), 7)
        self.assertEqual((windows[0].train_start, windows[0].train_end,
                          windows[0].test_start, windows[0].test_end),
                         (0, 20, 25, 35))
        self.assertEqual((windows[-1].train_start, windows[-1].test_start,
                          windows[-1].test_end), (60, 85, 95))
        for window in windows:
            self.assertLessEqual(window.train_end, window.test_start)
            self.assertEqual(window.test_start - window.train_end, 5)
            self.assertLess(window.train_start, window.train_end)
            self.assertLess(window.test_start, window.test_end)

    def test_window_requires_a_complete_test_interval(self):
        with self.assertRaisesRegex(ValueError, "No complete"):
            walk_forward.rolling_windows(0, 29, train=20, test=10, step=5)
        with self.assertRaisesRegex(ValueError, "End"):
            walk_forward.rolling_windows(10, 10, train=20, test=10, step=5)

    def test_window_rejects_non_integer_or_negative_arguments(self):
        for values in ((0.0, 100, 20, 10, 10, 0),
                       (0, 100, 20, 10, 10, -1),
                       (0, 100, 0, 10, 10, 0)):
            with self.assertRaises(ValueError):
                walk_forward.rolling_windows(*values)

    def test_utc_text_is_utc(self):
        self.assertEqual(walk_forward.utc_text(0), "1970-01-01 00:00 UTC")


class ReturnTests(unittest.TestCase):
    def test_daily_returns_use_last_mark_per_day(self):
        curve = [(0, 10000), (HOUR, 10500), (DAY, 11000), (2 * DAY, 10450)]
        values = walk_forward.daily_returns(curve, 10000)
        for actual, expected in zip(values, [0.05, 0.047619047619, -0.05]):
            self.assertAlmostEqual(actual, expected, places=9)

    def test_chain_curves_compounds_each_fold(self):
        curves = [[(0, 11000)], [(DAY, 9900)]]
        chained = walk_forward.chain_curves(curves, 10000)
        self.assertAlmostEqual(chained[0][1], 11000)
        self.assertAlmostEqual(chained[1][1], 10890)
        self.assertAlmostEqual(walk_forward.max_drawdown(chained, 10000), 1.0)

    def test_daily_excess_returns_subtract_benchmark_on_common_days(self):
        strategy = [(0, 10200), (DAY, 10300)]
        benchmark = [(0, 10100), (DAY, 10150)]
        excess = walk_forward.daily_excess_returns(strategy, benchmark, 10000)
        self.assertAlmostEqual(excess[0], 0.01)
        self.assertAlmostEqual(excess[1],
                               10300 / 10200 - 10150 / 10100, places=12)
        self.assertEqual(walk_forward.daily_excess_returns(strategy, [], 10000), [])


class SelectionTests(unittest.TestCase):
    def test_objective_requires_minimum_trades(self):
        self.assertEqual(walk_forward.objective(
            {"trades": 4, "return_pct": 100, "max_drawdown_pct": 0}, min_trades=5),
            float("-inf"))
        self.assertEqual(walk_forward.objective(
            {"trades": 5, "return_pct": 10, "max_drawdown_pct": 2},
            min_trades=5, dd_penalty=0.5), 9.0)

    def test_selection_uses_train_result_and_keeps_audit_rows(self):
        candidates = [
            ({"ema_hours": 24}, {"trades": 10, "return_pct": 5, "max_drawdown_pct": 1}),
            ({"ema_hours": 48}, {"trades": 10, "return_pct": 8, "max_drawdown_pct": 1}),
            ({"ema_hours": 72}, {"trades": 2, "return_pct": 99, "max_drawdown_pct": 0}),
        ]
        best, scored = walk_forward.select_best(candidates, min_trades=5)
        self.assertEqual(best["key"], {"ema_hours": 48})
        self.assertEqual(len(scored), 3)
        self.assertEqual(scored[2]["score"], float("-inf"))


class BootstrapTests(unittest.TestCase):
    def test_lower_bound_is_positive_and_below_mean(self):
        values = [0.002, 0.004, 0.001, 0.003, 0.005, 0.002, 0.004] * 3
        lower = walk_forward.block_bootstrap_lower(
            values, block=3, samples=500, seed=7)
        self.assertIsNotNone(lower)
        self.assertGreater(lower, 0.0)
        self.assertLess(lower, sum(values) / len(values))

    def test_short_sample_is_reported_as_insufficient(self):
        self.assertIsNone(walk_forward.block_bootstrap_lower(
            [0.01] * 10, block=7, samples=100))


class SummaryTests(unittest.TestCase):
    def fold(self, return_pct, pnl, stress_2x=1.0, stress_3x=0.5,
             benchmark=0.4, drawdown=1.0):
        curve = [(0, 10000.0), (DAY, 10000.0 * (1 + return_pct / 100.0))]
        test = {"trades": 10, "wins": 6, "pnl": pnl, "return_pct": return_pct,
                "max_drawdown_pct": drawdown, "equity_curve": curve}
        return {"test": test, "stress_2x": {**test, "return_pct": stress_2x,
                                            "equity_curve": [(0, 10000.0),
                                                             (DAY, 10000.0 * (1 + stress_2x / 100.0))]},
                "stress_3x": {**test, "return_pct": stress_3x,
                              "equity_curve": [(0, 10000.0),
                                               (DAY, 10000.0 * (1 + stress_3x / 100.0))]},
                "benchmark": {**test, "return_pct": benchmark,
                              "equity_curve": [(0, 10000.0),
                                               (DAY, 10000.0 * (1 + benchmark / 100.0))]}}

    def test_summary_aggregates_folds_and_stress(self):
        folds = [self.fold(1.0, 100), self.fold(2.0, 100), self.fold(-1.0, -50)]
        summary = walk_forward.summarize_folds(
            folds, initial=10000, bootstrap_block=1, bootstrap_samples=100)
        self.assertEqual(summary["folds"], 3)
        self.assertEqual(summary["trades"], 30)
        self.assertAlmostEqual(summary["compound_return_pct"], 1.9898)
        self.assertAlmostEqual(summary["positive_fold_pct"], 200.0 / 3)
        self.assertAlmostEqual(summary["top_fold_share"], 100.0 / 150.0)
        self.assertAlmostEqual(summary["stress_2x_return_pct"], 3.0301)
        self.assertAlmostEqual(summary["benchmark_return_pct"], 1.204806, places=4)
        self.assertAlmostEqual(summary["benchmark_excess_pct"], 0.785, places=3)
        self.assertIsNotNone(summary["benchmark_max_drawdown_pct"])
        self.assertIsNotNone(summary["bootstrap_lower_daily_pct"])
        self.assertIsNotNone(summary["bootstrap_lower_excess_daily_pct"])

    def test_skipped_fold_does_not_count_as_evidence(self):
        folds = [self.fold(1.0, 100), {"skipped": "NO_TRAIN_CANDIDATE"}]
        summary = walk_forward.summarize_folds(
            folds, initial=10000, bootstrap_block=1, bootstrap_samples=100)
        self.assertEqual(summary["folds"], 1)
        self.assertEqual(summary["skipped_folds"], 1)


class GateTests(unittest.TestCase):
    def summary(self):
        return {
            "folds": 3, "trades": 30, "compound_return_pct": 2.0,
            "max_drawdown_pct": 5.0, "positive_fold_pct": 66.7,
            "daily_observations": 21, "bootstrap_lower_daily_pct": 0.01,
            "stress_2x_return_pct": 1.0, "top_fold_share": 0.5,
            "benchmark_return_pct": 1.0, "benchmark_max_drawdown_pct": 6.0,
            "benchmark_excess_pct": 1.0,
            "bootstrap_lower_excess_daily_pct": 0.01,
        }

    def thresholds(self):
        return walk_forward.Thresholds(
            min_folds=3, min_trades=30, min_compound_return_pct=0,
            max_drawdown_pct=15, min_positive_fold_pct=60,
            min_bootstrap_observations=14, min_bootstrap_lower_daily_pct=0,
            min_stress_2x_return_pct=0, max_top_fold_share=0.6,
            min_benchmark_excess_pct=0, max_benchmark_dd_ratio=1.0,
            min_bootstrap_lower_excess_daily_pct=0)

    def test_clean_summary_passes(self):
        gates = walk_forward.promotion_gates(self.summary(), self.thresholds())
        self.assertTrue(walk_forward.promotion_eligible(gates))

    def test_missing_bootstrap_or_fold_count_fails(self):
        summary = self.summary()
        summary["bootstrap_lower_daily_pct"] = None
        summary["folds"] = 2
        gates = walk_forward.promotion_gates(summary, self.thresholds())
        failed = {gate["name"] for gate in gates if not gate["passed"]}
        self.assertIn("bootstrap_lower_daily_pct", failed)
        self.assertIn("fold_count", failed)
        self.assertFalse(walk_forward.promotion_eligible(gates))

    def test_drawdown_and_concentration_fail(self):
        summary = self.summary()
        summary["max_drawdown_pct"] = 20
        summary["benchmark_max_drawdown_pct"] = 30
        summary["top_fold_share"] = 0.9
        gates = walk_forward.promotion_gates(summary, self.thresholds())
        failed = {gate["name"] for gate in gates if not gate["passed"]}
        self.assertEqual(failed, {"max_drawdown_pct", "top_fold_share"})

    def test_positive_return_that_loses_to_benchmark_fails(self):
        summary = self.summary()
        summary["compound_return_pct"] = 0.5
        summary["benchmark_return_pct"] = 1.0
        summary["benchmark_excess_pct"] = -0.5
        summary["benchmark_max_drawdown_pct"] = 4.0
        summary["bootstrap_lower_excess_daily_pct"] = -0.01
        gates = walk_forward.promotion_gates(summary, self.thresholds())
        failed = {gate["name"] for gate in gates if not gate["passed"]}
        self.assertIn("benchmark_excess_pct", failed)
        self.assertIn("benchmark_dd_ratio", failed)
        self.assertIn("bootstrap_lower_excess_daily_pct", failed)
        self.assertTrue(next(gate["passed"] for gate in gates
                             if gate["name"] == "compound_return_pct"))

    def test_missing_benchmark_is_not_evidence(self):
        summary = self.summary()
        for key in ("benchmark_max_drawdown_pct", "benchmark_excess_pct",
                    "bootstrap_lower_excess_daily_pct"):
            summary.pop(key)
        gates = walk_forward.promotion_gates(summary, self.thresholds())
        failed = {gate["name"] for gate in gates if not gate["passed"]}
        self.assertIn("benchmark_excess_pct", failed)
        self.assertIn("benchmark_dd_ratio", failed)
        self.assertIn("bootstrap_lower_excess_daily_pct", failed)


if __name__ == "__main__":
    unittest.main()
