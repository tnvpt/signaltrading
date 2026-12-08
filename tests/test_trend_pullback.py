from decimal import Decimal as D
import unittest

from signaltrading.candles import Candle, CandleGap
from signaltrading.trend_pullback import Frame, TrendPullback
from test_momentum_research import bar


class TrendTests(unittest.TestCase):
    def test_atr_flat_range_seed(self):
        frame = Frame(5)
        for i in range(15):
            frame.update(Candle("BTCUSDT", "5m", i*300000, (i+1)*300000,
                                *map(D, ("100", "101", "99", "100", "1"))))
        self.assertEqual(frame.atr, D(2))

    def test_swing_requires_two_right_bars(self):
        frame = Frame(15)
        for i, high in enumerate((101, 102, 105, 103, 102)):
            frame.update(Candle("BTCUSDT", "15m", i*900000, (i+1)*900000,
                                *map(D, (100, high, 99, 100, 1))))
            if i < 4:
                self.assertEqual(len(frame.pivots), 0)
        self.assertEqual(frame.pivots[-1]["known_ms"], 4500000)
        self.assertEqual(frame.pivots[-1]["open_ms"], 1800000)

    def test_regime_alternation_and_outside_unknown(self):
        frame = Frame(15)
        frame.count = 200
        frame.bars.append(Candle("BTCUSDT", "15m", 180000000, 180900000,
                                *map(D, (100, 110, 90, 100, 1))))
        for i, (kind, price) in enumerate((("low", 90), ("high", 100), ("low", 95), ("high", 110))):
            frame.pivots.append({"kind": kind, "price": D(price), "open_ms": 175000000+i*900000})
        self.assertEqual(frame.regime(), ("UP", D(95)))
        frame.pivots[-1]["open_ms"] = frame.pivots[-2]["open_ms"]
        self.assertEqual(frame.regime()[0], "UNKNOWN")

    def test_retest_candidate_later_bar_and_ttl(self):
        engine = TrendPullback(D(".01"))
        # Isolated reducer fixture: regime dependency supplied explicitly.
        engine.frames[15].regime = lambda: ("UP", D(90))
        engine.setup = {"id": "fixture", "state": "RETEST", "direction": 1, "regime": "UP",
                        "invalidation": D(90), "detected_ms": 0, "known_ms": 60000,
                        "stop": D(98), "level": D(100), "b": D(".1"), "atr": D(1),
                        "obstacles": []}
        item = bar(1, "100", "101", "100", "100.9")
        signal = engine.consume(item)
        self.assertEqual(signal["side"], "long")
        self.assertFalse(signal["execution_eligible"])
        self.assertIsNone(engine.consume(item))

    def test_invalidation_wins_confirmation(self):
        engine = TrendPullback(D(".01"))
        engine.frames[15].regime = lambda: ("DOWN", D(110))
        engine.setup = {"id": "fixture", "state": "RETEST", "direction": -1, "regime": "DOWN",
                        "invalidation": D(110), "detected_ms": 0, "known_ms": 60000,
                        "stop": D("100.05"), "level": D(100), "b": D(".1"), "atr": D(1),
                        "obstacles": []}
        self.assertIsNone(engine.consume(bar(1, "100", "100.05", "99", "99.1")))
        self.assertEqual(engine.audit[-1]["reason"], "STRUCTURE_INVALIDATED")

    def test_prefix_and_data_reset(self):
        engine = TrendPullback(D(".01"))
        for i in range(200):
            engine.consume(bar(i))
        before = list(engine.audit)
        for i in range(200, 220):
            engine.consume(bar(i))
        self.assertEqual(engine.audit[:len(before)], before)
        with self.assertRaises(CandleGap):
            engine.consume(bar(222))
        self.assertEqual(engine.frames[5].count, 0)


if __name__ == "__main__":
    unittest.main()