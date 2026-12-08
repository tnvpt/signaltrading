"""Frozen M5/M1 OHLC feasibility study; reused data, never live qualification.

Damaged source reconstructed against surviving local bytecode. New source hashes
must be recorded in new reports; historical report hashes are never rewritten.
"""

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path

from .m1_pullback import Config, MINUTE, Pullback
from .m1_risk import Costs, size, unit_plan
from .session_vwap_expanded import (
    atomic_json, read_archive, record_file, utc_ms, validate_funding, verify_archive,
)


PERIODS = (("development", "2026-05-01", "2026-09-01"),
           ("validation", "2026-09-01", "2026-10-01"),
           ("reused_chronological_check", "2026-10-01", "2026-11-01"))
SYMBOLS = ("BTCUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "LINKUSDT")
HOLD = 30


def path(bars, index, signal, funding, end, costs=None):
    """Per-base-unit path. One full waiting minute; SL wins intrabar ambiguity."""
    costs = costs or Costs()
    first, last = index + 2, index + 2 + HOLD - 1
    if last >= len(bars) or bars[last].close_ms > end:
        return None, "INCOMPLETE_HORIZON"
    window = bars[index:last+1]
    if any(a.close_ms != b.open_ms for a, b in zip(window, window[1:])):
        return None, "DATA_GAP"
    d, stop, target = signal["direction"], D(signal["stop"]), D(signal["target"])
    waiting = bars[index+1]
    if (waiting.low <= stop if d == 1 else waiting.high >= stop):
        return None, "STOP_BEFORE_ENTRY"
    reference = bars[first].open
    if abs(reference - D(signal["trigger"])) > D(".1") * D(signal["atr"]):
        return None, "ENTRY_DRIFT"
    if (reference <= stop or reference >= target) if d == 1 else (reference >= stop or reference <= target):
        return None, "BARRIER_BEFORE_ENTRY"
    plan, reason = unit_plan(signal, reference, costs)
    if reason:
        return None, reason
    entry = plan["entry"]
    settlements = [r for r in funding if bars[first].open_ms < r["fundingTime"] <= bars[last].close_ms]
    paid = set()
    funding_pnl = D(0)
    best, worst = D(0), D(0)
    ambiguous = 0
    for bar in bars[first:last+1]:
        for row in settlements:
            when = row["fundingTime"]
            if when not in paid and when <= bar.open_ms:
                funding_pnl -= d * D(row["fundingRate"]) * D(row["markPrice"])
                paid.add(when)
        stopped = bar.low <= stop if d == 1 else bar.high >= stop
        targeted = bar.high >= target if d == 1 else bar.low <= target
        if stopped:
            raw = min(stop, bar.open) if d == 1 else max(stop, bar.open)
            reason, ambiguous = "stop", int(targeted)
        elif targeted:
            raw, reason = target, "target_market_on_touch"
        else:
            raw, reason = bar.close, "timeout"
        # High-before-low envelope, not a reconstructed tick equity path.
        favorable = bar.high if d == 1 else bar.low
        adverse = raw if stopped else bar.low if d == 1 else bar.high
        if targeted:
            favorable = target
        best = max(best, d * (favorable - entry) - costs.fee * (entry + favorable) + funding_pnl)
        worst = min(worst, d * (adverse - entry) - costs.fee * (entry + adverse) + funding_pnl)
        if stopped or targeted:
            break
    exit_price = raw * (1 - d * costs.slip)
    pnl = d * (exit_price - entry) - costs.fee * (entry + exit_price) + funding_pnl
    worst = min(worst, pnl)
    return {**signal, "entry_ms": bars[first].open_ms, "exit_ms": bar.close_ms,
            "entry": str(entry), "exit": str(exit_price), "reason": reason,
            "unit_risk": str(plan["unit_risk"]), "unit_pnl": str(pnl),
            "unit_best": str(best), "unit_worst": str(worst),
            "unit_funding_pnl": str(funding_pnl), "ambiguous_bar": ambiguous,
            "funding_reserve_exceeded": -funding_pnl > costs.funding_reserve * entry}, None


def account(opportunities, *, equity=D("10000")):
    initial, peak, dd, busy = equity, equity, D(0), -1
    ledger, rejected = [], Counter()
    for signal, trade, reason in sorted(opportunities, key=lambda row: (row[0]["decision_ms"], row[0]["symbol"])):
        if signal["decision_ms"] <= busy:
            rejected["PORTFOLIO_OCCUPIED"] += 1
            continue
        if reason:
            rejected[reason] += 1
            continue
        # Fractional historical lots, NOT historical venue filter evidence.
        plan = {"entry": D(trade["entry"]), "unit_risk": D(trade["unit_risk"]), "unit_reward": D(0)}
        sizing, error = size(plan, equity, D(".00000001"), D(".00000001"), D(5))
        if error:
            rejected[error] += 1
            continue
        q = sizing["quantity"]
        pnl = q * D(trade["unit_pnl"])
        peak = max(peak, equity + q * D(trade["unit_best"]))
        dd = max(dd, (peak - (equity + q * D(trade["unit_worst"]))) / peak)
        ledger.append({**trade, "quantity": str(q), "pnl_usdt": str(pnl),
                       "net_r": str(pnl / (q * D(trade["unit_risk"]))),
                       "equity_before": str(equity), "equity_after": str(equity + pnl)})
        equity += pnl
        busy = trade["exit_ms"]
    positive = sum((D(t["pnl_usdt"]) for t in ledger if D(t["pnl_usdt"]) > 0), D(0))
    negative = -sum((D(t["pnl_usdt"]) for t in ledger if D(t["pnl_usdt"]) < 0), D(0))

    def group(key):
        return {name: {"trades": sum(t[key] == name for t in ledger),
                       "pnl_usdt": str(sum((D(t["pnl_usdt"]) for t in ledger if t[key] == name), D(0)))}
                for name in sorted({t[key] for t in ledger})}

    return {"initial_equity": str(initial), "final_equity": str(equity),
            "net_pnl_usdt": str(equity-initial), "return_pct": str(100*(equity/initial-1)),
            "trades": len(ledger), "wins": sum(D(t["pnl_usdt"]) > 0 for t in ledger),
            "profit_factor": str(positive/negative) if negative else None,
            "ohlc_adverse_envelope_drawdown_pct": str(dd*100),
            "rejected": dict(rejected), "by_side": group("side"), "by_symbol": group("symbol"), "ledger": ledger}


def qualification(results):
    """Keep registered numeric gates; they never authorize live trading."""
    output = {}
    for mode in ("break", "retest"):
        failures = []
        for name in ("validation", "reused_chronological_check"):
            if f"{name}/{mode}/cost1" not in results:
                failures.append("MISSING_PERIOD")
                continue
            base, stress = (results[f"{name}/{mode}/cost{cost}"] for cost in (1, 2))
            if base["trades"] < 100:
                failures.append(name + ":INSUFFICIENT_TRADES")
            if D(base["net_pnl_usdt"]) <= 0:
                failures.append(name + ":NONPOSITIVE_PNL")
            if base["profit_factor"] is None or D(base["profit_factor"]) < D("1.2"):
                failures.append(name + ":PROFIT_FACTOR")
            if D(base["ohlc_adverse_envelope_drawdown_pct"]) > 5:
                failures.append(name + ":DRAWDOWN")
            if D(stress["net_pnl_usdt"]) < 0 or stress["trades"] < 100:
                failures.append(name + ":STRESS")
        output[mode] = {"historical_numeric_gates_pass": not failures,
                        "status": "REJECTED_OR_INSUFFICIENT" if failures else "INSUFFICIENT_EVIDENCE",
                        "failures": failures, "execution_eligible": False,
                        "reason": "Reused OHLC data cannot qualify live trading; independent forward evidence required"}
    return output


def run(cache, output, symbols=SYMBOLS, periods=PERIODS):
    cache, output = Path(cache), Path(output)
    if output.exists():
        raise ValueError("Report already exists; choose new output; preserve experiments")
    dataset = json.loads((cache / "dataset.json").read_text())
    report = {"profile": "m5-m1-feasibility-1", "created_utc": datetime.now(timezone.utc).isoformat(),
              "data_status": "REUSED_EXPLORATORY_NOT_UNTOUCHED",
              "configs": [asdict(Config(mode=m)) for m in ("break", "retest")],
              "costs": asdict(Costs()),
              "funding_boundary_convention": "charged at bar open; entry-at-settlement excluded",
              "execution_eligible": False, "alert_status": "WATCH_ONLY", "manifest": [],
              "limitations": ["OHLC fills and one-minute entry delay, not M1 live execution evidence",
                              "No historical depth, spread, mark-price liquidation or historical lot filters",
                              "Fixed current-survivor universe; previous research reused these periods",
                              "Drawdown is conservative OHLC envelope, not observed mark-to-market"], "results": {}}
    for filename in ("m1_pullback.py", "m1_risk.py", "m1_backtest.py"):
        report["manifest"].append(record_file(Path(__file__).with_name(filename)))
    pools = {(name, mode, cost): [] for name, _, _ in periods for mode in ("break", "retest") for cost in (1, 2)}
    funnels = {}
    for symbol in symbols:
        info = dataset["symbols"][symbol]
        bars = []
        for archive in info["archives"]:
            file = Path(archive["path"])
            report["manifest"].append(verify_archive(file, str(file) + ".CHECKSUM"))
            bars.extend(read_archive(file, symbol, archive["month"]))
        funding_path = Path(info["funding"])
        report["manifest"].append(record_file(funding_path))
        funding = json.loads(funding_path.read_text())
        validate_funding(funding, symbol, bars[0].open_ms, bars[-1].close_ms)
        tick = D(dataset["ticks"][symbol])
        print("loaded", symbol, len(bars), flush=True)
        for name, left_day, right_day in periods:
            left, right = utc_ms(left_day), utc_ms(right_day)
            first = max(0, (left - bars[0].open_ms) // MINUTE - 300)
            engines = {mode: Pullback(tick, Config(mode=mode)) for mode in ("break", "retest")}
            for i in range(first, len(bars)):
                bar = bars[i]
                if bar.close_ms > right:
                    break
                for mode, engine in engines.items():
                    found = engine.consume(bar)
                    if not found or not left + 60 * MINUTE <= found["detection_ms"] <= found["decision_ms"] < right - 32 * MINUTE:
                        continue
                    for cost in (1, 2):
                        trade, reason = path(bars, i, found, funding, right,
                                             Costs(fee=D(".0005") * cost, slip=D(".0005") * cost))
                        pools[name, mode, cost].append((found, trade, reason))
            for mode, engine in engines.items():
                funnels[f"{symbol}/{name}/{mode}"] = dict(engine.funnel)
            print("detected", symbol, name, flush=True)
    for (name, mode, cost), opportunities in pools.items():
        report["results"][f"{name}/{mode}/cost{cost}"] = account(opportunities)
    report["funnels"] = funnels
    report["qualification"] = qualification(report["results"])
    report["study_hash"] = hashlib.sha256(json.dumps(report, default=str, sort_keys=True).encode()).hexdigest()
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(output, report)
    for key, result in report["results"].items():
        print(key, "trades", result["trades"], "pnl", result["net_pnl_usdt"], "PF", result["profit_factor"], flush=True)
    print("qualification", report["qualification"], flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--symbols", nargs="+", default=list(SYMBOLS))
    args = parser.parse_args()
    run(args.cache, args.output, tuple(args.symbols))


if __name__ == "__main__":
    main()