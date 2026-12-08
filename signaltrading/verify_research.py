"""Offline correctness checks against recorded real candles; never sends orders."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from .candles import Candle, CandleGap
from .momentum_research import Lifecycle, load_logs, study
from .short_watch import five_minute_bars


def replay(bars, batch_size):
    engine, signals, gaps = Lifecycle(), [], 0
    for offset in range(0, len(bars), batch_size):
        for bar in bars[offset:offset+batch_size]:
            try:
                signals.extend(engine.consume(bar, bar.close_ms))
            except CandleGap:
                gaps += 1
                if bar.volume > 0:
                    engine.consume(bar, bar.close_ms)
    return {"signals": signals, "audit": engine.audit, "gaps": gaps}


def reference_five(bars):
    """Independent bucket implementation; incomplete or discontinuous groups excluded."""
    buckets = defaultdict(list)
    for bar in bars:
        buckets[bar.open_ms//300000*300000].append(bar)
    output = []
    for opened, group in sorted(buckets.items()):
        if len(group) != 5 or [bar.open_ms for bar in group] != list(range(opened, opened+300000, 60000)):
            continue
        output.append(Candle(group[0].symbol, "5m", opened, opened+300000,
                             group[0].open, max(bar.high for bar in group),
                             min(bar.low for bar in group), group[-1].close,
                             sum(bar.volume for bar in group)))
    return output


def verify(groups):
    checks, failures = [], []
    for symbol, bars in sorted(groups.items()):
        sequential = replay(bars, 1)
        batched = replay(bars, 137)
        parity = sequential == batched
        prefix_ok = True
        for fraction in (1, 2, 3):
            prefix = bars[:len(bars)*fraction//4]
            if not prefix:
                continue
            result = replay(prefix, 1)
            cutoff = prefix[-1].close_ms
            prefix_ok &= result["signals"] == [row for row in sequential["signals"]
                                               if row["decision_ms"] <= cutoff]
            prefix_ok &= result["audit"] == [row for row in sequential["audit"]
                                             if row["known_ms"] <= cutoff]
        # Production aggregation assumes continuous input. Validate separately per clean segment.
        segments, segment = [], []
        for bar in bars:
            if segment and bar.open_ms != segment[-1].close_ms:
                segments.append(segment)
                segment = []
            segment.append(bar)
        if segment:
            segments.append(segment)
        aggregate_ok = all(five_minute_bars(segment) == reference_five(segment)
                           for segment in segments)
        row = {"symbol": symbol, "candles": len(bars), "batch_parity": parity,
               "prefix_invariance": bool(prefix_ok), "independent_5m_arithmetic": aggregate_ok,
               "signals": len(sequential["signals"]), "gaps_or_invalid": sequential["gaps"]}
        checks.append(row)
        if not (parity and prefix_ok and aggregate_ok):
            failures.append(symbol)
    return {"status": "PASS" if checks and not failures else "FAIL",
            "symbols": len(checks), "candles": sum(row["candles"] for row in checks),
            "failures": failures, "checks": checks,
            "scope": "Recorded-candle correctness only; not live arrival/quote/execution validation"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() in {path.resolve() for path in args.input}:
        parser.error("Output must not overwrite source")
    # Immutable snapshots are preferred; detect append/change during reading and hashing.
    before = {str(path.resolve()): (path.stat().st_size, path.stat().st_mtime_ns) for path in args.input}
    groups, counts = load_logs(args.input, quarantine_conflicts=True)
    report = verify(groups)
    report["input_counts"] = counts
    report["research"] = study(groups)
    hashes = {}
    for path in args.input:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024*1024), b""):
                digest.update(chunk)
        hashes[str(path.resolve())] = digest.hexdigest()
    after = {str(path.resolve()): (path.stat().st_size, path.stat().st_mtime_ns) for path in args.input}
    report["source_unchanged"] = before == after
    report["sha256"] = hashes
    if before != after:
        report["status"] = "INVALID_MUTATING_INPUT"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, default=str, indent=2), encoding="utf-8")
    print(json.dumps({key: report[key] for key in
                      ("status", "symbols", "candles", "failures", "source_unchanged", "input_counts")}, indent=2))
    raise SystemExit(0 if report["status"] == "PASS" else 2)


if __name__ == "__main__":
    main()