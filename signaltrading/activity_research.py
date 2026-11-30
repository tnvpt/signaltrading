"""Test short-term reversal conditional on trailing trading activity."""

from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
import hashlib
import json

from .long_short_research import COST, STRESS, eligible, stats
from .regime_research import DATES,HOUR,funding,load_bars
from .watch import active_perpetuals,request_json


def load(symbol):
    candles=load_bars(symbol)
    opens,closes={},{ }
    cumulative=[0.]
    index={}
    for candle in candles:
        opens[candle.open_ms]=float(candle.open)
        closes[candle.close_ms]=float(candle.close)
        cumulative.append(cumulative[-1]+float(candle.volume)*float(candle.close))
        index[candle.close_ms]=len(cumulative)-1
    return opens,closes,cumulative,index,*funding(symbol)


def test(data):
    configs=list(product((6,24,48),(3,6),(12,24,36),(3,5)))
    records={config:[[],[],[]] for config in configs}
    for period,(start,end) in enumerate(zip(DATES,DATES[1:])):
        for ts in range(start,end-3*HOUR,3*HOUR):
            liquidity=sorted(data,key=lambda s: data[s][2][data[s][3][ts]]-
                             data[s][2][data[s][3][ts-72*HOUR]])
            for lookback,hold,size,count in configs:
                exit_time=ts+hold*HOUR
                if (ts-start)%(hold*HOUR) or exit_time>=end:
                    continue
                pool=sorted(liquidity[:size],
                            key=lambda s:data[s][1][ts]/data[s][1][ts-lookback*HOUR]-1)
                gross=traded=0.
                for side, symbols in ((1,pool[:count]),(-1,pool[-count:])):
                    for symbol in symbols:
                        prices,_,_,_,times,sums=data[symbol]
                        entry,exit=prices[ts],prices[exit_time]
                        quantity=1000/(2*count*entry)
                        payments=sums[bisect_left(times,exit_time)]-sums[bisect_right(times,ts)]
                        gross+=quantity*side*(exit-entry-payments)
                        traded+=quantity*(entry+exit)
                records[lookback,hold,size,count][period].append(
                    (ts,exit_time,0,gross-COST*traded,gross-STRESS*traded))
    return [{"rule":rule, **dict(zip(("train","validation","test"),map(stats,rows)))}
            for rule,rows in records.items()]


def main():
    contracts=active_perpetuals(request_json("/fapi/v1/exchangeInfo"))
    pool=[s for s,c in contracts.items() if s.isascii() and s.isalnum()
          and c.get("underlyingType")=="COIN" and 0<c.get("onboardDate",0)<DATES[0]-216*HOUR]
    symbols=sorted(pool,key=lambda s:hashlib.sha256(("activity-reversal:"+s).encode()).digest())[:72]
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures={s:executor.submit(load,s) for s in symbols}
        data,skipped={},{}
        for s,f in futures.items():
            try:
                data[s]=f.result()
            except (OSError,ValueError) as exc:
                skipped[s]=str(exc)
    if len(data)<36:
        raise ValueError("Insufficient complete symbols")
    configs=test(data)
    good=[r for r in configs if eligible(r["train"]) and eligible(r["validation"])]
    good.sort(key=lambda r:(r["validation"]["win_pct"],r["validation"]["average"]),reverse=True)
    chosen=good[0] if good else None
    report={"symbols":list(data),"skipped":skipped,"selected":chosen,
            "passed":bool(chosen and eligible(chosen["test"])),"all":configs}
    Path("data/long-short-activity-research.json").write_text(json.dumps(report,indent=2))
    print(json.dumps({"symbols":len(data),"qualified":len(good),"selected":chosen,
                      "passed":report["passed"]},indent=2))


if __name__=="__main__":
    main()
