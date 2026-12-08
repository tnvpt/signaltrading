import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1]/"tools/run_altcoin_batch.py"
spec = importlib.util.spec_from_file_location("altcoin_batch", SCRIPT)
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)


class BatchTests(unittest.TestCase):
    def test_failure_stops_before_next_symbol(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory)/"tools/run_altcoin_batch.py"
            with patch.object(batch, "__file__", str(script)), patch.object(
                    batch, "request_json", return_value={"serverTime": 10*86400000}), patch.object(
                    batch.subprocess, "run", return_value=SimpleNamespace(returncode=2)) as run:
                with self.assertRaises(SystemExit):
                    batch.main()
            result = json.loads((Path(directory)/"data/altcoin-batch-summary.json").read_text())
            self.assertEqual(run.call_count, 1)
            self.assertEqual(result["status"], "STOPPED_ON_ERROR")
            self.assertEqual(result["failed_symbol"], "SOLUSDT")


if __name__ == "__main__":
    unittest.main()