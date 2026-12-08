from decimal import Decimal as D
import json
from pathlib import Path
import tempfile
import unittest

from signaltrading.candles import Candle, CandleGap
from signaltrading.momentum_research import Config, Lifecycle, load_logs, simulate, study


def bar(i, opening="99", high="100", low="98", close="99", volume="1", symbol="FIGHTUSDT"):
    return Candle(symbol, "1m", i*60_000, (i+1)*60_000,
                  *map(D, (opening, high, low, close, volume)))


def detected():
    engine = Lifecycle()
    for i in range(120):
        item = bar(i)
        engine.consume(item, item.close_ms)
    item = bar(120, "99", "105", "99", "104", "200")
    engine.consume(item, item.close_ms)
    return engine


def feed(engine, item):
    return engine.consume(item, item.close_ms)


class MomentumTests(unittest.TestCase):
    def test_detection_uses_prior_frozen_range_and_abnormal_volume(self):
        engine = detected()
        self.assertEqual(engine.event["R"], D(100))
        self.assertEqual(engine.event["L"], D(98))
        self.assertEqual(engine.event["b"], D("0.1"))
        self.assertEqual(engine.audit[-1]["to"], "DETECTED")
        quiet = Lifecycle()
        for i in range(120):
            feed(quiet, bar(i))
        feed(quiet, bar(120, "99", "105", "99", "104"))
        self.assertIsNone(quiet.event)

    def test_short_sequence_and_dedup(self):
        engine = detected()
        self.assertEqual(feed(engine, bar(121, "104", "104", "99", "99.8")), [])
        self.assertEqual(feed(engine, bar(122, "99.8", "100", "97.7", "97.8")), [])
        item = bar(123, "98", "98.05", "97.5", "97.65")
        found = feed(engine, item)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["side"], "short")
        self.assertEqual(D(found[0]["stop"]), D("105.1"))
        self.assertFalse(found[0]["actionable"])
        self.assertEqual(feed(engine, item), [])
        self.assertEqual([row["to"] for row in engine.audit if row["side"] == "short"],
                         ["FAILED", "RETEST", "CANDIDATE"])

    def test_long_requires_frozen_hold_then_later_continuation(self):
        engine = detected()
        for i in range(121, 124):
            self.assertEqual(feed(engine, bar(i, "102", "104", "100.2", "103")), [])
        self.assertEqual(engine.event["long"], "CONTINUATION")
        found = feed(engine, bar(124, "103", "105", "102", "104.2"))
        self.assertEqual([item["side"] for item in found], ["long"])
        self.assertEqual(D(found[0]["stop"]), D("100.1"))

    def test_strict_breakdown_and_no_same_bar_retest(self):
        engine = detected()
        feed(engine, bar(121, "104", "104", "97", "97.8"))
        self.assertEqual(engine.event["short"], "FAILED")
        feed(engine, bar(122, "98", "98.05", "97.5", "97.9"))
        self.assertEqual(engine.event["short"], "FAILED")
        self.assertEqual(feed(engine, bar(123, "98", "98.05", "97.5", "97.65")), [])
        self.assertEqual(engine.event["short"], "RETEST")

    def test_retest_bounds_and_reclaim(self):
        for high, close, expected in (("98.1", "97.65", "CANDIDATE"),
                                       ("98.1001", "97.65", "RETEST"),
                                       ("98.3", "98.2", "INVALIDATED")):
            with self.subTest(high=high):
                engine = detected()
                feed(engine, bar(121, "104", "104", "99", "99.8"))
                feed(engine, bar(122, "99.8", "100", "97.7", "97.8"))
                feed(engine, bar(123, "98", high, "97.5", close))
                self.assertEqual(engine.audit[-1]["to"] if engine.event is None
                                 else engine.event["short"], expected)

    def test_deadline_last_bar_allowed_next_bar_expires(self):
        engine = detected()
        for i in (121, 122):
            feed(engine, bar(i, "103", "104", "102", "103"))
        feed(engine, bar(123, "103", "104", "99", "99.8"))
        self.assertEqual(engine.event["short"], "FAILED")
        engine = detected()
        for i in (121, 122, 123):
            feed(engine, bar(i, "103", "104", "102", "103"))
        feed(engine, bar(124, "103", "104", "99", "99.8"))
        self.assertEqual(engine.audit[-1]["to"], "EXPIRED")

    def test_gap_conflict_future_symbol_and_zero_volume(self):
        for item in (bar(122), bar(120), bar(121, volume="0")):
            engine = detected()
            with self.assertRaises(CandleGap):
                feed(engine, item)
            self.assertIsNone(engine.event)
        engine = detected()
        with self.assertRaises(ValueError):
            engine.consume(bar(121), bar(121).close_ms-1)
        with self.assertRaises(ValueError):
            feed(engine, bar(121, symbol="BTCUSDT"))

    def test_future_suffix_cannot_change_prefix_audit(self):
        engine = detected()
        prefix = json.dumps(engine.audit, sort_keys=True)
        size = len(engine.audit)
        for i in range(121, 140):
            feed(engine, bar(i))
        self.assertEqual(json.dumps(engine.audit[:size], sort_keys=True), prefix)
        self.assertEqual(detected().audit[:size], engine.audit[:size])

    def test_no_retest_no_short_candidate(self):
        engine = detected()
        feed(engine, bar(121, "104", "104", "99", "99.8"))
        feed(engine, bar(122, "99.8", "100", "97.7", "97.8"))
        for i in range(123, 127):
            self.assertEqual(feed(engine, bar(i, "97", "97.5", "96", "97")), [])
        self.assertEqual(engine.audit[-1]["reason"], "RETEST_DEADLINE")

    def test_simulation_stop_first_costs_delay_and_accounting(self):
        bars = [bar(0, "100", "100", "100", "100"),
                bar(1, "100", "100", "100", "100"),
                bar(2, "100", "102", "95", "99")]
        signal = {"side": "short", "stop": "101", "trigger": "100", "decision_ms": 60_000}
        trade, reason = simulate(bars, 0, signal, 180_000, fee=D(0), slip=D(0), hold=1)
        self.assertIsNone(reason)
        self.assertEqual(trade["entry_ms"], 120_000)
        self.assertEqual(trade["reason"], "stop")
        self.assertEqual(D(trade["pnl"]), D(-1))
        cost_trade, _ = simulate(bars, 0, signal, 180_000, fee=D(".001"), slip=D(0), hold=1)
        self.assertEqual(D(cost_trade["pnl"]), D("-1.201"))
        self.assertEqual(simulate(bars, 0, signal, 120_000, hold=1)[1], "INCOMPLETE_HORIZON")

    def test_gap_and_stop_before_entry_rejected(self):
        signal = {"side": "short", "stop": "101", "trigger": "100", "decision_ms": 60_000}
        bars = [bar(0), bar(1, "100", "102", "99", "100"), bar(2)]
        self.assertEqual(simulate(bars, 0, signal, 180_000, hold=1)[1], "STOP_BEFORE_ENTRY")
        self.assertEqual(simulate([bar(0), bar(2), bar(3)], 0, signal, 240_000, hold=1)[1], "DATA_GAP")

    def test_long_target_and_short_gap_stop(self):
        bars = [bar(0), bar(1, "100", "100", "100", "100"),
                bar(2, "100", "102", "99.5", "101")]
        signal = {"side": "long", "stop": "99", "trigger": "100", "decision_ms": 60_000}
        trade, reason = simulate(bars, 0, signal, 180_000, fee=D(0), slip=D(0), hold=1)
        self.assertIsNone(reason)
        self.assertEqual(trade["reason"], "target")
        self.assertEqual(D(trade["pnl"]), D(2))
        signal.update(side="short", stop="101")
        bars[2] = bar(2, "100", "100.5", "99", "100")
        bars.append(bar(3, "103", "104", "102", "103"))
        trade, _ = simulate(bars, 0, signal, 240_000, fee=D(0), slip=D(0), hold=2)
        self.assertEqual(D(trade["pnl"]), D(-3))

    def test_entry_delay_chase_and_no_early_decision_fill(self):
        bars = [bar(i, "100", "100", "100", "100") for i in range(4)]
        signal = {"side": "long", "stop": "99", "trigger": "99", "decision_ms": 60_000}
        self.assertEqual(simulate(bars, 0, signal, 240_000, hold=1)[1], "CHASE")
        signal.update(trigger="100", decision_ms=150_000)
        self.assertEqual(simulate(bars, 0, signal, 240_000, hold=1)[1], "ENTRY_BEFORE_DECISION")

    def test_long_invalidation_wins_over_same_bar_breakout(self):
        engine = detected()
        for i in range(121, 124):
            feed(engine, bar(i, "102", "104", "100.2", "103"))
        self.assertEqual(feed(engine, bar(124, "103", "106", "99", "105")), [])
        self.assertTrue(any(row.get("reason") == "HOLD_RANGE_LOST" for row in engine.audit))

    def test_loader_duplicates_and_conflicts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"candles.jsonl"
            record = {"source": "binance_usdm", "schema_version": 1,
                      "type": "kline_history", "data": bar(0).record()}
            path.write_text((json.dumps(record)+"\n")*2, encoding="utf-8")
            groups, counts = load_logs([path])
            self.assertEqual(counts, {"unique": 1, "duplicates": 1})
            self.assertEqual(len(groups["FIGHTUSDT"]), 1)
            record["data"]["close"] = "99.1"
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record)+"\n")
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                load_logs([path])
            groups, counts = load_logs([path], quarantine_conflicts=True)
            self.assertEqual(groups, {})
            self.assertEqual(counts["conflicting_keys_removed"], 1)

    def test_study_deterministic_and_no_profit_claim(self):
        groups = {"FIGHTUSDT": [bar(i) for i in range(150)]}
        first, second = study(groups), study(groups)
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(first["signals"], [])
        with self.assertRaises(ValueError):
            Config(buffer_fraction=D("NaN"))


if __name__ == "__main__":
    unittest.main()