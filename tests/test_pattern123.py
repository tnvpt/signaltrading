from decimal import Decimal as D
import unittest

from signaltrading.pattern123 import Pattern123
from test_momentum_research import bar


class PatternTests(unittest.TestCase):
    def engine(self, mode="break", d=1):
        engine = Pattern123(D(".01"), mode)
        engine.direction = d
        engine.setup = {"id": "fixture", "direction": d, "known_ms": 0,
                        "state": "BREAK", "level": D(100), "stop": D(98 if d == 1 else 102),
                        "atr": D(2), "buffer": D(".1"), "pivots": []}
        return engine

    def test_break_long_short_and_dedup(self):
        for d in (1, -1):
            engine = self.engine(d=d)
            signal = None
            for i in range(5):
                signal = engine.consume(bar(i, "100", "101", "99", "100.5" if d == 1 else "99.5"))
            self.assertEqual(signal["direction"], d)
            self.assertFalse(signal["execution_eligible"])
            self.assertIsNone(engine.consume(bar(4, "100", "101", "99", "100.5" if d == 1 else "99.5")))

    def test_retest_must_follow_break(self):
        engine = self.engine("retest")
        for i in range(5):
            self.assertIsNone(engine.consume(bar(i, "100", "101", "99", "100.5")))
        self.assertEqual(engine.setup["state"], "RETEST")
        signal = None
        for i in range(5, 10):
            signal = engine.consume(bar(i, "100.1", "101", "100", "100.8"))
        self.assertIsNotNone(signal)
        self.assertEqual(signal["decision_ms"], 600000)

    def test_stop_wins_over_break(self):
        engine = self.engine()
        self.assertIsNone(engine.consume(bar(0, "100", "103", "97", "102")))
        self.assertIsNone(engine.setup)


if __name__ == "__main__":
    unittest.main()