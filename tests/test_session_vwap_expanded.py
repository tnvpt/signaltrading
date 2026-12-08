from decimal import Decimal as D
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from signaltrading.candles import CandleGap
from signaltrading.session_vwap_expanded import (
    BOUNDS, DAY, MINUTE, bootstrap_days, funding_history, read_archive,
    record_file, replay_symbol, validate_funding, verify_archive, verify_features,
)
from signaltrading.session_vwap_research import aggregate_minutes, candidates, features
from test_session_vwap_research import bar, signal


def funding_row(when, symbol="BTCUSDT"):
    return {"symbol": symbol, "fundingTime": when, "fundingRate": ".0001", "markPrice": "100"}


class ArchiveTests(unittest.TestCase):
    def test_checksum_correct_wrong_and_mismatched_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            path, sidecar = Path(directory)/"x.zip", Path(directory)/"x.zip.CHECKSUM"
            path.write_bytes(b"fixture")
            sha = hashlib.sha256(b"fixture").hexdigest()
            sidecar.write_text(sha+"  x.zip\n")
            self.assertEqual(verify_archive(path, sidecar)["sha256"], sha)
            sidecar.write_text("0"*64+"  x.zip\n")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                verify_archive(path, sidecar)
            sidecar.write_text(sha+"  y.zip\n")
            with self.assertRaisesRegex(ValueError, "mismatched checksum"):
                verify_archive(path, sidecar)

    def archive(self, directory, rows):
        path = Path(directory)/"BTCUSDT-1m-2026-05.zip"
        with zipfile.ZipFile(path, "w") as handle:
            handle.writestr(path.stem+".csv", rows)
        return path

    def test_csv_header_exclusive_close_and_full_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.archive(directory,
                "open_time,open,high,low,close,volume,close_time\n"
                "0,100,101,99,100,1,59999\n60000,100,101,99,100,1,119999\n")
            with patch("signaltrading.session_vwap_expanded.month_bounds", return_value=(0, 120000)):
                bars = read_archive(path, "BTCUSDT", "2026-05")
            self.assertEqual(len(bars), 2)
            self.assertEqual(bars[-1].close_ms, 120000)

    def test_gaps_duplicates_zero_and_truncation_fail_closed(self):
        examples = ("0,100,101,99,100,1,59999\n120000,100,101,99,100,1,179999\n",
                    "0,100,101,99,100,1,59999\n0,100,101,99,100,1,59999\n",
                    "0,100,101,99,100,0,59999\n", "0,100,101,99,100,1,59999\n")
        for text in examples:
            with tempfile.TemporaryDirectory() as directory:
                path = self.archive(directory, text)
                with patch("signaltrading.session_vwap_expanded.month_bounds", return_value=(0, 120000)):
                    with self.assertRaises(CandleGap):
                        read_archive(path, "BTCUSDT", "2026-05")

    def test_record_file_hashes_content(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"x"
            path.write_bytes(b"abc")
            info = record_file(path)
            self.assertEqual(info["bytes"], 3)
            self.assertEqual(info["sha256"], hashlib.sha256(b"abc").hexdigest())


class FundingTests(unittest.TestCase):
    def test_valid_eight_hour_grid(self):
        rows = [funding_row(i*8*60*MINUTE) for i in range(3)]
        validate_funding(rows, "BTCUSDT", 0, DAY)

    def test_missing_duplicates_order_wrong_symbol_nonfinite_rejected(self):
        valid = [funding_row(i*8*60*MINUTE) for i in range(3)]
        for rows in ([], valid+valid[-1:], valid[::-1],
                     [funding_row(0, "ETHUSDT")]+valid[1:],
                     [{**valid[0], "markPrice": "NaN"}]+valid[1:],
                     [{**valid[0], "fundingRate": "Infinity"}]+valid[1:]):
            with self.assertRaises(ValueError):
                validate_funding(rows, "BTCUSDT", 0, DAY)

    def test_internal_and_boundary_funding_gaps_rejected(self):
        for rows in ([funding_row(0), funding_row(16*60*MINUTE)],
                     [funding_row(16*60*MINUTE)], [funding_row(0)]):
            with self.assertRaises(ValueError):
                validate_funding(rows, "BTCUSDT", 0, DAY)

    def test_paginated_funding_advances_one_millisecond(self):
        rows = [funding_row(i*MINUTE) for i in range(1001)]
        calls = []
        def fetch(path, params):
            calls.append(params)
            return rows[:1000] if len(calls) == 1 else rows[1000:]
        with patch("signaltrading.session_vwap_expanded.time.sleep"):
            result = funding_history("BTCUSDT", 0, 1001*MINUTE, fetch)
        self.assertEqual(len(result), 1001)
        self.assertEqual(calls[1]["startTime"], 999*MINUTE+1)
        self.assertEqual(calls[1]["endTime"], 1001*MINUTE-1)

    def test_nonadvancing_and_empty_funding_fail(self):
        with patch("signaltrading.session_vwap_expanded.time.sleep"):
            for rows in ([], [funding_row(0), funding_row(0)]):
                with self.assertRaises(ValueError):
                    funding_history("BTCUSDT", 0, DAY, lambda p, a: rows)


class ReportingTests(unittest.TestCase):
    def test_bootstrap_requires_twenty_active_days(self):
        self.assertEqual(bootstrap_days([], 0, 30*DAY)["status"], "INSUFFICIENT_BLOCKS")
        trades = [{"entry_ms": i*DAY, "pnl_usdt": D(1)} for i in range(19)]
        self.assertIsNone(bootstrap_days(trades, 0, 30*DAY)["ci95_mean_usdt_per_trade"])

    def test_bootstrap_includes_inactive_days_and_is_reproducible(self):
        trades = [{"entry_ms": i*DAY, "pnl_usdt": D(i%3-1)} for i in range(20)]
        first = bootstrap_days(trades, 0, 30*DAY, draws=100)
        self.assertEqual(first, bootstrap_days(trades, 0, 30*DAY, draws=100))
        self.assertEqual(first["calendar_days"], 30)
        self.assertEqual(first["active_days"], 20)
        self.assertEqual(len(first["ci95_mean_usdt_per_trade"]), 2)
        with self.assertRaises(ValueError):
            bootstrap_days(trades, DAY, 30*DAY)

    def test_prefix_and_independent_formula_verifier(self):
        bars = aggregate_minutes([bar(i) for i in range(2*1440)])
        values = features(bars)
        self.assertEqual(verify_features(bars, values, candidates(bars, values)),
                         {"prefix_checks": 3, "independent_formula_checks": 3})

    def test_partition_embargo_counters_and_side_preserved(self):
        minutes = [bar(i) for i in range(3*1440)]
        signals = [{**signal(), "decision_ms": t} for t in
                   (300000, DAY+300000, DAY+101*MINUTE, 2*DAY+300000, 2*DAY+101*MINUTE)]
        with patch("signaltrading.session_vwap_expanded.BOUNDS", (0, DAY, 2*DAY, 3*DAY)), \
             patch("signaltrading.session_vwap_expanded.candidates", return_value=signals), \
             patch("signaltrading.session_vwap_expanded.verify_features", return_value={}):
            result = replay_symbol(minutes, [], D(".01"))
        for period, count in (("development", 1), ("validation", 2), ("chronological_holdout", 2)):
            row = result["results"][f"{period}/range/fixed2r/cost_1x"]
            self.assertEqual(row["candidates"], count)
            self.assertEqual(row["metrics"]["trades"], 1)
            self.assertEqual(count, len(row["ledger"])+sum(row["rejected"].values()))
            if period != "development":
                self.assertEqual(row["rejected"]["BOUNDARY_FEATURE_EMBARGO"], 1)


if __name__ == "__main__":
    unittest.main()