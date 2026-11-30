"""Replay public Futures candles with virtual positions and closed-bar signals."""

import argparse
import csv
import io
import zipfile
from urllib.request import urlopen
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import json
from pathlib import Path

from .candles import CandleGap, rest_candle
from .short_watch import MIN_HISTORY, PUMP_THRESHOLD, ShortWatchEngine, five_minute_bars
from .watch import request_json


MINUTE = 60_000
TIMEZONE = timezone(timedelta(hours=7))
VARIANTS = ("baseline", "break_5m", "break_5m_retest_1m")


def fetch_minutes(symbol, start, end):
    cursor = start
    while cursor < end:
        rows = request_json("/fapi/v1/klines", {
            "symbol": symbol, "interval": "1m", "startTime": cursor,
            "endTime": end - 1, "limit": 1500,
        })
        if not rows:
            break
        for row in rows:
            candle = rest_candle(symbol, "1m", row)
            if candle.open_ms != cursor:
                raise CandleGap(f"{symbol}: missing candle at {stamp(cursor)}")
            cursor = candle.close_ms
            yield candle
    if cursor != end:
        raise CandleGap(f"{symbol}: missing candles from {stamp(cursor)}")


def archive_minutes(symbol, start, end, interval="1m"):
    cursor = start
    while cursor < end:
        month = datetime.fromtimestamp(cursor / 1000, timezone.utc).strftime("%Y-%m")
        name = f"{symbol}-{interval}-{month}"
        url = f"https://data.binance.vision/data/futures/um/monthly/klines/{symbol}/{interval}/{name}.zip"
        with urlopen(url, timeout=25) as response:
            content = response.read()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            with archive.open(f"{name}.csv") as raw:
                for row in csv.reader(io.TextIOWrapper(raw, encoding="utf-8")):
                    if row[0] == "open_time":
                        continue
                    opened = int(row[0])
                    if opened < cursor:
                        continue
                    if opened >= end:
                        return
                    if opened != cursor:
                        raise CandleGap(f"{symbol}: missing candle at {stamp(cursor)}")
                    row[0], row[6] = opened, int(row[6])
                    candle = rest_candle(symbol, interval, row)
                    cursor = candle.close_ms
                    yield candle
        if datetime.fromtimestamp(cursor / 1000, timezone.utc).strftime("%Y-%m") == month:
            raise CandleGap(f"{symbol}: incomplete month {month}")


def stamp(ms):
    return datetime.fromtimestamp(ms / 1000, TIMEZONE).isoformat(timespec="seconds")


def candidates(bars, start, end):
    engine = ShortWatchEngine()
    five_by_close = {bar.close_ms: bar for bar in five_minute_bars(bars)}
    for i, bar in enumerate(bars):
        if bar.close_ms >= end:
            break
        pump_end = bar.open_ms // (5 * MINUTE) * (5 * MINUTE)
        pump = [five_by_close.get(pump_end - offset * 5 * MINUTE) for offset in (2, 1, 0)]
        eligible = (bar.close_ms >= start and bar.open > bar.close and all(pump)
                    and all(item.close > item.open for item in pump)
                    and 100 * (pump[-1].close / pump[0].open - 1) >= PUMP_THRESHOLD)
        watch = engine.consume(bar, bar.close_ms, historical=not eligible)
        if not watch:
            continue
        five = five_minute_bars(list(engine.minutes[bar.symbol])[:-1])
        pump_last = five[-1]
        yield "baseline", i, D(watch["reference_high"]), watch["observation_id"]
        high = D(watch["reference_high"])
        broke = False
        for j in range(i + 1, min(i + 21, len(bars))):
            current = bars[j]
            if current.close_ms >= end or current.high > high:
                break
            if not broke and current.close_ms % (5 * MINUTE) == 0 and current.close < pump_last.low:
                broke = True
                yield "break_5m", j, high, watch["observation_id"]
                continue
            previous = bars[j - 1]
            if (broke and previous.close > previous.open and current.high < high
                    and current.close < previous.low and current.close < current.open):
                yield "break_5m_retest_1m", j, high, watch["observation_id"]
                break


def simulate(bars, index, stop, end, risk, fee, slip, delay_bars=0):
    first = index + 1 + delay_bars
    if first + 29 >= len(bars) or bars[first + 29].close_ms > end:
        return None
    if any(bar.high >= stop for bar in bars[index + 1:first]):
        return None
    entry = bars[first].open * (1 - slip)
    if entry >= stop:
        return None
    distance = stop - entry
    target = entry - distance
    if target <= 0:
        return None
    quantity = min(risk / distance, D("1000") / entry)
    adverse = D(0)
    for bar in bars[first:first + 30]:
        adverse = max(adverse, min(bar.high, max(stop, bar.open)) / entry - 1)
        if bar.high >= stop:
            exit_price, reason = max(stop, bar.open), "stop"
            break
        if bar.low <= target:
            exit_price, reason = target, "target"
            break
    else:
        exit_price, reason = bar.close, "timeout"
    exit_price *= 1 + slip
    pnl = quantity * (entry - exit_price - fee * (entry + exit_price))
    return {"symbol": bar.symbol, "entry": stamp(bars[first].open_ms),
            "alert": stamp(bars[index].close_ms), "alert_close_price": float(bars[index].close),
            "entry_price": float(entry), "stop_price": float(stop), "target_price": float(target),
            "exit": stamp(bar.close_ms), "reason": reason, "pnl": float(pnl),
            "adverse_pct": float(100 * adverse)}


def replay(bars, start, end, risk, fee, slip, delay_bars=0, *,
           variants=VARIANTS, signal_candidates=candidates):
    results = {variant: [] for variant in variants}
    occupied_until = {variant: "" for variant in variants}
    entries = sorted(signal_candidates(bars, start, end), key=lambda item: item[1])
    for variant, index, stop, signal_id in entries:
        if stamp(bars[index].close_ms) < occupied_until[variant]:
            continue
        trade = simulate(bars, index, stop, end, risk, fee, slip, delay_bars)
        if trade:
            trade["signal_id"] = signal_id
            results[variant].append(trade)
            occupied_until[variant] = trade["exit"]
    return results


def summarize(trades):
    pnl = sum(trade["pnl"] for trade in trades)
    wins = sum(trade["pnl"] > 0 for trade in trades)
    stops = sum(trade["reason"] == "stop" for trade in trades)
    return {"trades": len(trades), "wins": wins, "stops": stops,
            "win_rate_pct": round(100 * wins / len(trades), 2) if trades else None,
            "pnl_usdt": round(pnl, 2),
            "mean_usdt": round(pnl / len(trades), 3) if trades else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", required=True, nargs="+")
    parser.add_argument("--start", required=True, help="YYYY-MM-DD (UTC+7)")
    parser.add_argument("--split", required=True, help="Out-of-sample start date (UTC+7)")
    parser.add_argument("--end", required=True, help="Exclusive YYYY-MM-DD (UTC+7)")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--archive", action="store_true", help="Use completed public monthly archives")
    parser.add_argument("--delay-bars", type=int, choices=(0, 1), default=0,
                        help="Extra 1m wait after alert before simulated entry")
    parser.add_argument("--jdk", action="store_true", help="Test price-only SFP and failed auction")
    args = parser.parse_args()
    variants, signal_candidates = VARIANTS, candidates
    if args.jdk:
        from . import jdk_backtest
        variants, signal_candidates = jdk_backtest.VARIANTS, jdk_backtest.candidates
    start, split, end = [int(datetime.strptime(day, "%Y-%m-%d").replace(
        tzinfo=TIMEZONE).timestamp() * 1000) for day in (args.start, args.split, args.end)]
    if not start < split < end <= int(datetime.now().timestamp() * 1000):
        parser.error("Expected start < split < end, with completed data")
    risk, fee, slip = D("10"), D(".0005"), D(".001")
    report = {period: {variant: [] for variant in variants}
              for period in ("development", "holdout")}
    def run_symbol(symbol):
        load = archive_minutes if args.archive else fetch_minutes
        warmup = 1500 if args.jdk else MIN_HISTORY
        bars = list(load(symbol, start - warmup * MINUTE, end))
        results = {
            period: replay(bars, left, right, risk, fee, slip, args.delay_bars,
                           variants=variants, signal_candidates=signal_candidates)
            for period, left, right in (("development", start, split), ("holdout", split, end))
        }
        print(f"{symbol}: {len(bars)} candles", flush=True)
        return results

    symbols = tuple(dict.fromkeys(s.upper() for s in args.symbols))
    skipped = {}
    with ThreadPoolExecutor(max_workers=8 if args.archive else 4) as executor:
        pending = {symbol: executor.submit(run_symbol, symbol) for symbol in symbols}
        for symbol, job in pending.items():
            try:
                results = job.result()
            except (OSError, CandleGap, zipfile.BadZipFile) as exc:
                if not args.archive:
                    raise
                skipped[symbol] = str(exc)
                print(f"{symbol}: skipped ({exc})", flush=True)
                continue
            for period, variants in results.items():
                for variant, trades in variants.items():
                    report[period][variant].extend(trades)
    summary = {period: {variant: summarize(trades) for variant, trades in variants.items()}
               for period, variants in report.items()}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "model": "jdk_price_only" if args.jdk else "pump_short",
        "symbols": [symbol for symbol in symbols if symbol not in skipped], "skipped": skipped, "start": args.start, "split": args.split, "end": args.end,
        "assumptions": {"risk_usdt": str(risk), "notional_cap_usdt": "1000",
                        "fee_per_side": str(fee), "slippage_per_side": str(slip),
                        "extra_entry_delay_bars": args.delay_bars},
        "summary": summary, "trades": report,
    }, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
