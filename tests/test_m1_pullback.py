from dataclasses import replace
from decimal import Decimal as D
import unittest

from signaltrading.candles import Candle, CandleGap
from signaltrading.m1_pullback import Config, Context, MINUTE, Pullback, reversal
from signaltrading.m1_risk import Costs, size, unit_plan


def bar(i, o="100", h="101", l="99", c="100", volume="10"):
    return Candle("TESTUSDT", "1m", i * MINUTE, (i + 1) * MINUTE,
                  *map(D, (o, h, l, c, volume)))


class DetectorTests(unittest.TestCase):
    def engine(self, mode="break", d=1):
        engine = Pullback(D(".01"), Config(mode=mode))
        engine.context.trend = lambda warmup: d
        engine.setup = {"id": "fixture", "direction": d, "detected_ms": 0,
                        "known_ms": 0, "state": "break", "level": D(101 if d == 1 else 99),
                        "stop": D(98 if d == 1 else 102), "buffer": D(".1"),
                        "atr": D(5), "obstacles": [], "pattern": "engulfing", "zone": D(100)}
        return engine

    def test_long_short_break_and_duplicate(self):
        for d in (1, -1):
            engine = self.engine(d=d)
            b = bar(0, h="101.9", l="98.5", c="101.5" if d == 1 else "98.7")
            found = engine.consume(b)
            self.assertEqual(found["direction"], d)
            self.assertFalse(found["execution_eligible"])
            self.assertIsNone(engine.consume(b))
            self.assertEqual(engine.funnel["CANDIDATE"], 1)

    def test_retest_is_later_bar(self):
        engine = self.engine("retest")
        self.assertIsNone(engine.consume(bar(0, h="102", l="100", c="101.5")))
        self.assertEqual(engine.setup["state"], "retest")
        found = engine.consume(bar(1, o="101.1", h="102", l="101", c="101.8"))
        self.assertEqual(found["decision_ms"], 2 * MINUTE)

    def test_stop_and_expiry_win_over_signal(self):
        engine = self.engine()
        self.assertIsNone(engine.consume(bar(0, h="103", l="98", c="102")))
        self.assertIsNone(engine.setup)
        engine = self.engine()
        self.assertIsNone(engine.consume(bar(4, h="103", l="99", c="102")))
        self.assertEqual(engine.funnel["SETUP_EXPIRED"], 1)

    def test_gap_resets_and_rejects_mixed_symbol(self):
        engine = self.engine()
        engine.consume(bar(0))
        with self.assertRaises(CandleGap):
            engine.consume(bar(2))
        self.assertIsNone(engine.setup)
        self.assertEqual(engine.context.count, 0)
        engine.consume(bar(3))
        with self.assertRaises(ValueError):
            engine.consume(replace(bar(4), symbol="OTHERUSDT"))

    def test_pivot_known_only_after_two_right_bars_and_ties(self):
        context = Context()
        for i, high in enumerate(("102", "103", "110", "104")):
            context.update(replace(bar(i), interval="5m", open_ms=i*5*MINUTE,
                                   close_ms=(i+1)*5*MINUTE, high=D(high)))
        self.assertFalse(context.pivots)
        context.update(Candle("TESTUSDT", "5m", 20*MINUTE, 25*MINUTE,
                              D(100), D(103), D(99), D(100), D(10)))
        self.assertEqual(context.pivots[0]["known_ms"], 25*MINUTE)
        self.assertEqual(context.pivots[0]["open_ms"], 10*MINUTE)

    def test_engulfing_and_pin(self):
        self.assertEqual(reversal(bar(1, o="99", h="102", l="98", c="101"),
                                  bar(0, o="101", c="99"), 1), "engulfing")
        self.assertEqual(reversal(bar(1, o="100", h="101.2", l="97", c="101"), bar(0), 1), "pin_bar")
        self.assertIsNone(reversal(bar(1), bar(0), 1))

    def test_future_prefix_invariance(self):
        candles = [bar(0, h="102", l="99", c="101.5")]+[bar(i) for i in range(1, 500)]
        def replay(sequence):
            engine = self.engine()
            return [s for b in sequence if (s := engine.consume(b))]
        cutoff = candles[399].close_ms
        self.assertGreater(len(replay(candles[:400])), 0)
        self.assertEqual(replay(candles[:400]), [s for s in replay(candles) if s["decision_ms"] <= cutoff])

    def test_strict_trend_rejects_ties_and_stale_pivots(self):
        context = Context()
        context.count, context.atr = 50, D(2)
        context.bars.append(bar(99))
        for i, (kind, price) in enumerate((("low", 90), ("high", 100), ("low", 95), ("high", 105))):
            context.pivots.append({"kind": kind, "price": D(price), "open_ms": (70+i)*MINUTE})
        self.assertEqual(context.trend(), 1)
        context.pivots[-1]["price"] = D(100)
        self.assertEqual(context.trend(), 0)
        context.pivots[-1]["price"] = D(105)
        context.pivots[0]["open_ms"] = 0
        context.bars[-1] = bar(200)
        self.assertEqual(context.trend(), 0)

    def test_location_creates_setup_then_later_break(self):
        engine = Pullback(D(".01"))
        engine.context.trend = lambda warmup: 1
        engine.context.atr = D(5)
        engine.context.pivots.append({"kind": "low", "price": D(99), "open_ms": 0, "known_ms": 0})
        for i in range(4):
            engine.consume(bar(i, o="101", h="102", l="99", c="100"))
        self.assertIsNone(engine.consume(bar(4, o="100", h="102", l="99", c="101.5")))
        self.assertIsNotNone(engine.setup)
        self.assertEqual(engine.setup["known_ms"], 5*MINUTE)
        signal = engine.consume(bar(5, o="101.5", h="103", l="101", c="102.8"))
        self.assertIsNotNone(signal)
        self.assertEqual(signal["decision_ms"], 6*MINUTE)

    def test_equal_pivot_highs_do_not_confirm(self):
        context = Context()
        for i, high in enumerate(("102", "110", "110", "103", "102")):
            context.update(Candle("TESTUSDT", "5m", i*5*MINUTE, (i+1)*5*MINUTE,
                                  D(100), D(high), D(99), D(100), D(10)))
        self.assertFalse(context.pivots)


class RiskTests(unittest.TestCase):
    def test_decimal_numeric_fixture_and_round_down(self):
        signal = {"direction": 1, "stop": "98", "target": "106"}
        plan, reason = unit_plan(signal, D(100), Costs(D(".0005"), D(0), D(0)))
        self.assertIsNone(reason)
        self.assertEqual(plan["unit_risk"], D("2.0990"))
        result, _ = size(plan, D(100), D(".01"), D(".01"), D(1))
        self.assertEqual(result["quantity"], D(".47"))
        self.assertLessEqual(result["stressed_loss"], D(1))
        self.assertEqual(result["liquidation_check"], "UNKNOWN")

    def test_minimum_never_increases_size_and_tight_cost_reject(self):
        plan, _ = unit_plan({"direction": -1, "stop": "102", "target": "94"}, D(100))
        self.assertEqual(size(plan, D(100), D(1), D(1), D(100))[1], "MINIMUM_SIZE")
        _, reason = unit_plan({"direction": 1, "stop": "99.99", "target": "100.03"}, D(100))
        self.assertIsNotNone(reason)

    def test_invalid_costs_and_risk(self):
        with self.assertRaises(ValueError):
            Costs(fee=D("NaN"))
        plan, _ = unit_plan({"direction": 1, "stop": "98", "target": "106"}, D(100))
        with self.assertRaises(ValueError):
            size(plan, D(100), D(".01"), D(".01"), D(1), risk_fraction=D(".02"))


if __name__ == "__main__":
    unittest.main()