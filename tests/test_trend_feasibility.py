from decimal import Decimal as D
import unittest

from signaltrading.trend_feasibility import simulate
from signaltrading.trend_pullback import TrendPullback
from test_momentum_research import bar


class FeasibilityTests(unittest.TestCase):
    def test_full_pullback_break_later_retest_path(self):
        engine = TrendPullback(D(".01"))
        engine.frames[15].regime = lambda: ("UP", D(90))
        engine.setup = {"id": "fixture", "state": "PULLBACK", "direction": 1,
                        "regime": "UP", "invalidation": D(90), "detected_ms": 0,
                        "hold": D(100), "b": D(".1"), "atr": D(2),
                        "impulse_close": D(102), "pullback": [], "obstacles": []}
        for i in range(15):
            self.assertIsNone(engine.consume(bar(i, "101", "102", "100.5", "101")))
        self.assertEqual(engine.setup["state"], "BREAK")
        self.assertIsNone(engine.consume(bar(15, "101", "103", "101", "102.5")))
        self.assertEqual(engine.setup["state"], "RETEST")
        signal = engine.consume(bar(16, "102.1", "103", "102", "102.9"))
        self.assertIsNotNone(signal)
        self.assertEqual(D(signal["stop"]), D("100.4"))
        self.assertEqual(signal["decision_ms"], 17*60000)

    def test_deadline_equality_expires(self):
        engine = TrendPullback(D(".01"))
        engine.frames[15].regime = lambda: ("UP", D(90))
        engine.setup = {"id": "fixture", "state": "RETEST", "direction": 1,
                        "regime": "UP", "invalidation": D(90), "detected_ms": 0,
                        "known_ms": 0, "stop": D(98), "level": D(100),
                        "b": D(".1"), "atr": D(2), "obstacles": []}
        self.assertIsNone(engine.consume(bar(2, "100", "101", "100", "100.9")))
        self.assertEqual(engine.audit[-1]["reason"], "RETEST_TTL")

    def test_stop_first_exact_accounting_and_target(self):
        signal = {"direction": 1, "atr": "2", "buffer": ".1", "trigger": "100",
                  "stop": "99", "obstacles": []}
        bars = [bar(i, "100", "100.5", "99.5", "100") for i in range(65)]
        bars[2] = bar(2, "100", "103", "98", "100")
        trade, reason = simulate(bars, 0, signal, D(".01"), fee=D(0), slip=D(0))
        self.assertIsNone(reason)
        self.assertEqual(trade["reason"], "stop")
        self.assertEqual(D(trade["net_r"]), D(-1))
        bars[2] = bar(2, "100", "103", "99.5", "102")
        trade, _ = simulate(bars, 0, signal, D(".01"), fee=D(0), slip=D(0))
        self.assertEqual(D(trade["net_r"]), D(2))

    def test_room_and_no_future_horizon(self):
        signal = {"direction": -1, "atr": "2", "buffer": ".1", "trigger": "100",
                  "stop": "101", "obstacles": ["99"]}
        bars = [bar(i, "100", "100.5", "99.5", "100") for i in range(65)]
        self.assertEqual(simulate(bars, 0, signal, D(".01"), fee=D(0), slip=D(0))[1], "ROOM")
        self.assertEqual(simulate(bars[:20], 0, signal, D(".01"))[1], "INCOMPLETE_HORIZON")


if __name__ == "__main__":
    unittest.main()