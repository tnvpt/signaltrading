"""Test parabolic reversals and breakout retests with controlled entry timing."""

import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from itertools import product
import json
from pathlib import Path

from .backtest_short import archive_minutes
from .long_short_research import COST, STRESS, eligible, stats
from .watch import active_perpetuals, request_json


BAR = 300_000
DATES = tuple(int(datetime(2026,m,d,tzinfo=timezone.utc).timestamp()*1000)
              for m,d in ((8,2),(9,1),(10,1),(11,1)))
THRESHOLDS = (.04,.07)
TARGETS = (1.,2.)
HOLDS = (12,36)
KINDS = ("vwap_reversal","level_reversal","breakout_retest")
RULES = tuple(product(KINDS,THRESHOLDS,TARGETS,HOLDS,("both","long","short")))


def signals(bars, *, context_filter=False):
    # One active impulse per threshold. Structure and anchor are frozen at detection.
    active = {}
    for i in range(84 if context_filter else 24,len(bars)):
        _,o,h,low,c,_ = bars[i]
        old = bars[i-12:i]
        wider = bars[i-24:i]
        returns = c / old[0][1] - 1
        for threshold in THRESHOLDS:
            attempt = active.get(threshold)
            if attempt:
                origin, trend, peak, pivot, context_level, broke, rejected = attempt
                if i-origin > 24 or (h > peak if trend == 1 else low < peak):
                    active.pop(threshold)
                elif not broke:
                    if (c-pivot)*trend < 0 and (not context_filter or (c-context_level)*trend < 0):
                        active[threshold] = origin,trend,peak,pivot,context_level,i,frozenset()
                    continue
                else:
                    segment = bars[origin-11:i+1]
                    volume = sum(bar[5] for bar in segment)
                    vwap = (sum((bar[2]+bar[3]+bar[4])/3*bar[5] for bar in segment)/volume
                            if volume else pivot)
                    for kind,level in (("vwap_reversal",vwap),("level_reversal",pivot)):
                        touched = h >= level if trend == 1 else low <= level
                        strong = not context_filter or abs(c-o) >= .25*(h-low)
                        held_inside = not context_filter or (c-context_level)*trend < 0
                        if kind not in rejected and touched and (c-level)*trend < 0 and (c-o)*trend < 0 and strong and held_inside:
                            yield i,kind,threshold,-trend,peak
                            rejected = rejected | {kind}
                    active[threshold] = origin,trend,peak,pivot,context_level,broke,rejected
                    continue
            if abs(returns) >= threshold:
                trend = 1 if returns > 0 else -1
                trend_bars=sum((b[4]-b[1])*trend > 0 for b in bars[i-11:i+1])
                if trend_bars >= 8:
                    peak = max(b[2] for b in bars[i-11:i+1]) if trend == 1 else min(b[3] for b in bars[i-11:i+1])
                    pivots = [old[j][3 if trend == 1 else 2] for j in range(1,len(old)-1)
                              if (old[j][3] < min(old[j-1][3],old[j+1][3]) if trend == 1 else
                                  old[j][2] > max(old[j-1][2],old[j+1][2]))]
                    if pivots and (c-pivots[-1])*trend > 0:
                        context = bars[i-83:i-11] if context_filter else old
                        boundary = max(b[2] for b in context) if trend == 1 else min(b[3] for b in context)
                        if not context_filter or (peak-boundary)*trend > 0:
                            active[threshold] = i,trend,peak,pivots[-1],boundary,0,frozenset()
            prior, range_bars = wider[-1], wider[:-1]
            top, bottom = max(b[2] for b in range_bars),min(b[3] for b in range_bars)
            if prior[4]>=top*(1+threshold/10) and low<=top and c>top and c>o:
                yield i,"breakout_retest",threshold,1,min(low,top)
            if prior[4]<=bottom*(1-threshold/10) and h>=bottom and c<bottom and c<o:
                yield i,"breakout_retest",threshold,-1,max(h,bottom)


def replay(symbol, dates=DATES, holds=HOLDS, context_filter=False, local_stop=False):
    bars=[(b.open_ms,*map(float,(b.open,b.high,b.low,b.close,b.volume)))
          for b in archive_minutes(symbol,dates[0]-84*BAR,dates[-1],"5m")]
    results,busy={},{}
    for i,kind,threshold,direction,stop in signals(bars, context_filter=context_filter):
        if i+1>=len(bars):
            break
        timestamp,entry,*_ = bars[i+1]
        if timestamp<dates[0]:
            continue
        period=0 if timestamp<dates[1] else 1 if timestamp<dates[2] else 2
        if local_stop:
            mean_range=sum(b[2]-b[3] for b in bars[i-11:i+1])/12
            extreme=bars[i][3] if direction==1 else bars[i][2]
            stop=extreme-direction*.35*mean_range
        distance=(entry-stop)*direction
        if not .003*entry <= distance <= .08*entry:
            continue
        size=min(10/distance,1000/entry)
        side="long" if direction==1 else "short"
        for target_r,hold in product(TARGETS,holds):
            if timestamp+hold*BAR>dates[period+1]:
                continue
            keys=[(kind,threshold,target_r,hold,tag,period) for tag in ("both",side)]
            keys=[key for key in keys if i+1>busy.get(key,-1)]
            if not keys:
                continue
            target=entry+direction*target_r*distance
            for j in range(i+1,i+1+hold):
                _,opening,high,low,close,_=bars[j]
                if (low<=stop if direction==1 else high>=stop):
                    price=min(opening,stop) if direction==1 else max(opening,stop)
                    break
                if (high>=target if direction==1 else low<=target):
                    price=target
                    break
            else:
                price=close
            row=(timestamp,bars[j][0]+BAR,direction,*(size*(direction*(price-entry)-fee*(price+entry))
                                                    for fee in (COST,STRESS)))
            for key in keys:
                busy[key]=j
                results.setdefault(key,[]).append(row)
    print(symbol,len(bars),flush=True)
    return results


def main():
    symbols=json.loads(Path("data/short-entry-65-trades.json").read_text())["symbols"][:72]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context",action="store_true")
    parser.add_argument("--local-stop",action="store_true")
    args=parser.parse_args()
    context_filter=args.context
    dates,holds=DATES,HOLDS
    if context_filter:
        dates=tuple(int(datetime(2026,m,d,tzinfo=timezone.utc).timestamp()*1000)
                    for m,d in ((5,2),(6,1),(7,1),(8,1)))
        holds=(36,72)
        previous=set(symbols)
        metadata=active_perpetuals(request_json("/fapi/v1/exchangeInfo"))
        symbols=sorted((s for s,c in metadata.items() if s not in previous and s.isascii()
                        and s.isalnum() and c.get("underlyingType")=="COIN"
                        and 0<c.get("onboardDate",0)<dates[0]-84*BAR),
                       key=lambda s:hashlib.sha256(("parabolic-context:"+s).encode()).digest())[:96]
    if args.local_stop:
        previous=set(symbols)
        metadata=active_perpetuals(request_json("/fapi/v1/exchangeInfo"))
        symbols=sorted((s for s,c in metadata.items() if s not in previous and s.isascii()
                        and s.isalnum() and c.get("underlyingType")=="COIN"
                        and 0<c.get("onboardDate",0)<dates[0]-84*BAR),
                       key=lambda s:hashlib.sha256(("parabolic-local:"+s).encode()).digest())[:72]
        holds=(12,36)
    rows,skipped={},{}
    with ThreadPoolExecutor(max_workers=8) as pool:
        pending={s:pool.submit(replay,s,dates,holds,context_filter,args.local_stop) for s in symbols}
        for s,f in pending.items():
            try:
                result=f.result()
            except (ValueError,OSError) as exc:
                skipped[s]=str(exc)
                continue
            for key,trades in result.items():
                rows.setdefault(key,[]).extend(trades)
    configs=[]
    for rule in product(KINDS,THRESHOLDS,TARGETS,holds,("both","long","short")):
        configs.append({"rule":rule,**{name:stats(rows.get((*rule,p),[])) for p,name in
                                     enumerate(("train","validation","test"))}})
    shortlisted=[r for r in configs if eligible(r["train"]) and eligible(r["validation"])]
    shortlisted.sort(key=lambda x:(x["validation"]["win_pct"],x["validation"]["average"]),reverse=True)
    chosen=shortlisted[0] if shortlisted else None
    report={"symbols":[s for s in symbols if s not in skipped],"skipped":skipped,
            "dates":[datetime.fromtimestamp(t/1000,timezone.utc).isoformat() for t in dates],
            "selected":chosen,"pass":bool(chosen and eligible(chosen["test"])),"all":configs}
    name="local-stop" if args.local_stop else "context" if context_filter else "vwap"
    Path(f"data/parabolic-{name}-research.json").write_text(json.dumps(report,indent=2))
    tests=[r for r in configs if r["test"]["n"]>=100]
    print(json.dumps({"selected":chosen,"passed":report["pass"],"shortlist":len(shortlisted),
                      "best_test":max(tests,key=lambda r:r["test"]["stress_net"],default=None)},indent=2))


if __name__=="__main__":
    main()
