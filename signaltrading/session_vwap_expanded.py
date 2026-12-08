"""Preregistered six-month VWAP replay. Public data only; never places orders."""

import argparse
from collections import Counter
import csv
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal as D
import hashlib
import io
import json
from pathlib import Path
import random
import re
import time
from urllib.error import HTTPError
from urllib.request import urlopen
import zipfile

from .candles import CandleGap, rest_candle
from .session_vwap_research import (
    Config, DAY, MINUTE, VARIANTS, aggregate_minutes, candidates, features,
    metrics, simulate,
)
from .watch import request_json


SYMBOLS = ("BTCUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "LINKUSDT")
MONTHS = tuple(f"2026-{month:02}" for month in range(5, 11))
PERIODS = ("development", "validation", "chronological_holdout")
PROFILE = "session-vwap-expanded-fixed-1"


def utc_ms(day):
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()*1000)


BOUNDS = tuple(map(utc_ms, ("2026-05-01", "2026-09-01", "2026-10-01", "2026-11-01")))


class DataAccessError(RuntimeError):
    """Stop without bypassing data access restrictions or rate limits."""


def record_file(path):
    path = Path(path).resolve()
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024*1024), b""):
            digest.update(block)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError(f"Changed input: {path}")
    return {"path": str(path), "bytes": after.st_size, "mtime_ns": after.st_mtime_ns,
            "sha256": digest.hexdigest()}


def atomic_json(path, value):
    path = Path(path)
    temp = path.with_suffix(path.suffix+".part")
    temp.write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")
    temp.replace(path)


def download(url, path):
    path = Path(path)
    if path.exists():
        return
    temp = path.with_suffix(path.suffix+".part")
    if temp.exists():
        raise ValueError(f"Partial prior download exists; inspect before retry: {temp}")
    try:
        time.sleep(.25)
        with urlopen(url, timeout=60) as response, temp.open("xb") as handle:
            for block in iter(lambda: response.read(1024*1024), b""):
                handle.write(block)
    except HTTPError as exc:
        code, retry = exc.code, exc.headers.get("Retry-After", "unspecified")
        exc.close()
        raise DataAccessError(f"HTTP {code}; abort, no bypass; Retry-After={retry}; {url}") from None
    temp.replace(path)


def verify_archive(path, checksum):
    parts = Path(checksum).read_text(encoding="utf-8").strip().split()
    if (len(parts) != 2 or not re.fullmatch(r"[a-fA-F0-9]{64}", parts[0])
            or parts[1].lstrip("*") != Path(path).name):
        raise ValueError("Malformed or mismatched checksum sidecar")
    info = record_file(path)
    if info["sha256"].lower() != parts[0].lower():
        raise ValueError(f"Archive checksum mismatch: {path}")
    return info


def month_bounds(month):
    year, number = map(int, month.split("-"))
    following = f"{year+1}-01-01" if number == 12 else f"{year}-{number+1:02}-01"
    return utc_ms(month+"-01"), utc_ms(following)


def read_archive(path, symbol, month):
    start, end = month_bounds(month)
    cursor, bars = start, []
    with zipfile.ZipFile(path) as archive:
        filename = Path(path).stem+".csv"
        if archive.namelist() != [filename]:
            raise ValueError("Unexpected archive members")
        with archive.open(filename) as raw:
            for number, row in enumerate(csv.reader(io.TextIOWrapper(raw, encoding="utf-8")), 1):
                if number == 1 and row and row[0] == "open_time":
                    continue
                if len(row) < 7:
                    raise ValueError("Malformed archive candle")
                row[0], row[6] = int(row[0]), int(row[6])
                if row[0] != cursor or row[0] >= end:
                    raise CandleGap(f"{symbol} {month}: gap/duplicate/order at {cursor}")
                bar = rest_candle(symbol, "1m", row)
                if bar.volume <= 0:
                    raise CandleGap(f"{symbol}: zero-volume candle {bar.open_ms}")
                bars.append(bar)
                cursor = bar.close_ms
    if cursor != end:
        raise CandleGap(f"Incomplete archive: {symbol} {month}")
    return bars


def validate_funding(rows, symbol, start, end):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Funding is missing; do not silently assume zero")
    previous = None
    for row in rows:
        when = row["fundingTime"]
        rate, mark = D(row["fundingRate"]), D(row["markPrice"])
        if (type(when) is not int or row.get("symbol") != symbol
                or not start <= when < end or (previous is not None and when <= previous)
                or not rate.is_finite() or not mark.is_finite() or mark <= 0):
            raise ValueError("Invalid/duplicate/unordered funding record")
        if previous is not None and when-previous > 12*60*MINUTE:
            raise ValueError("Funding gap >12h; incomplete evidence")
        previous = when
    if rows[0]["fundingTime"]-start > 12*60*MINUTE or end-rows[-1]["fundingTime"] > 12*60*MINUTE:
        raise ValueError("Funding boundary coverage insufficient")


def funding_history(symbol, start, end, fetch=request_json):
    rows, cursor = [], start
    while cursor < end:
        time.sleep(.6)
        try:
            batch = fetch("/fapi/v1/fundingRate", {"symbol": symbol, "startTime": cursor,
                                                  "endTime": end-1, "limit": 1000})
        except HTTPError as exc:
            code, retry = exc.code, exc.headers.get("Retry-After", "unspecified")
            exc.close()
            raise DataAccessError(f"Funding HTTP {code}; abort, no bypass; Retry-After={retry}") from None
        if not isinstance(batch, list):
            raise ValueError("Invalid funding response")
        if not batch:
            break
        times = [r["fundingTime"] for r in batch]
        if (any(type(t) is not int or not cursor <= t < end for t in times)
                or any(a >= b for a, b in zip(times, times[1:]))):
            raise ValueError("Nonadvancing funding response")
        rows.extend(batch)
        cursor = times[-1]+1
        if len(batch) < 1000:
            break
    validate_funding(rows, symbol, start, end)
    return rows


def prepare(cache, ticks_path):
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    if (cache/"dataset.json").exists():
        raise ValueError("Dataset already prepared; use replay, do not overwrite provenance")
    manifest, instruments = [], {}
    for symbol in SYMBOLS:
        archives = []
        for month in MONTHS:
            name = f"{symbol}-1m-{month}.zip"
            path = cache/name
            url = f"https://data.binance.vision/data/futures/um/monthly/klines/{symbol}/1m/{name}"
            download(url+".CHECKSUM", str(path)+".CHECKSUM")
            download(url, path)
            manifest.append({**verify_archive(path, str(path)+".CHECKSUM"), "url": url})
            manifest.append({**record_file(str(path)+".CHECKSUM"), "url": url+".CHECKSUM"})
            archives.append({"path": str(path.resolve()), "month": month})
            print("archive verified", name, flush=True)
        funding_path = cache/(symbol+"-funding.json")
        if not funding_path.exists():
            atomic_json(funding_path, funding_history(symbol, BOUNDS[0], BOUNDS[-1]))
        rows = json.loads(funding_path.read_text())
        validate_funding(rows, symbol, BOUNDS[0], BOUNDS[-1])
        manifest.append({**record_file(funding_path), "source": "Binance /fapi/v1/fundingRate"})
        instruments[symbol] = {"archives": archives, "funding": str(funding_path.resolve())}
    ticks = json.loads(Path(ticks_path).read_text())
    if any(s not in ticks or not D(ticks[s]).is_finite() or D(ticks[s]) <= 0 for s in SYMBOLS):
        raise ValueError("Missing positive explicit tick assumptions")
    manifest.append(record_file(ticks_path))
    atomic_json(cache/"dataset.json", {"profile": PROFILE,
                "prepared_utc": datetime.now(timezone.utc).isoformat(),
                "symbols": instruments, "bounds": BOUNDS, "ticks": ticks,
                "manifest": manifest, "scope": "Fixed six-symbol historical case study"})
    print("PREPARED", cache/"dataset.json", flush=True)


def bootstrap_days(trades, start, end, *, draws=2000, seed=41):
    days = list(range(start//DAY, (end+DAY-1)//DAY))
    by_day = {day: [0.0, 0] for day in days}
    for trade in trades:
        day = trade["entry_ms"]//DAY
        if day not in by_day:
            raise ValueError("Trade outside bootstrap window")
        by_day[day][0] += float(trade["pnl_usdt"])
        by_day[day][1] += 1
    active = sum(count > 0 for _, count in by_day.values())
    if active < 20:
        return {"status": "INSUFFICIENT_BLOCKS", "active_days": active,
                "calendar_days": len(days), "ci95_mean_usdt_per_trade": None}
    rng, samples = random.Random(seed), []
    blocks = list(by_day.values())
    for _ in range(draws):
        selected = rng.choices(blocks, k=len(blocks))
        pnl, count = sum(p for p, _ in selected), sum(n for _, n in selected)
        if count:
            samples.append(pnl/count)
    samples.sort()
    return {"status": "EXPLORATORY_DAY_IID_NOT_MULTIPLICITY_CORRECTED",
            "active_days": active, "calendar_days": len(days), "draws": draws, "seed": seed,
            "ci95_mean_usdt_per_trade": [samples[int(.025*(len(samples)-1))],
                                         samples[int(.975*(len(samples)-1))]]}


def replay_symbol(minutes, funding, tick):
    bars = aggregate_minutes(minutes)
    values = features(bars)
    signals = candidates(bars, values)
    lookup = {bar.close_ms: i for i, bar in enumerate(minutes)}
    results = {}
    for p, left, right in zip(PERIODS, BOUNDS, BOUNDS[1:]):
        for hypothesis, mode in VARIANTS:
            for cost in (1, 2):
                ledger, rejected, busy, eligible = [], Counter(), -1, 0
                for signal in signals:
                    if signal["hypothesis"] != hypothesis or not left <= signal["decision_ms"] < right:
                        continue
                    eligible += 1
                    if p != "development" and signal["decision_ms"] < left+100*MINUTE:
                        rejected["BOUNDARY_FEATURE_EMBARGO"] += 1
                        continue
                    if signal["decision_ms"] <= busy:
                        rejected["OCCUPIED"] += 1
                        continue
                    trade, reason = simulate(minutes, lookup[signal["decision_ms"]], signal,
                                             mode, tick, funding, right, cost=cost)
                    if reason:
                        rejected[reason] += 1
                    else:
                        ledger.append(trade)
                        busy = trade["exit_ms"]
                if eligible != len(ledger)+sum(rejected.values()):
                    raise ValueError("Candidate/rejection accounting mismatch")
                results[f"{p}/{hypothesis}/{mode}/cost_{cost}x"] = {
                    "candidates": eligible, "rejected": dict(rejected),
                    "metrics": metrics(ledger), "ledger": ledger}
    return {"minutes": len(minutes), "five_minute_bars": len(bars),
            "regimes": dict(Counter(v["regime"] for v in values)),
            "candidates": dict(Counter(s["hypothesis"] for s in signals)),
            "qa": verify_features(bars, values, signals), "results": results}


def verify_features(bars, values, signals):
    checks = 0
    for length in (len(bars)//3, 2*len(bars)//3, len(bars)-12):
        partial = features(bars[:length])
        if partial != values[:length]:
            raise ValueError("Feature prefix mismatch")
        expected = [s for s in signals if s["decision_ms"] <= bars[length-1].close_ms]
        if candidates(bars[:length], partial) != expected:
            raise ValueError("Signal prefix mismatch")
        index = length-1
        day = bars[index].open_ms//DAY
        session = [b for b in bars[max(0, index-288):index+1] if b.open_ms//DAY == day]
        weight = sum(b.volume for b in session)
        mean = sum((b.high+b.low+b.close)/3*b.volume for b in session)/weight
        variance = sum(b.volume*((b.high+b.low+b.close)/3-mean)**2 for b in session)/weight
        tolerance = max(D(1), mean)*D("1e-20")
        if abs(mean-values[index]["vwap"]) > tolerance or abs(variance.sqrt()-values[index]["sigma"]) > tolerance:
            raise ValueError("Independent VWAP/sigma mismatch")
        checks += 1
    return {"prefix_checks": checks, "independent_formula_checks": checks}


def summary(trades, left, right):
    return {"metrics": metrics(trades), "uncertainty": bootstrap_days(trades, left, right),
            "by_side": {side: {"metrics": metrics([t for t in trades if t["side"] == side]),
                               "uncertainty": bootstrap_days([t for t in trades if t["side"] == side], left, right)}
                        for side in ("long", "short")},
            "by_symbol": {s: metrics([t for t in trades if t["symbol"] == s]) for s in SYMBOLS},
            "by_month": {month: metrics([t for t in trades if
                         datetime.fromtimestamp(t["entry_ms"]/1000, timezone.utc).strftime("%Y-%m") == month])
                         for month in MONTHS if month_bounds(month)[0] < right and month_bounds(month)[1] > left}}


def replay(dataset_path, output):
    dataset_path, output = Path(dataset_path).resolve(), Path(output).resolve()
    if output.exists() or output == dataset_path:
        raise ValueError("Use a new output path; never overwrite prior experiments")
    data = json.loads(dataset_path.read_text())
    if tuple(data["bounds"]) != BOUNDS or tuple(data["symbols"]) != SYMBOLS:
        raise ValueError("Dataset does not match preregistered scope")
    manifest = data["manifest"]+[record_file(dataset_path)]
    code_paths = [Path(__file__), Path(__file__).with_name("session_vwap_research.py"),
                  Path(__file__).with_name("candles.py"),
                  Path(__file__).resolve().parents[1]/"docs/SESSION_VWAP_EXPANDED.md"]
    code = [record_file(path) for path in code_paths]
    if output in {Path(info["path"]).resolve() for info in manifest+code}:
        raise ValueError("Output cannot replace input/code")
    for info in manifest:
        if record_file(info["path"]) != {k: info[k] for k in ("path", "bytes", "mtime_ns", "sha256")}:
            raise ValueError("Dataset provenance changed")
    results = {}
    for symbol, instrument in data["symbols"].items():
        minutes = []
        for entry in instrument["archives"]:
            minutes.extend(read_archive(entry["path"], symbol, entry["month"]))
        if minutes[0].open_ms != BOUNDS[0] or minutes[-1].close_ms != BOUNDS[-1]:
            raise ValueError("Incorrect candle window")
        funding = json.loads(Path(instrument["funding"]).read_text())
        validate_funding(funding, symbol, BOUNDS[0], BOUNDS[-1])
        results[symbol] = replay_symbol(minutes, funding, D(data["ticks"][symbol]))
        print("replayed", symbol, results[symbol]["candidates"], flush=True)
        del minutes
    combined = {}
    for period, left, right in zip(PERIODS, BOUNDS, BOUNDS[1:]):
        for hypothesis, mode in VARIANTS:
            for cost in (1, 2):
                key = f"{period}/{hypothesis}/{mode}/cost_{cost}x"
                trades = [t for r in results.values() for t in r["results"][key]["ledger"]]
                rejected = Counter()
                for r in results.values():
                    rejected.update(r["results"][key]["rejected"])
                combined[key] = {**summary(trades, left, right), "rejected": dict(rejected),
                                 "candidates": sum(r["results"][key]["candidates"] for r in results.values())}
    for hypothesis, mode in VARIANTS:
        for cost in (1, 2):
            suffix = f"{hypothesis}/{mode}/cost_{cost}x"
            trades = [t for r in results.values() for key, row in r["results"].items()
                      if key.endswith("/"+suffix) for t in row["ledger"]]
            combined["all/"+suffix] = summary(trades, BOUNDS[0], BOUNDS[-1])
    for info in manifest+code:
        if record_file(info["path"]) != {k: info[k] for k in ("path", "bytes", "mtime_ns", "sha256")}:
            raise ValueError("Data/code changed during backtest")
    report = {"profile": PROFILE, "created_utc": datetime.now(timezone.utc).isoformat(),
              "status": "RESEARCH_ONLY_NOT_PROFITABILITY_CERTIFIED", "execution_eligible": False,
              "config": asdict(Config()), "symbols": results, "combined": combined,
              "bounds_utc": [datetime.fromtimestamp(ms/1000, timezone.utc).isoformat() for ms in BOUNDS],
              "manifest": manifest, "code_manifest": code,
              "limitations": ["Selected six surviving symbols; no as-of historical all-market claim",
                              "Chronological holdout may have been used by other project research",
                              "Same rules, no parameter fit; no supplied original Pine parity",
                              "Independent fixed-budget accounts, aggregate PnL NOT portfolio return",
                              "Fees/slippage assumptions; no historical bid/ask/depth or actual fills",
                              "Funding coverage heuristic, not source certification; funding not risk-reserved",
                              "No lot/min-notional, margin/liquidation, marked-equity drawdown or daily latch",
                              "Day-IID bootstrap exploratory, not corrected for multiple comparisons",
                              "Positive PnL does not imply stable live profitability or trading approval"]}
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(output, report)
    for key, row in combined.items():
        m = row["metrics"]
        print(key, "n=", m["trades"], "pnl=", round(m["pnl_usdt"], 4),
              "PF=", round(m["profit_factor"], 3) if m["profit_factor"] is not None else None,
              "CI=", row["uncertainty"]["ci95_mean_usdt_per_trade"], flush=True)
    print("COMPLETE", output, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "replay"))
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--ticks", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.action == "prepare":
        if args.ticks is None:
            parser.error("prepare requires --ticks")
        prepare(args.cache, args.ticks)
    else:
        if args.output is None:
            parser.error("replay requires --output")
        replay(args.cache/"dataset.json", args.output)


if __name__ == "__main__":
    main()