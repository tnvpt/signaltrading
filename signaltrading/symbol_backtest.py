"""Public-data single-symbol M5/M1 research. No orders, Telegram or credentials.

Prepare freezes a calendar window before downloading prices. Replay is offline,
keeps both trigger variants/cost scenarios and reports rejected candidates too.
"""

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
import re
import time

from .candles import CandleGap, rest_candle
from .m1_backtest import HOLD, account, path
from .m1_pullback import Config, MINUTE, Pullback
from .m1_risk import Costs
from .session_vwap_expanded import atomic_json, funding_history, record_file, validate_funding
from .watch import active_perpetuals, request_json


DAY = 1440 * MINUTE
PROFILE = "symbol-m5-m1-recovery-study-1"


def symbol_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z0-9]+USDT", value):
        raise ValueError("Expected an uppercase USDT symbol")
    return value


def periods(start, end):
    if type(start) is not int or type(end) is not int or start % DAY or end % DAY:
        raise ValueError("Study boundaries must be UTC midnights")
    days = (end - start) // DAY
    if days < 10:
        raise ValueError("At least ten full UTC days required")
    a, b = start + (days * 6 // 10) * DAY, start + (days * 8 // 10) * DAY
    return (("development", start, a), ("validation", a, b), ("chronological_check", b, end))


def read_json(file):
    try:
        return json.loads(Path(file).read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"Unreadable research JSON; preserve and regenerate separately: {file}") from exc


def validate_rows(rows, symbol, start, end):
    """No filled-in missing candles or implicit truncation; retain zero-volume bars."""
    if not isinstance(rows, list) or len(rows) != (end - start) // MINUTE:
        raise CandleGap("Incomplete 1m coverage")
    bars = []
    for i, row in enumerate(rows):
        bar = rest_candle(symbol, "1m", row)
        if bar.open_ms != start + i * MINUTE or bar.close_ms > end:
            raise CandleGap("Gap, duplicate, unordered or out-of-window candle")
        bars.append(bar)
    return bars


def verify_files(manifest):
    for item in manifest:
        current = record_file(item["path"])
        if current["sha256"] != item["sha256"] or current["bytes"] != item["bytes"]:
            raise ValueError("Source/data provenance mismatch: " + item["path"])


def prepare(cache, symbol, *, days=30, fetch=request_json, pause=time.sleep, funding_fetch=funding_history):
    cache, symbol = Path(cache).resolve(), symbol_name(symbol)
    if type(days) is not int or not 10 <= days <= 365:
        raise ValueError("days must be an integer in 10..365")
    cache.mkdir(parents=True, exist_ok=True)
    dataset_file, registration_file = cache / "dataset.json", cache / "registration.json"
    if dataset_file.exists():
        dataset = read_json(dataset_file)
        if dataset["symbol"] != symbol or dataset["days"] != days:
            raise ValueError("Prepared dataset scope differs; use another directory")
        verify_files(dataset["manifest"])
        return dataset
    if registration_file.exists():
        registration = read_json(registration_file)
        if registration["symbol"] != symbol or registration["days"] != days:
            raise ValueError("Registered scope differs; do not overwrite")
    else:
        clock = fetch("/fapi/v1/time")["serverTime"]
        contract = active_perpetuals(fetch("/fapi/v1/exchangeInfo")).get(symbol)
        if contract is None or contract.get("underlyingType") != "COIN":
            raise ValueError("Symbol is not an active coin USDT perpetual")
        end = clock // DAY * DAY
        start = end - days * DAY
        if contract.get("onboardDate", clock) > start - DAY:
            raise ValueError("Insufficient listing history for the fixed study and warmup")
        tick = D(next(f["tickSize"] for f in contract["filters"] if f["filterType"] == "PRICE_FILTER"))
        if not tick.is_finite() or tick <= 0:
            raise ValueError("Positive tick required")
        registration = {"profile": PROFILE, "symbol": symbol, "days": days, "start_ms": start,
                        "end_ms": end, "warmup_start_ms": start - DAY,
                        "periods": periods(start, end), "tick": str(tick), "instrument": contract,
                        "registered_server_ms": clock, "configs": [asdict(Config(mode=m)) for m in ("break", "retest")],
                        "costs": asdict(Costs()), "execution_eligible": False,
                        "data_status": "USER_SELECTED_SYMBOL_EXPLORATORY_NOT_UNTOUCHED"}
        atomic_json(registration_file, registration)
    start, end = registration["warmup_start_ms"], registration["end_ms"]
    cursor, rows, page_manifest = start, [], []
    while cursor < end:
        page_file = cache / f"klines-{cursor}.json"
        if page_file.exists():
            batch = read_json(page_file)
        else:
            pause(.3)
            batch = fetch("/fapi/v1/klines", {"symbol": symbol, "interval": "1m", "startTime": cursor,
                                             "endTime": end - 1, "limit": 1000})
            if not isinstance(batch, list) or not batch:
                raise CandleGap("Missing or malformed public candle page")
            atomic_json(page_file, batch)
        if not batch or batch[0][0] != cursor or batch[-1][0] < cursor or batch[-1][0] >= end:
            raise CandleGap("Nonadvancing/out-of-window candle page")
        for i, row in enumerate(batch):
            if row[0] != cursor + i * MINUTE:
                raise CandleGap("Missing or duplicate minute inside public response")
        rows.extend(batch)
        cursor = batch[-1][0] + MINUTE
        page_manifest.append(record_file(page_file))
        atomic_json(cache / "progress.json", {"status": "PREPARING", "pages": len(page_manifest),
                                             "bars": len(rows), "next_open_ms": cursor})
    bars = validate_rows(rows, symbol, start, end)
    funding_file = cache / "funding.json"
    if not funding_file.exists():
        atomic_json(funding_file, funding_fetch(symbol, start, end, fetch=fetch))
    validate_funding(read_json(funding_file), symbol, start, end)
    candles_file = cache / "candles.json"
    if candles_file.exists():
        if read_json(candles_file) != rows:
            raise ValueError("Existing merged candles differ")
    else:
        atomic_json(candles_file, rows)
    dataset = {**registration, "candles": str(candles_file), "funding": str(funding_file),
               "bars": len(bars), "zero_volume_minutes": sum(b.volume <= 0 for b in bars),
               "manifest": [record_file(registration_file), *page_manifest,
                            record_file(candles_file), record_file(funding_file)],
               "metadata_limitation": "Current tick only, not verified historical lot/fee/margin metadata"}
    atomic_json(dataset_file, dataset)
    atomic_json(cache / "progress.json", {"status": "PREPARED", "bars": len(bars), "dataset": str(dataset_file)})
    return dataset


def detect(bars, tick, start, end, mode):
    """Reset state at each split; warmup comes only from earlier bars."""
    engine = Pullback(tick, Config(mode=mode))
    indexed, excluded = [], Counter()
    earliest = start - DAY
    for i, bar in enumerate(bars):
        if bar.open_ms < earliest:
            continue
        if bar.close_ms > end:
            break
        # Warmup may build indicators, never carry a live setup or cooldown across a split.
        if bar.open_ms == start:
            engine.setup, engine.cooldown = None, 0
        try:
            found = engine.consume(bar)
        except CandleGap:
            excluded["ZERO_VOLUME_OR_DATA_INVALID"] += 1
            if bar.volume > 0:
                engine.consume(bar)
            continue
        if not found:
            continue
        if not start + 60 * MINUTE <= found["detection_ms"] <= found["decision_ms"] < end - 32 * MINUTE:
            excluded["BOUNDARY_EMBARGO_OR_PURGE"] += 1
        else:
            indexed.append((i, found))
    return indexed, dict(engine.funnel), dict(excluded)


def replay(cache, output):
    cache, output = Path(cache).resolve(), Path(output).resolve()
    if output.exists():
        raise ValueError("Output exists; preserve prior experiments and choose another path")
    dataset_file = cache / "dataset.json"
    dataset = read_json(dataset_file)
    verify_files(dataset["manifest"])
    configs = json.loads(json.dumps([asdict(Config(mode=m)) for m in ("break", "retest")], default=str))
    if dataset["configs"] != configs or dataset["costs"] != json.loads(json.dumps(asdict(Costs()), default=str)):
        raise ValueError("Registered detector parameters or costs changed; register a new study")
    if periods(dataset["start_ms"], dataset["end_ms"]) != tuple(tuple(p) for p in dataset["periods"]):
        raise ValueError("Study calendar changed")
    bars = validate_rows(read_json(dataset["candles"]), dataset["symbol"], dataset["warmup_start_ms"], dataset["end_ms"])
    funding = read_json(dataset["funding"])
    validate_funding(funding, dataset["symbol"], dataset["warmup_start_ms"], dataset["end_ms"])
    code = [record_file(Path(__file__).with_name(name)) for name in
            ("symbol_backtest.py", "m1_backtest.py", "m1_pullback.py", "m1_risk.py", "candles.py")]
    if output in {Path(v["path"]).resolve() for v in dataset["manifest"] + code + [record_file(dataset_file)]}:
        raise ValueError("Output cannot overwrite an input")
    report = {"profile": PROFILE, "created_utc": datetime.now(timezone.utc).isoformat(),
              "symbol": dataset["symbol"], "data_status": dataset["data_status"],
              "start_ms": dataset["start_ms"], "end_ms": dataset["end_ms"],
              "costs": asdict(Costs()), "configs": dataset["configs"], "periods": dataset["periods"],
              "bars": len(bars), "zero_volume_minutes": dataset["zero_volume_minutes"],
              "manifest": dataset["manifest"] + [record_file(dataset_file)] + code,
              "results": {}, "funnels": {}, "candidates": [], "execution_eligible": False,
              "status": "INSUFFICIENT_EVIDENCE", "alert_status": "WATCH_ONLY",
              "limitations": ["User-selected current-survivor instrument; no independent holdout claim",
                              "Historical OHLC, one extra minute before fill, stop-first ambiguity",
                              "Base fee/slippage 5bps per side, independent 2x-cost replay; assumptions not observed fills",
                              "Paper 10000 USDT per independent period/mode/cost, 1% modeled risk and 2x notional cap",
                              "Current tick assumption; fractional quantities, no historical lot/depth/liquidation checks",
                              "Funding at observed bar opens, entry settlement excluded; OHLC intrabar timing unknown",
                              "Drawdown is an OHLC envelope, not an observed marked-equity curve",
                              "Zero-volume minutes reset warmup and invalidate future trade coverage",
                              "Original damaged reports preserved, not rewritten or requalified"]}
    for name, start, end in dataset["periods"]:
        for mode in ("break", "retest"):
            indexed, funnel, excluded = detect(bars, D(dataset["tick"]), start, end, mode)
            report["funnels"][f"{name}/{mode}"] = {"detector": funnel, "excluded": excluded}
            report["candidates"].extend({**s, "period": name} for _, s in indexed)
            for cost in (1, 2):
                costs = Costs(fee=D(".0005") * cost, slip=D(".0005") * cost)
                opportunities = []
                for i, signal in indexed:
                    if any(b.volume <= 0 for b in bars[i:i + HOLD + 2]):
                        trade, reason = None, "DATA_INVALID_HORIZON"
                    else:
                        trade, reason = path(bars, i, signal, funding, end, costs)
                    opportunities.append((signal, trade, reason))
                result = account(opportunities)
                result["candidates"] = len(indexed)
                result["by_side_independent"] = {side: account([v for v in opportunities if v[0]["side"] == side])
                                                  for side in ("long", "short")}
                if len(indexed) != result["trades"] + sum(result["rejected"].values()):
                    raise ValueError("Candidate accounting mismatch")
                report["results"][f"{name}/{mode}/cost{cost}"] = result
            print("replayed", dataset["symbol"], name, mode, len(indexed), flush=True)
    verify_files(report["manifest"])
    canonical = json.loads(json.dumps(report, default=str))
    report["study_hash"] = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(output, report)
    return report


def verify(report_file):
    """Independent cash/funding equations, immutable input hashes and serial exposure."""
    report = read_json(report_file)
    verify_files(report["manifest"])
    expected_hash = hashlib.sha256(json.dumps({k: v for k, v in report.items() if k != "study_hash"},
                                             sort_keys=True).encode()).hexdigest()
    if report["study_hash"] != expected_hash or report["execution_eligible"]:
        raise ValueError("Invalid report hash or execution status")
    funding_file = next(v["path"] for v in report["manifest"] if Path(v["path"]).name == "funding.json")
    funding = read_json(funding_file)
    checked = 0
    for key, result in report["results"].items():
        fee = D(report["costs"]["fee"]) * int(key[-1])
        for account_result in [result, *result["by_side_independent"].values()]:
            equity, busy = D(account_result["initial_equity"]), -1
            for trade in account_result["ledger"]:
                q, entry, exit_ = (D(trade[n]) for n in ("quantity", "entry", "exit"))
                f = sum((-trade["direction"] * D(r["fundingRate"]) * D(r["markPrice"]) for r in funding
                         if trade["entry_ms"] < r["fundingTime"] < trade["exit_ms"]), D(0))
                pnl = q * (trade["direction"] * (exit_ - entry) - fee * (entry + exit_) + f)
                if (abs(pnl - D(trade["pnl_usdt"])) > D("1e-10") or f != D(trade["unit_funding_pnl"])
                        or trade["entry_ms"] < trade["decision_ms"] + MINUTE
                        or trade["decision_ms"] <= busy or equity != D(trade["equity_before"])):
                    raise ValueError("Trade accounting/timing verification failed")
                equity += D(trade["pnl_usdt"])
                if equity != D(trade["equity_after"]):
                    raise ValueError("Ledger equity divergence")
                busy = trade["exit_ms"]
                checked += 1
            if equity != D(account_result["final_equity"]) or equity - D(account_result["initial_equity"]) != D(account_result["net_pnl_usdt"]):
                raise ValueError("Account reconciliation failed")
    return {"verified": True, "ledger_rows_checked_including_side_accounts": checked,
            "result_groups": len(report["results"]), "study_hash": report["study_hash"], "execution_eligible": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "replay", "summary", "verify"))
    parser.add_argument("--symbol", default="SKYAIUSDT")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        dataset = prepare(args.cache, args.symbol, days=args.days)
        print(json.dumps({k: dataset[k] for k in ("symbol", "start_ms", "end_ms", "bars", "zero_volume_minutes")}, indent=2))
    else:
        if args.output is None:
            parser.error("--output is required for replay/summary/verify")
        if args.action == "replay":
            replay(args.cache, args.output)
            print(json.dumps(verify(args.output), indent=2))
        elif args.action == "verify":
            print(json.dumps(verify(args.output), indent=2))
        else:
            report = read_json(args.output)
            print(json.dumps({"status": report["status"], "symbol": report["symbol"],
                              "results": {k: {n: v for n, v in r.items() if n not in ("ledger", "by_side_independent")}
                                          for k, r in report["results"].items()}}, indent=2))


if __name__ == "__main__":
    main()