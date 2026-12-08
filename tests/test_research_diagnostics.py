from decimal import Decimal as D
import unittest

from signaltrading.research_diagnostics import diagnose, summarize


class DiagnosticTests(unittest.TestCase):
    def test_exact_reconciliation(self):
        trade = {"pnl_vnd": "17", "net_r": "1.5", "modeled_exposure": "10",
                 "fees_per_unit": ".2", "slippage_drag_per_unit": ".1",
                 "gross_after_slippage_per_unit": "2", "funding_vnd": "-1"}
        result = summarize([trade])
        self.assertTrue(result["reconciled"])
        self.assertEqual(D(result["fees_vnd"]), D(2))
        self.assertEqual(D(result["slippage_drag_vnd"]), D(1))
        self.assertIsNone(result["profit_factor"])

    def test_loss_and_missing_components(self):
        result = summarize([{"pnl_vnd": "2", "net_r": "1"}, {"pnl_vnd": "-4", "net_r": "-1"}])
        self.assertEqual(D(result["profit_factor"]), D(".5"))
        self.assertFalse(result["component_coverage"])
        self.assertNotIn("fees_vnd", result)

    def test_side_exit_grouping(self):
        report = {"variant": "123-break", "symbol": "BTCUSDT", "results": {"cost_1x": {
            "ledger": [{"pnl_vnd": "-1", "net_r": "-1", "side": "short", "reason": "stop"}]}}}
        groups = diagnose([report])["groups"]
        self.assertEqual(groups["123-break/cost_1x/side/short"]["trades"], 1)
        self.assertEqual(groups["123-break/cost_1x/exit/stop"]["wins"], 0)


if __name__ == "__main__":
    unittest.main()