import unittest

from signaltrading.verify_research import reference_five, verify
from test_momentum_research import bar


class VerificationTests(unittest.TestCase):
    def test_independent_aggregation_excludes_missing_minute(self):
        self.assertEqual(reference_five([bar(i) for i in (0, 1, 3, 4, 5)]), [])
        self.assertEqual(len(reference_five([bar(i) for i in range(10)])), 2)

    def test_verification_on_signal_and_gap(self):
        bars = [bar(i) for i in range(120)]
        bars += [bar(120, "99", "105", "99", "104", "200"),
                 bar(121, "104", "104", "99", "99.8"),
                 bar(122, "99.8", "100", "97.7", "97.8"),
                 bar(123, "98", "98.05", "97.5", "97.65"), bar(130)]
        report = verify({"FIGHTUSDT": bars})
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["checks"][0]["signals"], 1)
        self.assertEqual(report["checks"][0]["gaps_or_invalid"], 1)

    def test_empty_data_does_not_pass(self):
        self.assertEqual(verify({})["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()