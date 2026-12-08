"""Reconstructed M1 contracts and additional recovery regression cases."""
from decimal import Decimal as D
import unittest

from signaltrading.m1_backtest import account, path, qualification
from signaltrading.m1_risk import Costs
from test_m1_pullback import bar


class BacktestTests(unittest.TestCase):
    def signal(self, d=1):
        return {"direction": d, "side": "long" if d == 1 else "short", "symbol": "TESTUSDT",
                "decision_ms": 60000, "trigger": "100", "stop": "98" if d == 1 else "102",
                "target": "106" if d == 1 else "94", "atr": "5", "execution_eligible": False}

    def test_delayed_fill_stop_first_and_gap(self):
        bars = [bar(i) for i in range(40)]
        bars[2] = bar(2, h="107", l="97")
        trade, error = path(bars, 0, self.signal(), [], 40 * 60000, Costs(D(0), D(0), D(0)))
        self.assertIsNone(error)
        self.assertEqual(trade["entry_ms"], 120000)
        self.assertEqual(trade["reason"], "stop")
        self.assertEqual(trade["ambiguous_bar"], 1)
        self.assertEqual(D(trade["unit_pnl"]), D(-2))
        bars[2] = bar(2)
        bars[3] = bar(3, o="103", h="104", l="102", c="103")
        trade, error = path(bars, 0, self.signal(-1), [], 40 * 60000, Costs(D(0), D(0), D(0)))
        self.assertIsNone(error)
        self.assertEqual(D(trade["exit"]), D(103))

    def test_stop_during_wait_and_incomplete(self):
        bars = [bar(i) for i in range(40)]
        bars[1] = bar(1, l="97")
        self.assertEqual(path(bars, 0, self.signal(), [], 40 * 60000)[1], "STOP_BEFORE_ENTRY")
        self.assertEqual(path(bars[:10], 0, self.signal(), [], 40 * 60000)[1], "INCOMPLETE_HORIZON")

    def test_funding_sign_both_sides(self):
        bars = [bar(i) for i in range(40)]
        funding = [{"fundingTime": 3 * 60000, "fundingRate": ".001", "markPrice": "100"}]
        for d in (1, -1):
            trade, error = path(bars, 0, self.signal(d), funding, 40 * 60000)
            self.assertIsNone(error)
            self.assertEqual(D(trade["unit_funding_pnl"]), -d * D(".1"))

    def test_portfolio_one_position_and_ledger_reconciles(self):
        bars = [bar(i) for i in range(40)]
        trade, _ = path(bars, 0, self.signal(), [], 40 * 60000)
        result = account([(self.signal(), trade, None)] * 2)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["rejected"]["PORTFOLIO_OCCUPIED"], 1)
        self.assertEqual(D(result["final_equity"]) - D(result["initial_equity"]), D(result["net_pnl_usdt"]))

    def test_gap_and_drift_rejected(self):
        bars = [bar(i) for i in range(40)]
        bars[2] = bar(3)
        self.assertEqual(path(bars, 0, self.signal(), [], 40 * 60000)[1], "DATA_GAP")
        bars[2] = bar(2, o="101", h="102", l="100", c="101")
        self.assertEqual(path(bars, 0, self.signal(), [], 40 * 60000)[1], "ENTRY_DRIFT")

    def test_long_target_and_exact_fee_arithmetic(self):
        bars = [bar(i) for i in range(40)]
        bars[2] = bar(2, h="107", l="99")
        costs = Costs(D(".0005"), D(".0005"), D(".001"))
        trade, error = path(bars, 0, self.signal(), [], 40 * 60000, costs)
        self.assertIsNone(error)
        entry, exit_ = D("100.05"), D("105.9470")
        self.assertEqual(D(trade["unit_pnl"]), exit_ - entry - costs.fee * (entry + exit_))
        self.assertEqual(trade["reason"], "target_market_on_touch")

    def test_entry_at_settlement_excluded_later_settlement_charged(self):
        bars = [bar(i) for i in range(40)]
        rows = [{"fundingTime": i * 60000, "fundingRate": ".001", "markPrice": "100"} for i in (2, 3)]
        trade, _ = path(bars, 0, self.signal(), rows, 40 * 60000)
        self.assertEqual(D(trade["unit_funding_pnl"]), D("-.1"))

    def test_empty_and_rejected_account_is_not_a_profitable_sample(self):
        result = account([(self.signal(), None, "ENTRY_DRIFT")])
        self.assertEqual(result["trades"], 0)
        self.assertIsNone(result["profit_factor"])
        self.assertEqual(result["rejected"], {"ENTRY_DRIFT": 1})
        self.assertFalse(qualification({})["break"]["historical_numeric_gates_pass"])

    def test_low_equity_does_not_increase_size_to_meet_minimum(self):
        bars = [bar(i) for i in range(40)]
        trade, _ = path(bars, 0, self.signal(), [], 40 * 60000)
        result = account([(self.signal(), trade, None)], equity=D(".01"))
        self.assertEqual(result["trades"], 0)
        self.assertEqual(result["rejected"], {"MINIMUM_SIZE": 1})


if __name__ == "__main__":
    unittest.main()