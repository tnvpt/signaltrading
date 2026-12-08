import unittest

from signaltrading.candles import CandleGap
from signaltrading.post_pump_short import PostPumpShort
from test_momentum_research import bar


def setup():
    engine = PostPumpShort()
    bars = [bar(i) for i in range(60)]
    bars += [bar(60, "100", "110", "100", "109"),
             bar(61, "109", "109", "105", "106"),
             bar(62, "106", "108", "104", "105"),
             bar(63, "105", "107", "103", "104"),
             bar(64, "104", "107", "104", "106"),
             bar(65, "106", "108", "105", "107"),
             bar(66, "107", "107", "101", "102")]
    for item in bars:
        engine.consume(item)
    return engine, bars


class PostPumpTests(unittest.TestCase):
    def test_confirmed_support_and_later_retest(self):
        engine, _ = setup()
        self.assertEqual(engine.event["state"], "RETEST")
        self.assertEqual(engine.event["support_known_ms"], 66*60000)
        signal = engine.consume(bar(67, "103", "103.05", "101", "101.2"))
        self.assertIsNotNone(signal)
        self.assertLess(signal["support_known_ms"], signal["decision_ms"])
        self.assertFalse(signal["actionable"])

    def test_reclaimed_structure_invalidates(self):
        engine, _ = setup()
        self.assertIsNone(engine.consume(bar(67, "103", "105", "102", "104")))
        self.assertIsNone(engine.event)
        self.assertEqual(engine.audit[-1]["reason"], "STRUCTURE_RECLAIMED")

    def test_prefix_invariance_and_duplicate(self):
        engine, bars = setup()
        prior = list(engine.audit)
        self.assertIsNone(engine.consume(bars[-1]))
        engine.consume(bar(67, "103", "103.05", "101", "101.2"))
        self.assertEqual(engine.audit[:len(prior)], prior)
        other = PostPumpShort()
        for item in bars:
            other.consume(item)
        self.assertEqual(other.audit, prior)

    def test_gap_cancels_event(self):
        engine, _ = setup()
        with self.assertRaises(CandleGap):
            engine.consume(bar(69))
        self.assertIsNone(engine.event)

    def test_retest_deadline_and_strict_breakdown(self):
        engine, _ = setup()
        for i in range(67, 77):
            self.assertIsNone(engine.consume(bar(i, "101", "102", "100", "101")))
        self.assertIsNotNone(engine.event)
        engine.consume(bar(77, "101", "102", "100", "101"))
        self.assertIsNone(engine.event)
        self.assertEqual(engine.audit[-1]["reason"], "RETEST_TTL")


if __name__ == "__main__":
    unittest.main()