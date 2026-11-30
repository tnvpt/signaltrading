"""Paper-only MEXC Futures scalp runner with persistent TP and SL."""

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import fcntl
import json
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import urlencode
from urllib.request import urlopen

from .notifications import telegram_config, telegram_send
from .scalp_research import aggregate, calls, DAY, M


TZ = timezone(timedelta(hours=7))


def market(path, params):
    url = f"https://api.mexc.com/api/v1/contract/{path}?{urlencode(params)}"
    with urlopen(url, timeout=6) as response:
        payload = json.load(response, parse_float=D)
    if not payload.get("success"):
        raise ValueError(f"MEXC market data error {payload.get('code')}")
    return payload["data"]


def candles(symbol, stamp):
    data = market(f"kline/{symbol}", {"interval":"Min1", "start":(stamp-100*M)//1000,
                                     "end":stamp//1000})
    rows = list(zip(*(data[k] for k in ("time","open","high","low","close","vol")),strict=True))
    bars = [(ts*1000,*map(float,values)) for ts,*values in rows if ts*1000+M <= stamp]
    if not bars or bars[-1][0]+M != stamp//M*M or any(
            b[0]-a[0]!=M for a,b in zip(bars,bars[1:])):
        raise ValueError("Missing or stale closed candle")
    return bars


def daily_context(symbol, stamp):
    data = market(f"kline/{symbol}", {"interval":"Day1","start":(stamp-4*DAY)//1000,
                                     "end":stamp//1000})
    closed = [(ts,o,c) for ts,o,c in zip(data["time"],data["open"],data["close"],strict=True)
              if ts*1000+DAY <= stamp]
    if len(closed)<2:
        raise ValueError("Insufficient closed daily context")
    _, opening, close = closed[-1]
    return (close>opening)-(close<opening)


def signal(bars, daily):
    latest = len(bars)-1
    closed = bars[-1][0]+M
    three = aggregate(bars[-9:],3).get(closed//(3*M)*(3*M))
    if not three or not daily:
        return None
    for index,kind,side,_,stop in calls(bars[-90:]):
        if index != min(latest,89):
            continue
        if side == daily and (three[3]-three[0])*side > 0:
            return kind,side,D(str(stop))
    return None


def position(stamp, kind, side, quote, stop, equity, target_r, fee, slip):
    raw = D(quote["ask1"] if side==1 else quote["bid1"])
    entry = raw*(1+side*slip)
    distance = (entry-stop)*side
    if not D(".0025")*entry <= distance <= D(".015")*entry or equity<=0:
        return None
    target = entry+side*target_r*distance
    target_fill = target*(1-side*slip)
    if target <= 0 or (target_fill-entry)*side <= fee*(entry+target_fill):
        return None
    stop_fill = stop*(1-side*slip)
    risk = (entry-stop_fill)*side+fee*(entry+stop_fill)
    size = min(equity*D(".01")/risk, equity/entry)
    return {"opened":stamp,"deadline":stamp+5*M,"setup":kind,"side":side,
            "entry":str(entry),"stop":str(stop),"target":str(target),"size":str(size),
            "margin":str(size*entry/10),"best":"0","worst":"0"}


def evaluate(pos, quote, stamp, fee, slip):
    side = pos["side"]
    raw = D(quote["bid1"] if side==1 else quote["ask1"])
    entry = D(pos["entry"])
    net_move = (raw-entry)*side
    pos["best"] = str(max(D(pos["best"]),net_move))
    pos["worst"] = str(min(D(pos["worst"]),net_move))
    if stamp>=pos["deadline"]:
        reason = "TIMEOUT"
    elif (raw-D(pos["stop"]))*side <= 0:
        reason = "SL"
    elif (raw-D(pos["target"]))*side >= 0:
        reason = "TP"
    else:
        return None
    fill = raw*(1-side*slip)
    pnl = D(pos["size"])*((fill-entry)*side-fee*(entry+fill))
    best,worst = D(pos["best"])*100/entry,D(pos["worst"])*100/entry
    if pnl>=0:
        lesson = "Lệnh có lời theo quy tắc đã cố định."
    elif reason=="TIMEOUT" and best>0:
        lesson = "Giá từng đi thuận hướng nhưng chưa tới TP trong cửa sổ 5 phút."
    elif best==0:
        lesson = "Giá chưa đi thuận hướng trên các báo giá đã quan sát."
    else:
        lesson = "Giá từng đi thuận hướng rồi đảo lại. Kiểm tra nhịp hồi và khoảng cách stop."
    return {**pos,"closed":stamp,"reason":reason,"exit":str(fill),"pnl":str(pnl),
            "best_pct":str(best),"worst_pct":str(worst),"lesson":lesson}


def store(connection,key,value):
    connection.execute("INSERT OR REPLACE INTO state VALUES (?,?)",(key,json.dumps(value)))


def read(connection,key,default=None):
    row=connection.execute("SELECT value FROM state WHERE key=?",(key,)).fetchone()
    return json.loads(row[0]) if row else default


def notify(route,message):
    print(message,flush=True)
    if route:
        token,chats=route
        for chat in chats:
            result=telegram_send(token,chat,message)
            print("Telegram:",result["status"],flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol",default="EUL_USDT")
    parser.add_argument("--state",type=Path,default=Path("data/mexc-paper.sqlite3"))
    parser.add_argument("--hours",type=float,default=4)
    parser.add_argument("--telegram",action="store_true")
    parser.add_argument("--target-r",type=D,default=D(".75"))
    parser.add_argument("--fee",type=D,default=D(".0008"))
    parser.add_argument("--slippage",type=D,default=D(".001"))
    args=parser.parse_args()
    symbol=args.symbol.upper()
    if (not re.fullmatch(r"[A-Z0-9]+_USDT",symbol) or not 0<args.hours<=24
            or not D(0)<args.target_r<=D(5) or not D(0)<=args.fee< D(".01")
            or not D(0)<=args.slippage<D(".01")):
        parser.error("Invalid symbol, duration, target or cost")
    route=telegram_config(env_file=Path(".env")) if args.telegram else None
    args.state.parent.mkdir(parents=True,exist_ok=True)
    with args.state.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with sqlite3.connect(args.state) as db:
            db.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY,value TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS trades (opened INTEGER PRIMARY KEY,details TEXT NOT NULL)")
            config=[symbol,str(args.fee),str(args.slippage),str(args.target_r)]
            if read(db,"config",config)!=config:
                parser.error("Use a new state file to change symbol or strategy assumptions")
            store(db,"config",config)
            db.commit()
            pos=read(db,"position")
            equity=D(read(db,"equity","1000"))
            last_minute=None
            day_bucket=None
            started=time.monotonic()
            print(f"{symbol} paper mode | {equity:.2f} USDT | x10 | {args.hours:g}h",flush=True)
            while pos or time.monotonic()-started<args.hours*3600:
                try:
                    quote=market("ticker",{"symbol":symbol})
                    stamp=int(quote["timestamp"])
                    if not -2_000<=int(time.time()*1000)-stamp<=15_000 or not (
                            D(0)<D(quote["bid1"])<=D(quote["ask1"])):
                        raise ValueError("Invalid or stale executable quote")
                    if pos:
                        result=evaluate(pos,quote,stamp,args.fee,args.slippage)
                        if result:
                            equity+=D(result["pnl"])
                            with db:
                                db.execute("INSERT INTO trades VALUES (?,?)",(pos["opened"],json.dumps(result)))
                                store(db,"position",None)
                                store(db,"equity",str(equity))
                            pos=None
                            notify(route,f"MEXC DEMO {symbol} · Đóng {result['reason']} ở {result['exit']}\n"
                                         f"PnL {D(result['pnl']):+.2f} USDT | Vốn {equity:.2f} USDT\n"
                                         f"{result['lesson']}")
                        else:
                            with db:
                                store(db,"position",pos)
                    elif last_minute!=stamp//M and time.monotonic()-started<args.hours*3600:
                        if stamp//DAY!=day_bucket:
                            daily=daily_context(symbol,stamp)
                            day_bucket=stamp//DAY
                        bars=candles(symbol,stamp)
                        last_minute=stamp//M
                        found=signal(bars,daily)
                        if found:
                            quote=market("ticker",{"symbol":symbol})
                            stamp=int(quote["timestamp"])
                            if 0 <= stamp-(bars[-1][0]+M) <= 15_000 and (
                                    D(0)<D(quote["bid1"])<=D(quote["ask1"])):
                                kind, side, stop = found
                                pos = position(stamp, kind, side, quote, stop, equity,
                                               args.target_r, args.fee, args.slippage)
                            if pos:
                                with db:
                                    store(db,"position",pos)
                                side="LONG" if pos["side"]==1 else "SHORT"
                                now=datetime.fromtimestamp(stamp/1000,TZ).strftime("%H:%M:%S UTC+7")
                                notify(route,f"MEXC DEMO {symbol} · {side} · {now}\n"
                                             f"Vào {pos['entry']} | TP {pos['target']} | SL {pos['stop']}\n"
                                             f"x10 | Tối đa 5 phút")
                except (OSError,ValueError,KeyError,IndexError) as exc:
                    print("Market data retry:",type(exc).__name__, str(exc) if isinstance(exc, ValueError) else "",flush=True)
                time.sleep(2)


if __name__=="__main__":
    main()
