"""Evaluate a spot-long/perpetual-short funding carry from public data."""

from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
from io import BytesIO, TextIOWrapper
from itertools import product
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from zipfile import ZipFile, BadZipFile

from .long_short_research import eligible, stats
from .regime_research import DATES, HOUR, NOV, funding, load_bars


SPOT = "https://api.binance.com"
MONTHS = ("06","07","08","09","10")


def get_spot(symbol):
    prices = {}
    for month in MONTHS:
        name = f"{symbol}-1h-2026-{month}"
        url = f"https://data.binance.vision/data/spot/monthly/klines/{symbol}/1h/{name}.zip"
        with urlopen(url,timeout=20) as response:
            content = response.read()
        with ZipFile(BytesIO(content)) as archive:
            with archive.open(f"{name}.csv") as raw:
                for row in csv.reader(TextIOWrapper(raw,encoding="utf-8")):
                    ts = int(row[0])
                    if ts >= 10**15:
                        ts //= 1000
                    prices[ts] = float(row[1])
    params = {"symbol":symbol,"interval":"1h","startTime":NOV,"endTime":DATES[-1]-1,"limit":1000}
    with urlopen(SPOT+"/api/v3/klines?"+urlencode(params),timeout=15) as response:
        prices.update({int(row[0]):float(row[1]) for row in json.load(response)})
    if any(t not in prices for t in range(DATES[0], DATES[-1], HOUR)):
        raise ValueError("Incomplete spot data")
    return prices


def load(symbol):
    spot = get_spot(symbol)
    perp = {b.open_ms:float(b.open) for b in load_bars(symbol)}
    return spot, perp, *funding(symbol)


def replay(data, lookback, hold, threshold):
    results = [[],[],[]]
    for symbol,(spot,perp,times,sums) in data.items():
        for period,(start,end) in enumerate(zip(DATES,DATES[1:])):
            busy = 0
            for hour in range(start,end-hold*HOUR,4*HOUR):
                if hour < busy:
                    continue
                history = sums[bisect_left(times,hour)] - sums[bisect_left(times,hour-lookback*HOUR)]
                if history < threshold*perp[hour-HOUR]:
                    continue
                exit_time = hour+hold*HOUR
                s0,s1,p0,p1 = spot[hour],spot[exit_time],perp[hour],perp[exit_time]
                settled = sums[bisect_left(times,exit_time)]-sums[bisect_right(times,hour)]
                units = 500 / max(s0,p0)
                gross = units*(s1-s0+p0-p1+settled)
                legs = units*(s0+s1+p0+p1)
                pnl = gross-.00175*legs
                stress = gross-.00275*legs
                results[period].append((hour,exit_time,0,pnl,stress))
                busy = exit_time
    return [stats(rows) for rows in results]


def main():
    symbols = []
    for name in ("regime","basket","funding"):
        r=json.loads(Path(f"data/long-short-{name}-research.json").read_text())
        symbols.extend(r["symbols"])
    with urlopen(SPOT+"/api/v3/exchangeInfo",timeout=15) as response:
        listed={x["symbol"] for x in json.load(response)["symbols"] if x["status"] == "TRADING"}
    symbols=[s for s in dict.fromkeys(symbols) if s in listed]
    data,skipped={},{}
    with ThreadPoolExecutor(max_workers=10) as executor:
        pending={s:executor.submit(load,s) for s in symbols}
        for s,job in pending.items():
            try:
                data[s]=job.result()
            except (OSError,ValueError,BadZipFile) as exc:
                skipped[s]=str(exc)
    configs=[]
    for lookback,hold,threshold in product((12,24,48),(12,24,48),(.0015,.003,.006)):
        train,validation,test=replay(data,lookback,hold,threshold)
        configs.append({"rule":{"lookback":lookback,"hold":hold,"threshold":threshold},
                        "train":train,"validation":validation,"test":test})
    shortlist=[c for c in configs if eligible(c["train"]) and eligible(c["validation"])]
    shortlist.sort(key=lambda c:(c["validation"]["win_pct"],c["validation"]["average"]),reverse=True)
    selected=shortlist[0] if shortlist else None
    report={"symbols":list(data),"skipped":skipped,"all":configs,"selected":selected,
            "dates_utc":[datetime.fromtimestamp(t/1000,timezone.utc).isoformat() for t in DATES],
            "passed":bool(selected and eligible(selected["test"]))}
    Path("data/long-short-carry-research.json").write_text(json.dumps(report,indent=2))
    print(json.dumps({"symbols":len(data),"skipped":len(skipped),"qualified":len(shortlist),
                      "selected":selected,"passed":report["passed"]},indent=2))


if __name__ == "__main__":
    main()
