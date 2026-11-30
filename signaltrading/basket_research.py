"""Research dollar-neutral momentum and reversal baskets on USDT perpetuals."""

import argparse
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
from itertools import product
import json
from pathlib import Path

from .long_short_research import COST, STRESS, eligible, stats
from .regime_research import DATES, HOUR, funding, load_bars
from .watch import active_perpetuals, request_json


SPLITS = (DATES[0], DATES[1], int(datetime(2026, 10, 1, tzinfo=timezone.utc).timestamp()*1000), DATES[-1])


def load(symbol):
    candles = load_bars(symbol)
    prices = {b.open_ms: float(b.open) for b in candles}
    closes = {b.close_ms: float(b.close) for b in candles}
    return prices, closes, *funding(symbol)


def run(data, lookback, hold, count, momentum, *, funding_rank=False, splits=SPLITS):
    if funding_rank:
        splits = (DATES[0],DATES[1],DATES[2],DATES[-1])
    results = []
    for start, end in zip(splits, splits[1:]):
        rows = []
        for ts in range(start, end - hold*HOUR, hold*HOUR):
            past = ts - lookback*HOUR
            if funding_rank:
                scores = {}
                for symbol, (opens, _, times, sums) in data.items():
                    right = bisect_left(times, ts)
                    left = bisect_left(times, past)
                    scores[symbol] = (sums[right] - sums[left]) / opens[ts - HOUR]
                ranking = sorted(data, key=scores.__getitem__)
            else:
                ranking = sorted(data, key=lambda s: data[s][1][ts]/data[s][1][past] - 1)
            longs, shorts = ranking[-count:], ranking[:count]
            if not momentum:
                longs, shorts = shorts, longs
            exit_time = ts + hold*HOUR
            gross = costs = 0.
            for direction, symbols in ((1,longs),(-1,shorts)):
                for symbol in symbols:
                    prices, _, times, sums = data[symbol]
                    entry, close = prices[ts], prices[exit_time]
                    size = 1000/(2*count*entry)
                    paid = sums[bisect_left(times,exit_time)]-sums[bisect_right(times,ts)]
                    gross += size*direction*(close-entry-paid)
                    costs += size*(entry+close)
            rows.append((ts,exit_time,0,gross-COST*costs,gross-STRESS*costs))
        detail = stats(rows)
        detail.pop("long_net",None)
        detail.pop("short_net",None)
        detail["legs"] = len(rows)*2*count
        results.append(detail)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--funding-rank", action="store_true")
    args = parser.parse_args()
    contracts = active_perpetuals(request_json("/fapi/v1/exchangeInfo"))
    earlier = json.loads(Path("data/long-short-regime-research.json").read_text())
    exclude = set(earlier["symbols"])
    pool = [s for s,c in contracts.items() if c.get("underlyingType") == "COIN" and s not in exclude
            and s.isascii() and s.isalnum() and 0<c.get("onboardDate",0)<DATES[0]-216*HOUR]
    seed = "funding-v1:" if args.funding_rank else "basket-v1:"
    if args.funding_rank:
        used = json.loads(Path("data/long-short-basket-research.json").read_text())["symbols"]
        pool = [s for s in pool if s not in used]
    symbols = sorted(pool,key=lambda s:hashlib.sha256((seed+s).encode()).digest())[:52]
    data,skipped = {},{}
    with ThreadPoolExecutor(max_workers=8) as executor:
        jobs = {s:executor.submit(load,s) for s in symbols}
        for s,job in jobs.items():
            try:
                data[s]=job.result()
            except (ValueError,OSError) as exc:
                skipped[s]=str(exc)
    if len(data)<16:
        raise ValueError("Insufficient complete symbols")
    configs=[]
    for lookback,hold,count,momentum in product((6,24,72,168),(3,6) if args.funding_rank else (6,12),(3,5,8),
                                                (False,) if args.funding_rank else (True,False)):
        train,validation,test=run(data,lookback,hold,count,momentum,funding_rank=args.funding_rank)
        configs.append({"rule":{"lookback_h":lookback,"hold_h":hold,"legs_per_side":count,
                                "kind":"funding" if args.funding_rank else "momentum" if momentum else "reversal"},
                        "train":train,"validation":validation,"test":test})
    shortlist=[c for c in configs if eligible(c["train"]) and eligible(c["validation"])]
    shortlist.sort(key=lambda c:(c["validation"]["win_pct"],c["validation"]["average"]),reverse=True)
    selected=shortlist[0] if shortlist else None
    report={"symbols":list(data),"skipped":skipped,"cost_per_side":COST,"stress_cost_per_side":STRESS,
            "dates_utc":[datetime.fromtimestamp(t/1000,timezone.utc).isoformat() for t in ((DATES[0],DATES[1],DATES[2],DATES[-1]) if args.funding_rank else SPLITS)],
            "selected":selected,"passed":bool(selected and eligible(selected["test"])),"all":configs}
    name = "funding" if args.funding_rank else "basket"
    Path(f"data/long-short-{name}-research.json").write_text(json.dumps(report,indent=2))
    print(json.dumps({"symbols":len(data),"shortlist":len(shortlist),"selected":selected,
                      "passed":report["passed"]},indent=2))


if __name__ == "__main__":
    main()
