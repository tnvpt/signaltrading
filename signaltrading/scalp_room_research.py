"""Compare fixed scalp entry with ex-ante room and cost filters."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from urllib.error import HTTPError
from zipfile import BadZipFile

from .long_short_research import COST, STRESS, stats
from .scalp_short_expanded import M, archive
from .watch import active_perpetuals, request_json


MONTHS = ("2026-07", "2026-08", "2026-09", "2026-10")
HOLDOUT = MONTHS[2:]
RULES = ("baseline", "target_1.25r", "room_1.25r", "room_1.75r")
TARGETS = dict(zip(RULES, (.75, 1.25, 1.25, 1.75)))
MIN_NET_REWARD_RISK = .5


def windows(bars):
    for i in range(6, len(bars)):
        old, broken = bars[i-3:i], bars[i]
        if broken[0]-old[0][0] != 15*M:
            continue
        move = old[-1][4]/old[0][1]-1
        if move >= .03 and all(b[4]>b[1] for b in old) and broken[4]<old[-1][3]:
            side, level, peak = -1, old[-1][3], max(b[2] for b in old)
        elif move <= -.03 and all(b[4]<b[1] for b in old) and broken[4]>old[-1][2]:
            side, level, peak = 1, old[-1][2], min(b[3] for b in old)
        else:
            continue
        levels = []
        for j in range(max(1, i-72), i):
            b, prev, next_bar = bars[j], bars[j-1], bars[j+1]
            if side == -1 and b[3] < min(prev[3], next_bar[3]):
                levels.append(b[3])
            elif side == 1 and b[2] > max(prev[2], next_bar[2]):
                levels.append(b[2])
        yield broken[0]+5*M, side, level, peak, levels


def entry_for(minutes, start, side, level, peak):
    for index in range(4):
        bar = minutes.get(start+index*M)
        if bar is None:
            return
        ts, opening, high, low, close = bar
        if (high > peak if side == -1 else low < peak):
            return
        touch = high >= level if side == -1 else low <= level
        if not touch or (close-level)*side <= 0 or (close-opening)*side < .55*(high-low):
            continue
        future = [minutes.get(ts+index*M) for index in range(1,6)]
        if any(bar is None for bar in future):
            return
        entry = future[0][1]
        stop = high if side == -1 else low
        distance = (entry-stop)*side
        if .0025*entry <= distance <= .015*entry:
            return entry, stop, distance, future
        return


def simulate(entry, stop, distance, future, side, levels, rule):
    target = entry+side*TARGETS[rule]*distance
    if rule.startswith("room"):
        opposing = [(level-entry)*side for level in levels if (level-entry)*side > 0]
        if opposing and min(opposing) < (target-entry)*side:
            return
        reward = (target-entry)*side - COST*(entry+target)
        risk = distance + COST*(entry+stop)
        if reward < MIN_NET_REWARD_RISK*risk:
            return
    reason = "timeout"
    for ts, o, h, low, c in future:
        if (h>=stop if side == -1 else low<=stop):
            price = max(o,stop) if side == -1 else min(o,stop)
            reason = "stop"
            break
        if (low<=target if side == -1 else h>=target):
            price, reason = target, "target"
            break
    else:
        price = c
    size = min(10/distance,1000/entry)
    return (future[0][0],ts+M,side,
            *(size*((price-entry)*side-cost*(entry+price)) for cost in (COST,STRESS)),reason)


def scan(symbol):
    results, errors = {}, {}
    for month in MONTHS:
        try:
            five = list(archive(symbol, "5m", month))
            cutoff = five[-1][0]+5*M
            candidates = [row for row in windows(five) if row[0]+9*M <= cutoff]
            wanted = {ts+i*M for ts, *_ in candidates for i in range(9)}
            minutes = {b[0]:b for b in archive(symbol,"1m",month,wanted)} if wanted else {}
            busy = {}
            for ts,side,level,peak,levels in candidates:
                observed = entry_for(minutes,ts,side,level,peak)
                if not observed:
                    continue
                for rule in RULES:
                    trade = simulate(*observed,side,levels,rule)
                    if trade and trade[0] >= busy.get((rule,side),0):
                        busy[rule,side] = trade[1]
                        results.setdefault((month,side,rule),[]).append((*trade,symbol))
        except (OSError, ValueError, IndexError, BadZipFile) as exc:
            errors[month] = str(exc)
    return results,errors


def summary(rows):
    result = stats(rows)
    result["target"] = sum(row[5]=="target" for row in rows)
    result["stop"] = sum(row[5]=="stop" for row in rows)
    return result


def main():
    old=json.loads(Path("data/scalp-five-minute-research.json").read_text())
    excluded=set(old["symbols"])
    contracts=active_perpetuals(request_json("/fapi/v1/exchangeInfo"))
    pool=[s for s,c in contracts.items() if s not in excluded and s.isascii() and s.isalnum()
          and c.get("underlyingType")=="COIN" and 0<c.get("onboardDate",0)<1782864000000]
    symbols=sorted(pool,key=lambda s:hashlib.sha256(("scalp-room-v1:"+s).encode()).digest())[:360]
    records,skipped={},{}
    with ThreadPoolExecutor(max_workers=20) as executor:
        for i,(result,errors) in enumerate(executor.map(scan,symbols),1):
            for key, rows in result.items():
                records.setdefault(key,[]).extend(rows)
            if errors:
                skipped[symbols[i-1]]=errors
            if i%30==0:
                count=sum(len(v) for (month,side,rule),v in records.items()
                          if month in HOLDOUT and rule=="baseline")
                print(i,len(symbols),"symbols;",count,"baseline holdout trades",flush=True)
    report = {}
    all_trades = {}
    for side in (1,-1):
        label = "long" if side == 1 else "short"
        report[label] = {}
        all_trades[label] = {}
        for rule in RULES:
            development=[r for m in MONTHS[:2] for r in records.get((m,side,rule),[])]
            holdout=[r for m in HOLDOUT for r in records.get((m,side,rule),[])]
            report[label][rule]={"development":summary(development),"holdout":summary(holdout)}
            all_trades[label][rule]=[dict(zip(("entry","exit","side","pnl","stress_pnl","exit_reason","symbol"),r))
                                     for r in holdout]
    output={"symbols":symbols,"skipped":skipped,"development_months":MONTHS[:2],
            "holdout_months":HOLDOUT,"base_cost_per_side":COST,"stress_cost_per_side":STRESS,
            "summary":report,"holdout_trades":all_trades}
    Path("data/scalp-room-research.json").write_text(json.dumps(output,indent=2))
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
