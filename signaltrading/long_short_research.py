"""Compare deterministic long/short strategies on chronological Futures samples."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
from statistics import mean, stdev

from .backtest_short import archive_minutes
from .short_watch import five_minute_bars


WINDOWS = (12, 24, 48)
MULTIPLES = (.6, 1., 1.5, 2.)
FAMILIES = ("breakout", "retest", "failed_break", "trend_pullback")
PERIODS = tuple(int(datetime(2026, month, 2 if month == 8 else 1,
                             tzinfo=timezone.utc).timestamp() * 1000)
                for month in (8, 9, 10, 11))
COST = .0015
STRESS = .0025
PAYOUTS = (COST, STRESS)


def market_signals(bars):
    prior = deque(maxlen=48)
    ema = None
    for i, (o, h, low, close) in enumerate(bars):
        previous_ema = ema
        ema = close if ema is None else ema + (close - ema) / 15
        if len(prior) == 48:
            recent = list(prior)
            prev = recent[-1]
            for window in WINDOWS:
                past = recent[-window:]
                high = max(x[1] for x in past)
                floor = min(x[2] for x in past)
                before = recent[-window-1:-1] if window < 48 else recent[:-1]
                old_high = max(x[1] for x in before)
                old_floor = min(x[2] for x in before)
                if close > high and close > o:
                    yield i, "breakout", window, 1
                if close < floor and close < o:
                    yield i, "breakout", window, -1
                if prev[3] > old_high and low <= old_high and close > old_high:
                    yield i, "retest", window, 1
                if prev[3] < old_floor and h >= old_floor and close < old_floor:
                    yield i, "retest", window, -1
                if h > high > close and close < o:
                    yield i, "failed_break", window, -1
                if low < floor < close and close > o:
                    yield i, "failed_break", window, 1
                if close > prev[1] and prev[3] < prev[0] and close > ema > past[0][3] and ema > previous_ema:
                    yield i, "trend_pullback", window, 1
                if close < prev[2] and prev[3] > prev[0] and close < ema < past[0][3] and ema < previous_ema:
                    yield i, "trend_pullback", window, -1
        prior.append((o, h, low, close))


def simulate(minutes, begin, direction, distance, target_r):
    opening = minutes[begin][0]
    level = opening * (1 + direction * .001)
    stop = level - direction * distance
    target = level + direction * distance * target_r
    if min(stop, target) <= 0:
        return None
    size = min(10 / distance, 1000 / level)
    for index in range(begin, begin + 90):
        o, h, low, close = minutes[index]
        if (low <= stop if direction == 1 else h >= stop):
            price = min(stop, o) if direction == 1 else max(stop, o)
            break
        if (h >= target if direction == 1 else low <= target):
            price = target
            break
    else:
        price = close
    return index, tuple(size * (direction * (price - opening) - cost * (opening + price))
                        for cost in PAYOUTS)


def test_symbol(symbol):
    start = PERIODS[0] - 300 * 60_000
    candles = list(archive_minutes(symbol, start, PERIODS[-1]))
    bars = [tuple(float(x) for x in (b.open, b.high, b.low, b.close))
            for b in five_minute_bars(candles)]
    minutes = [tuple(float(x) for x in (b.open, b.high, b.low, b.close)) for b in candles]
    results = {}
    busy = {}
    for index, family, window, direction in market_signals(bars):
        begin = (index + 1) * 5
        timestamp = candles[begin].open_ms if begin < len(candles) else PERIODS[-1]
        period = next((k for k in range(3) if PERIODS[k] <= timestamp < PERIODS[k + 1]), None)
        if period is None or timestamp + 90 * 60_000 > PERIODS[period + 1]:
            continue
        ranges = [max(bars[j][1] - bars[j][2], abs(bars[j][1] - bars[j-1][3]),
                      abs(bars[j][2] - bars[j-1][3])) for j in range(index-13, index+1)]
        distance = mean(ranges) * 1.8
        if distance < minutes[begin][0] * .003:
            continue
        for target_r in MULTIPLES:
            key = (family, window, target_r, period)
            if begin <= busy.get(key, -1):
                continue
            trade = simulate(minutes, begin, direction, distance, target_r)
            if trade:
                exit_index, pnl = trade
                busy[key] = exit_index
                results.setdefault(key, []).append(
                    (timestamp, candles[exit_index].close_ms, direction, *pnl))
    print(symbol, len(candles), flush=True)
    return results


def stats(rows):
    n = len(rows)
    if not n:
        return {"n": 0}
    values = [r[3] for r in rows]
    running = peak = drawdown = 0.
    for r in sorted(rows, key=lambda x: x[1]):
        running += r[3]
        peak = max(peak, running)
        drawdown = max(drawdown, peak-running)
    return {"n": n, "wins": sum(x > 0 for x in values),
            "win_pct": round(100 * sum(x > 0 for x in values) / n, 2),
            "net": round(sum(values), 2), "stress_net": round(sum(r[4] for r in rows), 2),
            "average": round(mean(values), 4), "drawdown_realized": round(drawdown, 2),
            "long_net": round(sum(r[3] for r in rows if r[2] == 1), 2),
            "short_net": round(sum(r[3] for r in rows if r[2] == -1), 2)}


def eligible(s):
    return s["n"] >= 100 and s["net"] > 0 and s["stress_net"] > 0


def main():
    symbols = json.loads(Path("data/short-entry-65-trades.json").read_text())["symbols"][:24]
    merged = {}
    skipped = {}
    with ThreadPoolExecutor(max_workers=8) as executor:
        jobs = {symbol: executor.submit(test_symbol, symbol) for symbol in symbols}
        for symbol, job in jobs.items():
            try:
                results = job.result()
            except (OSError, ValueError) as exc:
                skipped[symbol] = str(exc)
                print("Skipped", symbol, type(exc).__name__, flush=True)
                continue
            for key, rows in results.items():
                merged.setdefault(key, []).extend(rows)
    configs = []
    for family in FAMILIES:
        for window in WINDOWS:
            for target in MULTIPLES:
                rows = [merged.get((family, window, target, p), []) for p in range(3)]
                configs.append({"family": family, "window": window, "target_r": target,
                                "training": stats(rows[0]), "validation": stats(rows[1]),
                                "test": stats(rows[2])})
    shortlist = [c for c in configs if eligible(c["training"]) and eligible(c["validation"])]
    shortlist.sort(key=lambda c: (c["validation"]["win_pct"], c["validation"]["average"]), reverse=True)
    selected = shortlist[0] if shortlist else None
    report = {"symbols": [s for s in symbols if s not in skipped], "skipped": skipped,
              "periods_utc": [datetime.fromtimestamp(t/1000, timezone.utc).isoformat() for t in PERIODS],
              "cost_per_side": COST, "stress_cost_per_side": STRESS,
              "selected_before_test": selected, "passed": bool(selected and eligible(selected["test"])),
              "all": configs}
    Path("data/long-short-research.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({"selected": selected, "passed": report["passed"],
                      "shortlist_count": len(shortlist), "max_test": max(configs, key=lambda c:c["test"].get("net",0))}, indent=2))


if __name__ == "__main__":
    main()
