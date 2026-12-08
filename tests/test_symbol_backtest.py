from dataclasses import asdict
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from signaltrading.candles import CandleGap
from signaltrading.m1_pullback import Config
from signaltrading.m1_risk import Costs
from signaltrading.research_health import inspect, quarantine_caches
from signaltrading.session_vwap_expanded import record_file
from signaltrading.symbol_backtest import DAY, MINUTE, periods, prepare, replay, validate_rows, verify


def row(i, volume="1"):
    return [i * MINUTE, "100", "101", "99", "100", volume, (i + 1) * MINUTE - 1]


class SymbolTests(unittest.TestCase):
    def test_fixed_calendar_and_invalid_window(self):
        result = periods(0, 30 * DAY)
        self.assertEqual(result[0], ("development", 0, 18 * DAY))
        self.assertEqual(result[-1], ("chronological_check", 24 * DAY, 30 * DAY))
        for start, end in ((0, 9 * DAY), (1, 30 * DAY), (0, 30 * DAY + 1)):
            with self.assertRaises(ValueError):
                periods(start, end)

    def test_continuity_and_zero_volume_retained_for_invalidation(self):
        values = [row(0), row(1, "0")]
        self.assertEqual(validate_rows(values, "TESTUSDT", 0, 2 * MINUTE)[1].volume, D(0))
        for values in ([row(0)], [row(0), row(0)], [row(1), row(2)]):
            with self.assertRaises(CandleGap):
                validate_rows(values, "TESTUSDT", 0, 2 * MINUTE)

    def test_inactive_instrument_stops_before_candle_request(self):
        calls = []
        def fetch(path, params=None):
            calls.append(path)
            return {"serverTime": 40 * DAY} if path.endswith("time") else {"symbols": []}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "not an active"):
                prepare(directory, "SKYAIUSDT", fetch=fetch, pause=lambda _: None)
        self.assertEqual(len(calls), 2)

    def test_access_restriction_stops_without_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            registration = {"symbol": "SKYAIUSDT", "days": 30,
                            "warmup_start_ms": 0, "end_ms": 31 * DAY}
            (Path(directory) / "registration.json").write_text(json.dumps(registration))
            calls = []
            def fetch(path, params):
                calls.append(path)
                raise HTTPError(path, 429, "rate limited", {}, None)
            with self.assertRaises(HTTPError):
                prepare(directory, "SKYAIUSDT", fetch=fetch, pause=lambda _: None)
            self.assertEqual(len(calls), 1)
            self.assertFalse((Path(directory) / "dataset.json").exists())

    def test_offline_zero_trade_replay_and_independent_hash_verifier(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            candles = cache / "candles.json"
            candles.write_text(json.dumps([row(i) for i in range(120)]))
            funding = cache / "funding.json"
            funding.write_text("[]")
            dataset = {"symbol": "SKYAIUSDT", "days": 10, "start_ms": DAY,
                       "end_ms": 11 * DAY, "warmup_start_ms": 0,
                       "periods": periods(DAY, 11 * DAY), "tick": ".01",
                       "configs": json.loads(json.dumps([asdict(Config(mode=m)) for m in ("break", "retest")], default=str)),
                       "costs": json.loads(json.dumps(asdict(Costs()), default=str)),
                       "candles": str(candles), "funding": str(funding), "zero_volume_minutes": 0,
                       "manifest": [record_file(candles), record_file(funding)], "data_status": "EXPLORATORY"}
            (cache / "dataset.json").write_text(json.dumps(dataset))
            output = cache / "report.json"
            bars = validate_rows([row(i) for i in range(120)], "SKYAIUSDT", 0, 120 * MINUTE)
            with patch("signaltrading.symbol_backtest.validate_rows", return_value=bars), \
                 patch("signaltrading.symbol_backtest.validate_funding"), \
                 patch("signaltrading.symbol_backtest.detect", return_value=([], {}, {})):
                report = replay(cache, output)
            self.assertFalse(report["execution_eligible"])
            self.assertEqual(report["status"], "INSUFFICIENT_EVIDENCE")
            self.assertEqual(len(report["results"]), 12)
            self.assertTrue(verify(output)["verified"])
            with self.assertRaisesRegex(ValueError, "exists"):
                replay(cache, output)
            value = json.loads(output.read_text())
            value["results"]["development/break/cost1"]["net_pnl_usdt"] = "100"
            value.pop("study_hash")
            value["study_hash"] = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
            output.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "reconciliation"):
                verify(output)


class HealthTests(unittest.TestCase):
    def test_bad_sources_and_caches_are_reported_without_deletion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "signaltrading/__pycache__").mkdir(parents=True)
            source = root / "signaltrading/bad.py"
            source.write_bytes(b"\x00" * 10)
            cache = root / "signaltrading/__pycache__/bad.pyc"
            cache.write_bytes(b"invalid cache")
            report = inspect(root)
            self.assertFalse(report["ok"])
            self.assertEqual(report["source_errors"][0]["null_bytes"], 10)
            self.assertEqual(len(report["cache_errors"]), 1)
            moved = quarantine_caches(report, root / "backup")
            self.assertEqual(len(moved), 1)
            self.assertTrue(source.exists())
            self.assertFalse(cache.exists())
            self.assertEqual(Path(moved[0]["to"]).read_bytes(), b"invalid cache")


if __name__ == "__main__":
    unittest.main()