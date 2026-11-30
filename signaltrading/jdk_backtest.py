"""Price-only backtest of failed upside breaks at a prior 24-hour high."""

from collections import deque
from decimal import Decimal as D
import hashlib

from .short_watch import five_minute_bars


VARIANTS = ("swing_failure", "failed_auction")
FIVE = 300_000
HOUR = 3_600_000
RETEST_TOLERANCE = D(".003")
MIN_SWEEP = D(".001")


def candidates(bars, start, end):
    five = five_minute_bars(bars)
    minute_indexes = {bar.open_ms: index for index, bar in enumerate(bars)}
    hourly_highs = deque(maxlen=24)
    hourly_high = None
    attempt = None
    failure = None
    for bar in five:
        if bar.close_ms >= end:
            return
        if bar.open_ms % HOUR == 0:
            hourly_high = bar.high
        elif hourly_high is not None:
            hourly_high = max(hourly_high, bar.high)
        level = max(hourly_highs) if len(hourly_highs) == 24 else None
        if bar.close_ms % HOUR == 0 and hourly_high is not None:
            hourly_highs.append(hourly_high)

        if failure:
            variant, pivot, peak, failed_at = failure
            if bar.close_ms - failed_at > 3 * FIVE or bar.close >= pivot or bar.high > peak:
                failure = None
            elif bar.high >= pivot * (1 - RETEST_TOLERANCE):
                next_index = minute_indexes.get(bar.close_ms, len(bars))
                for index in range(next_index, min(next_index + 5, len(bars))):
                    minute = bars[index]
                    if minute.close_ms >= end or minute.high > peak or minute.close >= pivot:
                        break
                    if minute.close < bar.low and minute.close < minute.open:
                        if minute.close_ms >= start:
                            identity = f"jdk|{variant}|{bar.symbol}|{failed_at}"
                            yield variant, index, peak, hashlib.sha256(identity.encode()).hexdigest()
                        break
                failure = None
            continue

        if attempt:
            pivot, peak, opened_at, closes_above = attempt
            peak = max(peak, bar.high)
            if bar.close_ms - opened_at > 6 * FIVE:
                attempt = None
            elif bar.close < pivot:
                if closes_above >= 2:
                    failure = ("failed_auction", pivot, peak, bar.close_ms)
                attempt = None
            else:
                attempt = (pivot, peak, opened_at, closes_above + 1)
            continue

        if level is not None and bar.high >= level * (1 + MIN_SWEEP) and bar.open <= level:
            if bar.close < level:
                failure = ("swing_failure", level, bar.high, bar.close_ms)
            else:
                attempt = (level, bar.high, bar.close_ms, 1)
