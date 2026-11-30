"""Temporary, single-symbol Telegram watch for a failed rebound after a 5m break."""

import argparse
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path
import time

from .candles import rest_candle
from .notifications import telegram_config, telegram_send
from .short_watch import five_minute_bars
from .watch import request_json


MINUTE = 60_000
FIVE_MINUTES = 5 * MINUTE
VIETNAM = timezone(timedelta(hours=7))


def setup(minutes, anchor):
    five = five_minute_bars(minutes)
    if len(five) < 4:
        return "warming", None
    pivots = [bar for left, bar, right in zip(five, five[1:], five[2:])
              if bar.low < min(left.low, right.low)]
    for index in range(len(five)-1, 2, -1):
        broken = five[index]
        if minutes[-1].close_ms - broken.close_ms >= 3 * FIVE_MINUTES:
            break
        relevant = [bar for bar in pivots if anchor <= bar.open_ms <=
                    broken.open_ms - 2 * FIVE_MINUTES]
        if not relevant:
            continue
        pivot = relevant[-1]
        level = pivot.low
        if not five[index-1].close >= level > broken.close:
            continue
        after = [bar for bar in minutes if bar.open_ms >= broken.close_ms]
        if any(bar.close >= level for bar in after):
            continue
        now = minutes[-1]
        for retest in reversed(after[-4:-1]):
            if retest.high < level or now.close >= retest.low or now.close >= now.open:
                continue
            if any(bar.high > retest.high for bar in after if bar.open_ms > retest.open_ms):
                continue
            lower = [bar.low for bar in pivots if bar.open_ms < broken.open_ms and bar.low < now.close]
            if not lower:
                return "confirmed but no prior support for a target", None
            return "confirmed", (now, level, retest.high, max(lower))
        return f"watching failed rebound at {level}", None
    return "waiting for a confirmed 5m swing-low break", None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--anchor", required=True, type=datetime.fromisoformat)
    parser.add_argument("--hours", type=float, default=4)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    if args.anchor.tzinfo is None or not 0 < args.hours <= 12:
        parser.error("Expected an anchor with timezone and duration between 0 and 12 hours")
    symbol = args.symbol.upper()
    token, chats = telegram_config(env_file=args.env_file)
    anchor = int(args.anchor.timestamp()*1000)
    started = request_json("/fapi/v1/time")["serverTime"]
    until = time.monotonic() + args.hours * 3600
    last_seen = started
    previous_status = None
    print(f"{symbol}: started at {datetime.fromtimestamp(started/1000, VIETNAM).isoformat()}; "
          f"expires after {args.hours:g} hours", flush=True)
    while time.monotonic() < until:
        try:
            rows = request_json("/fapi/v1/klines", {"symbol":symbol,"interval":"1m","limit":480})
            minutes = [rest_candle(symbol,"1m",row) for row in rows[:-1]]
            if any(first.close_ms != second.open_ms for first, second in zip(minutes,minutes[1:])):
                raise ValueError("Missing one-minute candle")
            status, signal = setup(minutes, anchor)
            if status != previous_status:
                print(status, flush=True)
                previous_status = status
            newest = minutes[-1].close_ms
            if newest > last_seen and signal:
                bar, level, stop, support = signal
                quote = request_json("/fapi/v1/ticker/bookTicker", {"symbol": symbol})
                price = Decimal(quote["bidPrice"])
                now_ms = request_json("/fapi/v1/time")["serverTime"]
                reward = price-support-Decimal(".0015")*(price+support)
                risk = stop-price+Decimal(".0015")*(price+stop)
                if (0 <= now_ms-bar.close_ms <= 15_000 and support < price < stop
                        and reward >= Decimal(".5")*risk):
                    message = (
                        f"{symbol} · SHORT mô phỏng\n"
                        f"5m mất mốc {level}; 1m hồi thất bại và đóng ở {bar.close}\n"
                        f"Giá tham chiếu {price} | Stop tham chiếu {stop} | Hỗ trợ {support}\n"
                        f"Giữ tối đa 5 phút trong demo.\n"
                        f"https://www.binance.com/en/futures/{symbol}"
                    )
                    delivery = [telegram_send(token, chat, message)["status"] for chat in chats]
                    print("Telegram:", ", ".join(delivery), flush=True)
                    if "API_ACCEPTED" in delivery:
                        return
            last_seen = max(last_seen, newest)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            print("Data retry:", type(exc).__name__, flush=True)
        time.sleep(3)
    print("Watch finished", flush=True)


if __name__ == "__main__":
    main()
