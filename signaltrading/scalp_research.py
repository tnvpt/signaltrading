"""Five-minute maximum hold, 1m entry, closed 1D/15m/5m context."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from itertools import product
import json
from pathlib import Path

from .backtest_short import archive_minutes
from .long_short_research import COST, STRESS, eligible, stats


M = 60_000
DAY = 1440*M
DATES = tuple(int(datetime(2026,m,d,tzinfo=timezone.utc).timestamp()*1000)
              for m,d in ((9,5),(10,1),(10,16),(11,1)))
KINDS = ("breakout_retest", "parabolic_reversal")
MODES = ("any", "daily_aligned")
TARGETS = (.75,1.25)


def aggregate(bars, size):
    return {bars[i][0]+M:(bars[i-size+1][1],max(b[2] for b in bars[i-size+1:i+1]),
                             min(b[3] for b in bars[i-size+1:i+1]),bars[i][4])
            for i in range(size-1,len(bars)) if (bars[i][0]+M)%(size*M)==0}


def calls(bars):
    day, fifteen, five = [aggregate(bars,n) for n in (1440,15,5)]
    recent = deque(maxlen=13)
    setup = None
    for i,(ts,o,h,low,c,volume) in enumerate(bars):
        close = ts+M
        if close in five:
            setup = None
            last = five[close]
            if len(recent) >= 4:
                prior = list(recent)[-4:]
                top,floor=max(b[1] for b in prior),min(b[2] for b in prior)
                context=fifteen.get((close//(15*M))*15*M)
                pump=fifteen.get((close//(15*M)-1)*15*M)
                prev=list(recent)[-3:]
                up=last[3]>top and context and context[3]>context[0]
                down=last[3]<floor and context and context[3]<context[0]
                if up or down:
                    setup=("breakout_retest",1 if up else -1,top if up else floor,close,0.)
                if context and pump:
                    rise=prev[-1][3]/prev[0][0]-1
                    if rise>=.03 and all(b[3]>b[0] for b in prev) and last[3]<prev[-1][2]:
                        setup=("parabolic_reversal",-1,prev[-1][2],close,max(b[1] for b in prev))
                    elif rise<=-.03 and all(b[3]<b[0] for b in prev) and last[3]>prev[-1][1]:
                        setup=("parabolic_reversal",1,prev[-1][1],close,min(b[2] for b in prev))
            recent.append(last)
        if not setup:
            continue
        kind,direction,level,known,extreme=setup
        if ts<known:
            continue
        if kind=="parabolic_reversal" and (h>extreme if direction==-1 else low<extreme):
            setup=None
            continue
        touched=low<=level if direction==1 else h>=level
        if not touched or (c-level)*direction<=0 or (c-o)*direction < .55*(h-low):
            continue
        yesterday=day.get((ts//DAY)*DAY)
        earlier=day.get((ts//DAY-2)*DAY)
        aligned=bool(yesterday and earlier and (yesterday[3]-earlier[3])*direction>0)
        yield i,kind,direction,aligned,low if direction==1 else h
        setup=None


def replay(symbol):
    bars=[(b.open_ms,*map(float,(b.open,b.high,b.low,b.close,b.volume)))
          for b in archive_minutes(symbol,DATES[0]-3*DAY,DATES[-1])]
    rows,busy={},{}
    for i,kind,direction,aligned,stop in calls(bars):
        entry_index=i+1
        if entry_index+4>=len(bars):
            continue
        ts,entry,*_=bars[entry_index]
        if ts<DATES[0]:
            continue
        period=0 if ts<DATES[1] else 1 if ts<DATES[2] else 2
        if ts+5*M>DATES[period+1]:
            continue
        distance=(entry-stop)*direction
        if not .0025*entry<=distance<=.015*entry:
            continue
        qty=min(10/distance,1000/entry)
        side="long" if direction==1 else "short"
        for target_r in TARGETS:
            target=entry+direction*distance*target_r
            hit="timeout"
            for j in range(entry_index,entry_index+5):
                _,o,h,low,c,_=bars[j]
                if (low<=stop if direction==1 else h>=stop):
                    price=min(o,stop) if direction==1 else max(o,stop)
                    hit="stop"
                    break
                if (h>=target if direction==1 else low<=target):
                    price=target
                    hit="target"
                    break
            else:
                price=c
            row=(ts,bars[j][0]+M,direction,*(qty*(direction*(price-entry)-fee*(price+entry))
                                             for fee in (COST,STRESS)),symbol,hit)
            for mode in MODES if aligned else ("any",):
                key=(kind,mode,target_r,side,period)
                if entry_index>busy.get(key,-1):
                    busy[key]=j
                    rows.setdefault(key,[]).append(row)
    print(symbol,len(bars),flush=True)
    return rows


def main():
    universe=json.loads(Path("data/short-entry-65-trades.json").read_text())["symbols"][:48]
    records,skipped={},{}
    with ThreadPoolExecutor(max_workers=8) as executor:
        jobs={symbol:executor.submit(replay,symbol) for symbol in universe}
        for symbol,job in jobs.items():
            try:
                result=job.result()
            except (OSError,ValueError) as exc:
                skipped[symbol]=str(exc)
                continue
            for key,rows in result.items():
                records.setdefault(key,[]).extend(rows)
    report={}
    for side in ("long","short"):
        rules=[]
        for rule in product(KINDS,MODES,TARGETS):
            rows=[records.get((*rule,side,p),[]) for p in range(3)]
            item={"rule":rule,**dict(zip(("train","validation","test"),map(stats,rows)))}
            item["test"]["exits"]={k:sum(r[-1]==k for r in rows[2]) for k in ("target","stop","timeout")}
            rules.append(item)
        viable=[r for r in rules if eligible(r["train"]) and eligible(r["validation"])]
        viable.sort(key=lambda r:(r["validation"]["win_pct"],r["validation"]["average"]),reverse=True)
        report[side]={"selected":viable[0] if viable else None,"rules":rules}
    output={"symbols":[s for s in universe if s not in skipped],"skipped":skipped,
            "dates_utc":[datetime.fromtimestamp(ts/1000,timezone.utc).isoformat() for ts in DATES],
            "cost_per_side":COST,"stress_cost_per_side":STRESS,"max_hold_minutes":5,"results":report}
    Path("data/scalp-five-minute-research.json").write_text(json.dumps(output,indent=2))
    for side,result in report.items():
        print(side,result["selected"])
        for kind in KINDS:
            sample=[r for r in result["rules"] if r["rule"][0]==kind]
            best=max(sample,key=lambda r:r["test"].get("stress_net",-1e10) if r["test"]["n"]>=100 else -1e10+r["test"]["n"])
            print(kind,best)


if __name__=="__main__":
    main()
