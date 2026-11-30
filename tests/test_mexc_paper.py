from decimal import Decimal as D
import sqlite3
import unittest

from signaltrading.mexc_paper import evaluate, position, read, store


FEE = D(".0008")
SLIP = D(".001")
EQUITY = D(1000)
QUOTE = {"bid1": "100", "ask1": "100"}


def paper_position(side):
    stop = D(99 if side == 1 else 101)
    return position(1_000_000, "test", side, QUOTE, stop, EQUITY, D(".75"), FEE, SLIP)


class MexcPaperTests(unittest.TestCase):
    def test_position_limits_notional_and_cost_adjusted_stop_risk(self):
        for side in (1, -1):
            with self.subTest(side=side):
                pos = paper_position(side)
                self.assertIsNotNone(pos)
                entry, stop, size = map(D, (pos["entry"], pos["stop"], pos["size"]))
                self.assertEqual(entry, D(100)*(1+side*SLIP))
                self.assertLessEqual(size*entry, EQUITY)
                stop_fill = stop*(1-side*SLIP)
                risk = (entry-stop_fill)*side+FEE*(entry+stop_fill)
                self.assertLessEqual(size*risk, EQUITY*D(".01")+D("1e-20"))
                self.assertEqual(D(pos["margin"]), size*entry/10)
                self.assertEqual(pos["deadline"], pos["opened"]+300_000)

    def test_rejects_empty_equity_invalid_stop_and_unprofitable_target(self):
        for stop, equity, target in ((D(99), D(0), D(".75")),
                                     (D(95), EQUITY, D(".75")),
                                     (D(101), EQUITY, D(".75")),
                                     (D(99), EQUITY, D(".01"))):
            with self.subTest(stop=stop, equity=equity, target=target):
                self.assertIsNone(position(0, "test", 1, QUOTE, stop, equity, target, FEE, SLIP))

    def test_target_and_stop_use_executable_side_and_net_costs(self):
        for side in (1, -1):
            for reason in ("TP", "SL"):
                with self.subTest(side=side, reason=reason):
                    pos = paper_position(side)
                    raw = D(pos["target"])+side if reason == "TP" else D(pos["stop"])
                    quote = {"bid1": str(raw), "ask1": str(raw)}
                    result = evaluate(pos, quote, pos["opened"]+1000, FEE, SLIP)
                    self.assertEqual(result["reason"], reason)
                    fill, entry, size = raw*(1-side*SLIP), D(pos["entry"]), D(pos["size"])
                    self.assertEqual(D(result["exit"]), fill)
                    self.assertEqual(D(result["pnl"]), size*((fill-entry)*side-FEE*(entry+fill)))
                    self.assertEqual(D(result["pnl"]) > 0, reason == "TP")

    def test_open_position_waits_then_times_out_at_deadline(self):
        for side in (1, -1):
            with self.subTest(side=side):
                pos = paper_position(side)
                self.assertIsNone(evaluate(pos, QUOTE, pos["deadline"]-1, FEE, SLIP))
                result = evaluate(pos, QUOTE, pos["deadline"], FEE, SLIP)
                self.assertEqual(result["reason"], "TIMEOUT")
                self.assertLess(D(result["pnl"]), 0)

    def test_state_roundtrip_in_memory(self):
        db = sqlite3.connect(":memory:")
        try:
            db.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT)")
            self.assertEqual(read(db, "equity", "1000"), "1000")
            pos = paper_position(1)
            store(db, "position", pos)
            self.assertEqual(read(db, "position"), pos)
            store(db, "position", None)
            self.assertIsNone(read(db, "position"))
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()