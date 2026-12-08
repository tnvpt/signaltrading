"""Recovered ETH study helper; new reports only, no orders or Telegram.

Preparation and verification contracts were recovered from surviving bytecode.
Original corrupted reports are deliberately not replaced or assigned new hashes.
"""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from signaltrading.m1_backtest import PERIODS, run
from signaltrading.m1_pullback import Config, MINUTE
from signaltrading.m1_risk import Costs
from signaltrading.session_vwap_expanded import (
    atomic_json, download, funding_history, record_file, utc_ms, validate_funding, verify_archive,
)
from signaltrading.watch import active_perpetuals, request_json


SYMBOL = "ETHUSDT"
MONTHS = tuple(f"2026-{month:02}" for month in range(5, 11))
CACHE = ROOT / "data/eth-m1-pullback-cache"
REPORT = ROOT / "data/eth-m1-pullback-recovered-01.json"
BASELINE = ROOT / "data/m1-pullback-study-01.json"


def check_frozen_baseline(report_path=BASELINE):
    """Reject corrupted artifacts or source changes rather than silently rehashing."""
    try:
        report = json.loads(Path(report_path).read_text())
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Baseline report is unreadable; preserve it and create a new recovery study") from exc
    records = {Path(item["path"]).name: item for item in report["manifest"]}
    selected = []
    for name in ("m1_pullback.py", "m1_risk.py", "m1_backtest.py"):
        current = record_file(ROOT / "signaltrading" / name)
        if name not in records or current["sha256"] != records[name]["sha256"]:
            raise ValueError(f"Frozen source changed: {name}; no silent ETH-specific tuning")
        selected.append(current)
    configs = json.loads(json.dumps([asdict(Config(mode=m)) for m in ("break", "retest")], default=str))
    if report["configs"] != configs:
        raise ValueError("Frozen configurations differ")
    if report["costs"] != json.loads(json.dumps(asdict(Costs()), default=str)):
        raise ValueError("Frozen costs differ")
    return selected


def prepare(cache, fetch=request_json, transfer=download, funding_fetch=funding_history):
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    dataset_path = cache / "dataset.json"
    if dataset_path.exists():
        dataset = json.loads(dataset_path.read_text())
        if tuple(dataset["symbols"]) != (SYMBOL,) or dataset["months"] != list(MONTHS):
            raise ValueError("Existing dataset does not match frozen ETH scope")
        for item in dataset["manifest"]:
            if record_file(item["path"])["sha256"] != item["sha256"]:
                raise ValueError("Prepared dataset input changed")
        return dataset
    start, end = utc_ms("2026-05-01"), utc_ms("2026-11-01")
    contract = active_perpetuals(fetch("/fapi/v1/exchangeInfo")).get(SYMBOL)
    if contract is None:
        raise ValueError("ETHUSDT is not an active USDT perpetual in metadata")
    filters = {item["filterType"]: item for item in contract["filters"]}
    tick = D(filters["PRICE_FILTER"]["tickSize"])
    if not tick.is_finite() or tick <= 0:
        raise ValueError("Positive ETH tick required")
    meta_path = cache / "instrument-at-download.json"
    if not meta_path.exists():
        atomic_json(meta_path, {"recorded_utc": datetime.now(timezone.utc).isoformat(),
                               "contract": contract, "historical_metadata_verified": False})
    else:
        old = json.loads(meta_path.read_text())["contract"]
        old_tick = next(f["tickSize"] for f in old["filters"] if f["filterType"] == "PRICE_FILTER")
        if D(old_tick) != tick:
            raise ValueError("Metadata tick changed during interrupted preparation")
    manifest, archives = [record_file(meta_path)], []
    for month in MONTHS:
        name = f"{SYMBOL}-1m-{month}.zip"
        file = cache / name
        url = f"https://data.binance.vision/data/futures/um/monthly/klines/{SYMBOL}/1m/{name}"
        transfer(url + ".CHECKSUM", str(file) + ".CHECKSUM")
        transfer(url, file)
        manifest.extend(({**verify_archive(file, str(file) + ".CHECKSUM"), "url": url},
                         {**record_file(str(file) + ".CHECKSUM"), "url": url + ".CHECKSUM"}))
        archives.append({"path": str(file.resolve()), "month": month})
    funding_path = cache / f"{SYMBOL}-funding.json"
    if not funding_path.exists():
        atomic_json(funding_path, funding_fetch(SYMBOL, start, end))
    funding = json.loads(funding_path.read_text())
    validate_funding(funding, SYMBOL, start, end)
    manifest.append(record_file(funding_path))
    dataset = {"symbols": {SYMBOL: {"archives": archives, "funding": str(funding_path.resolve())}},
               "months": list(MONTHS), "ticks": {SYMBOL: str(tick)}, "periods": PERIODS,
               "manifest": manifest, "metadata_limitation": "Current tick assumption, not verified historical filters",
               "selection": "User-selected ETHUSDT, fixed parameters from prior six-symbol study",
               "prepared_utc": datetime.now(timezone.utc).isoformat()}
    atomic_json(dataset_path, dataset)
    return dataset


def verify(report_path, cache):
    report = json.loads(Path(report_path).read_text())
    dataset = json.loads((Path(cache) / "dataset.json").read_text())
    for item in report["manifest"] + dataset["manifest"]:
        if record_file(item["path"])["sha256"] != item["sha256"]:
            raise ValueError("Source/data provenance mismatch: " + item["path"])
    digest_input = {key: value for key, value in report.items() if key != "study_hash"}
    if hashlib.sha256(json.dumps(digest_input, sort_keys=True).encode()).hexdigest() != report["study_hash"]:
        raise ValueError("Study hash mismatch")
    funding = json.loads(Path(dataset["symbols"][SYMBOL]["funding"]).read_text())
    trade_count = 0
    for key, result in report["results"].items():
        equity, previous_exit = D(result["initial_equity"]), -1
        fee = D(report["costs"]["fee"]) * int(key[-1])
        for trade in result["ledger"]:
            direction = trade["direction"]
            expected_funding = sum((-direction * D(row["fundingRate"]) * D(row["markPrice"])
                                    for row in funding if trade["entry_ms"] < row["fundingTime"] < trade["exit_ms"]), D(0))
            q, entry, exit_price = (D(trade[name]) for name in ("quantity", "entry", "exit"))
            expected_pnl = q * (direction * (exit_price - entry) - fee * (entry + exit_price) + expected_funding)
            if (trade["symbol"] != SYMBOL or expected_funding != D(trade["unit_funding_pnl"])
                    or abs(expected_pnl - D(trade["pnl_usdt"])) > D(".00000000001")
                    or trade["entry_ms"] < trade["decision_ms"] + MINUTE
                    or trade["decision_ms"] <= previous_exit or D(trade["equity_before"]) != equity):
                raise ValueError("Independent ETH trade/accounting verification failed")
            equity += D(trade["pnl_usdt"])
            if equity != D(trade["equity_after"]):
                raise ValueError("ETH equity ledger divergence")
            previous_exit = trade["exit_ms"]
            trade_count += 1
        if equity != D(result["final_equity"]) or equity - D(result["initial_equity"]) != D(result["net_pnl_usdt"]):
            raise ValueError("ETH account reconciliation failed")
    return {"verified": True, "ledger_rows_checked": trade_count, "result_groups": len(report["results"]),
            "source_and_data_hashes": True, "funding_checked_from_raw_records": True,
            "study_hash": report["study_hash"], "execution_eligible": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "run", "summary", "verify"))
    parser.add_argument("--cache", type=Path, default=CACHE)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--baseline", type=Path, help="Optional strict comparison; never rewrite old hashes")
    args = parser.parse_args()
    if args.baseline:
        check_frozen_baseline(args.baseline)
    if args.action == "prepare":
        prepare(args.cache)
    elif args.action == "run":
        prepare(args.cache)
        run(args.cache, args.report, symbols=(SYMBOL,))
        print(json.dumps(verify(args.report, args.cache), indent=2))
    elif args.action == "verify":
        print(json.dumps(verify(args.report, args.cache), indent=2))
    else:
        report = json.loads(args.report.read_text())
        print(json.dumps({k: {a: b for a, b in v.items() if a != "ledger"}
                          for k, v in report["results"].items()}, indent=2))


if __name__ == "__main__":
    main()