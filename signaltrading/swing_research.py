"""Evaluate slower Futures strategies with frozen chronological selection."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
from itertools import product
import json
from pathlib import Path
from statistics import mean

from .backtest_short import archive_minutes
from .long_short_research import COST, STRESS, eligible, stats
from .watch import active_perpetuals, request_json


HOUR = 3_600_000
DATES = tuple(int(datetime(2026, m, d, tzinfo=timezone.utc).timestamp() * 1000)
              for m, d in ((6, 9), (8, 1), (9, 1), (11, 1)))
RULES = tuple(product(("momentum", "breakout", "pullback", "reversion"),
                      (24, 72, 168), (24, 72), (.75, 1.5, 3.), ("both", "long", "short")))


def sign(value):
    return (value > 0) - (value < 0)


def results_for(symbol):
    candles = list(archive_minutes(symbol, DATES[0] - 192 * HOUR, DATES[-1], "1h"))
    bars = [(b.open_ms, *map(float, (b.open, b.high, b.low, b.close))) for b in candles]
    results = {}
    busy = {}
    for i in range(169, len(bars) - 1):
        time, opening, high, low, close = bars[i]
        entry_time, entry, *_ = bars[i+1]
        if entry_time < DATES[0] or entry_time % (6 * HOUR):
            continue
        period = 0 if entry_time < DATES[1] else 1 if entry_time < DATES[2] else 2
        atr = mean(max(bars[j][2] - bars[j][3], abs(bars[j][2] - bars[j-1][4]),
                       abs(bars[j][3] - bars[j-1][4])) for j in range(i-23,i+1))
        if atr <= close * .002:
            continue
        for window in (24, 72, 168):
            previous = bars[i-window:i]
            top = max(b[2] for b in previous)
            bottom = min(b[3] for b in previous)
            center = mean(b[4] for b in previous)
            trend = sign(close - bars[i-window][4])
            signals = {
                "momentum": trend if abs(close-bars[i-window][4]) > 2*atr else 0,
                "breakout": 1 if close > top else -1 if close < bottom else 0,
                "pullback": trend if sign(close-center) == trend
                and sign(close-opening) == trend and sign(bars[i-1][4]-bars[i-1][1]) == -trend else 0,
                "reversion": -1 if high > top > close else 1 if low < bottom < close else 0,
            }
            distance = 2.5 * atr
            size = min(10 / distance, 1000 / entry)
            for family, direction in signals.items():
                if not direction:
                    continue
                for horizon, multiple in product((24, 72), (.75, 1.5, 3.)):
                    if entry_time + horizon * HOUR > DATES[period+1]:
                        continue
                    side = "long" if direction == 1 else "short"
                    keys = [(family, window, horizon, multiple, side_key, period)
                            for side_key in ("both", side)]
                    keys = [key for key in keys if i+1 > busy.get(key, -1)]
                    if not keys:
                        continue
                    stop, target = entry-direction*distance, entry+direction*distance*multiple
                    if min(stop,target) <= 0:
                        continue
                    for j in range(i+1, i+1+horizon):
                        _, o, h, exit_low, c = bars[j]
                        if exit_low <= stop if direction == 1 else h >= stop:
                            price = min(stop,o) if direction == 1 else max(stop,o)
                            break
                        if h >= target if direction == 1 else exit_low <= target:
                            price = target
                            break
                    else:
                        price = c
                    row = (entry_time,bars[j][0]+HOUR,direction,
                           *(size*(direction*(price-entry)-cost*(price+entry)) for cost in (COST,STRESS)))
                    for key in keys:
                        busy[key] = j
                        results.setdefault(key, []).append(row)
    print(symbol, len(candles), flush=True)
    return results


def main():
    contracts = active_perpetuals(request_json("/fapi/v1/exchangeInfo"))
    pool = [s for s, c in contracts.items() if c.get("underlyingType") == "COIN" and
            s.isascii() and s.isalnum() and 0 < c.get("onboardDate",0) < DATES[0]-192*HOUR]
    symbols = sorted(pool, key=lambda s: hashlib.sha256(("swing-v1:"+s).encode()).digest())[:44]
    records = {}
    skipped = {}
    with ThreadPoolExecutor(max_workers=8) as executor:
        jobs = {s: executor.submit(results_for,s) for s in symbols}
        for s, job in jobs.items():
            try:
                rows = job.result()
            except (OSError, ValueError) as exc:
                skipped[s] = str(exc)
                continue
            for key, trades in rows.items():
                records.setdefault(key, []).extend(trades)
    ranked = []
    for rule in RULES:
        result = [stats(records.get((*rule,p),[])) for p in range(3)]
        ranked.append({"rule":rule,"train":result[0],"validation":result[1],"test":result[2]})
    shortlists = {}
    for side in ("both","long","short"):
        candidates = [r for r in ranked if r["rule"][-1] == side
                      and eligible(r["train"]) and eligible(r["validation"])]
        candidates.sort(key=lambda r:(r["validation"]["win_pct"],r["validation"]["average"]),reverse=True)
        shortlists[side] = {"count":len(candidates),"selected":candidates[0] if candidates else None}
    report = {"symbols":[s for s in symbols if s not in skipped],"skipped":skipped,
              "dates_utc":[datetime.fromtimestamp(t/1000,timezone.utc).isoformat() for t in DATES],
              "cost_per_side":COST,"stress_cost_per_side":STRESS,
              "shortlists":shortlists,"all":ranked}
    Path("data/long-short-swing-research.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(shortlists,indent=2))


if __name__ == "__main__":
    main()
