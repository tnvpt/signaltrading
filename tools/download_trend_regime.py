"""Download hourly USDⓈ-M futures candles and funding for trend-regime research.

The script is explicit and repeatable: it writes one JSON cache per symbol and
never overwrites an existing file unless ``--force`` is supplied. It performs no
trading and no backtest; see ``tools/walk_forward_trend_regime.py`` for that.
"""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import urllib.parse
import urllib.request

HOUR = 3_600_000
BASE_URL = "https://fapi.binance.com"
PROFILE = "trend-regime-1h-v1"


def request_json(path, params, timeout=30):
    url = BASE_URL + path + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": "signaltrading-research/1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def parse_utc(text):
    try:
        value = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc
    return int(value.timestamp() * 1000)


def fetch_klines(symbol, start, end):
    bars, cursor = [], start
    while cursor < end:
        rows = request_json("/fapi/v1/klines", {
            "symbol": symbol, "interval": "1h", "startTime": cursor,
            "endTime": end - 1, "limit": 1500,
        })
        if not rows:
            break
        for row in rows:
            bars.append([int(row[0]), float(row[1]), float(row[2]),
                         float(row[3]), float(row[4]), float(row[5])])
        next_cursor = int(rows[-1][0]) + HOUR
        if next_cursor <= cursor:
            raise ValueError(f"{symbol}: kline pagination did not advance")
        cursor = next_cursor
    if not bars:
        raise ValueError(f"{symbol}: no candles returned")
    return bars


def fetch_funding(symbol, start, end):
    funding, cursor = [], start
    while cursor < end:
        rows = request_json("/fapi/v1/fundingRate", {
            "symbol": symbol, "startTime": cursor, "endTime": end - 1, "limit": 1000,
        })
        if not rows:
            break
        for row in rows:
            funding.append([int(row["fundingTime"]), float(row["fundingRate"])])
        next_cursor = int(rows[-1]["fundingTime"]) + 1
        if next_cursor <= cursor:
            raise ValueError(f"{symbol}: funding pagination did not advance")
        cursor = next_cursor
    return funding


def validate(bars, funding):
    if len(bars) < 2:
        raise ValueError("at least two bars are required")
    gaps = 0
    for previous, current in zip(bars, bars[1:]):
        step = current[0] - previous[0]
        if step <= 0:
            raise ValueError("bars are not strictly increasing")
        if step != HOUR:
            gaps += 1
    for row in bars:
        if min(row[1:5]) <= 0:
            raise ValueError("non-positive price")
        if row[2] < max(row[1], row[4]) or row[3] > min(row[1], row[4]):
            raise ValueError("inconsistent OHLC")
    if any(a[0] >= b[0] for a, b in zip(funding, funding[1:])):
        raise ValueError("funding is not strictly increasing")
    return gaps


def main():
    global BASE_URL
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--symbols", nargs="+", default=["BTCUSDT", "ETHUSDT", "SOLUSDT"])
    parser.add_argument("--start", type=parse_utc, default=parse_utc("2023-12-01"))
    parser.add_argument("--end", type=parse_utc, default=parse_utc("2026-12-12"))
    parser.add_argument("--output", type=Path, default=Path("data/trend-regime-1h"))
    parser.add_argument("--force", action="store_true",
                        help="overwrite an existing cache file")
    parser.add_argument("--base-url", default=BASE_URL,
                        help="API base URL (default Binance USDⓈ-M futures)")
    args = parser.parse_args()
    BASE_URL = args.base_url

    if args.start >= args.end:
        parser.error("--start must be before --end")
    args.output.mkdir(parents=True, exist_ok=True)
    for symbol in args.symbols:
        target = args.output / f"{symbol}.json"
        if target.exists() and not args.force:
            parser.error(f"{target} exists; pass --force to replace it")
        print(f"downloading {symbol} {args.start}..{args.end}", flush=True)
        bars = fetch_klines(symbol, args.start, args.end)
        funding = fetch_funding(symbol, args.start, args.end)
        gaps = validate(bars, funding)
        payload = {
            "profile": PROFILE,
            "symbol": symbol,
            "interval": "1h",
            "source": "binance-usdm-futures",
            "fetched_utc": datetime.now(timezone.utc).isoformat(),
            "requested_start": args.start,
            "requested_end": args.end,
            "first_bar": bars[0][0],
            "last_bar": bars[-1][0],
            "hourly_gaps": gaps,
            "bars": bars,
            "funding": funding,
        }
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, separators=(",", ":")))
        os.replace(temporary, target)
        print(f"  wrote {target} bars={len(bars)} funding={len(funding)} gaps={gaps}",
              flush=True)


if __name__ == "__main__":
    main()
