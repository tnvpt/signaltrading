"""Expand the frozen 0.75R parabolic short scalp over unused calendar months."""

import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import BytesIO, TextIOWrapper
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from .long_short_research import COST, STRESS, stats
from .scalp_research import M
from .watch import active_perpetuals, request_json


def archive(symbol, interval, month, wanted=None):
    name = f"{symbol}-{interval}-{month}"
    url = f"https://data.binance.vision/data/futures/um/monthly/klines/{symbol}/{interval}/{name}.zip"
    with urlopen(url, timeout=18) as response:
        body = response.read()
    with ZipFile(BytesIO(body)) as bundle, bundle.open(name + ".csv") as entry:
        for row in csv.reader(TextIOWrapper(entry, encoding="utf-8")):
            if row[0] != "open_time":
                timestamp = int(row[0])
                if wanted is None or timestamp in wanted:
                    yield timestamp, *map(float, row[1:5])


def pump_windows(bars):
    for i in range(4, len(bars)):
        old, last = bars[i-3:i], bars[i]
        if last[0] - old[0][0] != 15*M or any(b[4] <= b[1] for b in old):
            continue
        if old[-1][4]/old[0][1]-1 >= .03 and last[4] < old[-1][3]:
            yield last[0]+5*M, old[-1][3], max(b[2] for b in old)


def replay_window(bars, start, level, peak):
    # As in the original replay: process up to four 1m confirmations per 5m setup.
    for i in range(4):
        confirm = bars.get(start+i*M)
        if confirm is None:
            return None
        ts, o, h, low, c = confirm
        if h > peak:
            return None
        if h < level or c >= level or o-c < .55*(h-low):
            continue
        entry_time = ts+M
        future = [bars.get(entry_time+j*M) for j in range(5)]
        if any(b is None for b in future):
            return None
        entry = future[0][1]
        distance = h-entry
        if not .0025*entry <= distance <= .015*entry:
            return None
        target, size = entry-.75*distance, min(10/distance,1000/entry)
        reason = "timeout"
        for bar in future:
            at, opening, high, bottom, last = bar
            if high >= h:
                price, reason = max(h,opening), "stop"
                break
            if bottom <= target:
                price, reason = target, "target"
                break
        else:
            price = last
        return (entry_time,at+M,-1,*(size*(entry-price-fee*(entry+price))
                                    for fee in (COST,STRESS)),reason)


def scan_month(symbol, month):
    bars5 = list(archive(symbol,"5m",month))
    if not bars5:
        raise ValueError("Empty archive")
    windows = list(pump_windows(bars5))
    if not windows:
        return []
    before = bars5[0][0] + 30*M
    after = bars5[-1][0] + 5*M
    windows = [(ts,p,q) for ts,p,q in windows if before <= ts and ts+9*M <= after]
    if not windows:
        return []
    needed = {ts+i*M for ts,_,_ in windows for i in range(9)}
    bars = {b[0]:b for b in archive(symbol,"1m",month) if b[0] in needed}
    result = []
    busy = 0
    for ts, level, peak in windows:
        trade = replay_window(bars,ts,level,peak)
        if trade and trade[0] >= busy:
            result.append(trade)
            busy = trade[1]
    return result


def scan_symbol(symbol, months):
    records, errors = {}, {}
    for month in months:
        try:
            records[month] = scan_month(symbol,month)
        except (ValueError,OSError) as exc:
            errors[month] = str(exc)
    return symbol,records,errors


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--months",nargs="+",default=("2026-06","2026-07","2026-08"))
    parser.add_argument("--output",type=Path,default=Path("data/scalp-short-expanded.json"))
    args=parser.parse_args()
    months=args.months
    start = int(datetime.strptime(min(months),"%Y-%m").replace(tzinfo=timezone.utc).timestamp()*1000)
    original=set(json.loads(Path("data/scalp-five-minute-research.json").read_text())["symbols"])
    contracts=active_perpetuals(request_json("/fapi/v1/exchangeInfo"))
    symbols=sorted(s for s,c in contracts.items() if s not in original and s.isascii() and s.isalnum()
                   and c.get("underlyingType")=="COIN" and 0 < c.get("onboardDate",0) < start)
    rows,errors,covered=[],{},0
    with ThreadPoolExecutor(max_workers=18) as executor:
        for i,(symbol, records, failures) in enumerate(executor.map(
                lambda s:scan_symbol(s,months),symbols),1):
            covered+=len(records)
            rows.extend((*row,symbol,month) for month,trades in records.items() for row in trades)
            if failures:
                errors[symbol]=failures
            if i%25==0:
                print(i,len(symbols),"symbols;",len(rows),"trades",flush=True)
    report = {"months":months,"symbols":len(symbols),"complete_symbol_months":covered,
              "skipped":errors,"base":stats(rows),"stress":stats([(*r[:3],r[4],r[4],*r[5:]) for r in rows]),
              "exit_counts":{k:sum(r[5]==k for r in rows) for k in ("target","stop","timeout")},
              "by_month":{m:stats([r for r in rows if r[-1]==m]) for m in months},
              "trades":[dict(zip(("entry_ms","exit_ms","direction","pnl","stress_pnl",
                                 "exit_reason","symbol","month"),r)) for r in rows]}
    args.output.write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k not in ("trades","skipped")},indent=2))


if __name__=="__main__":
    main()
