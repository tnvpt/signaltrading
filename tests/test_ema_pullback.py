from decimal import Decimal as D
import unittest

from signaltrading.ema_pullback import EMAPullback
from signaltrading.candles import CandleGap
from test_momentum_research import bar


class EMATests(unittest.TestCase):
    def engine(self, direction):
        engine = EMAPullback(D(".01"))
        engine.fast.value = D(102 if direction == 1 else 98)
        engine.slow.value = D(100)
        engine.slope.extend(map(D, (101, 101, 102, 102) if direction == 1 else (99, 99, 98, 98)))
        engine.last15 = D(103 if direction == 1 else 97)
        engine.setup = {"id": "fixture", "direction": direction, "stop": D(98 if direction == 1 else 102),
                        "level": D(100), "decision_ms": 60000, "atr": D(2), "buffer": D(".1")}
        return engine

    def test_long_short_later_trigger(self):
        for d in (1, -1):
            engine = self.engine(d)
            item = bar(1, "100", "101", "99", "100.5" if d == 1 else "99.5")
            signal = engine.consume(item)
            self.assertEqual(signal["direction"], d)
            self.assertFalse(signal["execution_eligible"])
            self.assertIsNone(engine.consume(item))

    def test_stop_invalidation_precedes_trigger(self):
        engine = self.engine(1)
        self.assertIsNone(engine.consume(bar(1, "100", "102", "97", "101")))
        self.assertEqual(engine.funnel["STOP_BEFORE_TRIGGER"], 1)

    def test_closed_regime_not_replaced_by_one_minute_close(self):
        engine = self.engine(1)
        signal = engine.consume(bar(1, "100", "101", "99", "100.5"))
        self.assertIsNotNone(signal)
        self.assertEqual(engine.last15, D(103))

    def test_gap_clears_features(self):
        engine = self.engine(1)
        engine.consume(bar(1))
        with self.assertRaises(CandleGap):
            engine.consume(bar(3))
        self.assertIsNone(engine.slow.value)


if __name__ == "__main__":
    unittest.main()