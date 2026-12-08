from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from signaltrading.m1_pullback import Config
from signaltrading.m1_risk import Costs
from tools.run_eth_m1_study import MONTHS, SYMBOL, check_frozen_baseline, prepare, verify


class EthStudyTests(unittest.TestCase):
    def metadata(self):
        return {"symbols": [{"symbol": SYMBOL, "status": "TRADING", "contractType": "PERPETUAL",
                  "quoteAsset": "USDT", "marginAsset": "USDT",
                  "filters": [{"filterType": "PRICE_FILTER", "tickSize": ".01"}]}]}

    def test_prepares_eth_without_changing_baseline_or_parameters(self):
        with tempfile.TemporaryDirectory() as directory:
            def transfer(url, path):
                Path(path).write_text("fixture")
            def funding(*args):
                return [{"symbol": SYMBOL, "fundingTime": 1, "fundingRate": ".0001", "markPrice": "100"}]
            with patch("tools.run_eth_m1_study.verify_archive", return_value={"sha256": "fixture"}), \
                 patch("tools.run_eth_m1_study.validate_funding") as validator:
                dataset = prepare(directory, fetch=lambda path: self.metadata(), transfer=transfer, funding_fetch=funding)
            self.assertEqual(tuple(dataset["symbols"]), (SYMBOL,))
            self.assertEqual(dataset["ticks"], {SYMBOL: "0.01"})
            self.assertEqual(len(dataset["symbols"][SYMBOL]["archives"]), len(MONTHS))
            self.assertIn("not verified", dataset["metadata_limitation"])
            validator.assert_called_once()

    def test_inactive_symbol_stops_before_download(self):
        calls = []
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "not an active"):
                prepare(directory, fetch=lambda path: {"symbols": []}, transfer=lambda *args: calls.append(args))
        self.assertFalse(calls)

    def test_download_restriction_does_not_retry(self):
        calls = []
        def restricted(url, path):
            calls.append(url)
            raise OSError("restricted")
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(OSError, "restricted"):
                prepare(directory, fetch=lambda path: self.metadata(), transfer=restricted)
            self.assertFalse((Path(directory)/"dataset.json").exists())
        self.assertEqual(len(calls), 1)

    def test_frozen_source_change_rejected(self):
        baseline = {"manifest": [{"path": name, "sha256": "original"} for name in
                      ("m1_pullback.py", "m1_risk.py", "m1_backtest.py")],
                    "configs": json.loads(json.dumps([asdict(Config(mode=m)) for m in ("break", "retest")], default=str)),
                    "costs": json.loads(json.dumps(asdict(Costs()), default=str))}
        with tempfile.TemporaryDirectory() as directory:
            filename = Path(directory)/"baseline.json"
            filename.write_text(json.dumps(baseline))
            with patch("tools.run_eth_m1_study.record_file", return_value={"sha256": "changed"}):
                with self.assertRaisesRegex(ValueError, "Frozen source changed"):
                    check_frozen_baseline(filename)

    def test_independent_verifier_checks_pnl_and_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            funding = root/"funding.json"
            funding.write_text("[]")
            (root/"dataset.json").write_text(json.dumps({"manifest": [],
                "symbols": {SYMBOL: {"funding": str(funding)}}}))
            trade = {"symbol": SYMBOL, "direction": 1, "quantity": "1", "entry": "100", "exit": "101",
                     "unit_funding_pnl": "0", "pnl_usdt": "0.8995", "decision_ms": 0,
                     "entry_ms": 60000, "exit_ms": 120000, "equity_before": "10000", "equity_after": "10000.8995"}
            result = {"initial_equity": "10000", "final_equity": "10000.8995",
                      "net_pnl_usdt": "0.8995", "ledger": [trade]}
            report = {"manifest": [], "costs": {"fee": ".0005"}, "results": {"development/break/cost1": result}}
            filename = root/"report.json"
            def write_report():
                report.pop("study_hash", None)
                report["study_hash"] = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
                filename.write_text(json.dumps(report))
            write_report()
            self.assertTrue(verify(filename, root)["verified"])
            trade["pnl_usdt"] = "1.0"
            write_report()
            with self.assertRaisesRegex(ValueError, "accounting"):
                verify(filename, root)


if __name__ == "__main__":
    unittest.main()