from decimal import Decimal as D
import unittest

from signaltrading.manual_trade_replay import evaluate


class ManualReplayTests(unittest.TestCase):
    def check_rows(self, rows, entered=10000, end=120000):
        return evaluate(rows, entered, end, D(100), D(99), D(102), D(1))

    def test_entry_minute_touch_is_ambiguous(self):
        result = self.check_rows([[0, "100", "103", "98", "100"]])
        self.assertEqual(result["status"], "AMBIGUOUS_ENTRY_MINUTE")

    def test_post_entry_target_and_fees(self):
        result = self.check_rows([[0, "100", "101", "99.5", "100"],
                                  [60000, "100", "103", "99.5", "102"]])
        self.assertEqual(result["level"], "TP")
        self.assertEqual(D(result["net_at_level_assumed_fees_usdt"]), D("1.899"))

    def test_both_levels_not_assigned_optimistically(self):
        result = self.check_rows([[60000, "100", "103", "98", "100"]], entered=60000)
        self.assertEqual(result["status"], "AMBIGUOUS_SL_TP_ORDER")

    def test_gap_and_open_observation(self):
        self.assertEqual(self.check_rows([[60000, "100", "101", "100", "100"]])["status"],
                         "INCOMPLETE_COVERAGE")
        result = self.check_rows([[0, "100", "101", "99.5", "100"],
                                  [60000, "100", "101", "99.5", "101"]])
        self.assertEqual(result["status"], "NEITHER_LEVEL_TOUCHED_THROUGH_COVERAGE")


if __name__ == "__main__":
    unittest.main()