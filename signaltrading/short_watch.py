"""Short alerts from a three-bar pump and a closed one-minute rejection."""

from collections import deque
from decimal import Decimal
import hashlib

from .candles import Candle, CandleGap, INTERVALS, WatchEngine, WilderRSI


PROFILE = "pump-reversal-short-1"
PUMP_THRESHOLD = Decimal("3")
WATCH_INTERVALS = ("1m",)
MIN_HISTORY = 255
MIN_RSI_5M = Decimal("70")
MIN_EXCESS_BAND_WIDTH = Decimal("0.25")
CONFIRMATION_MS = 300_000


def bollinger_bands(closes):
    mean = sum(closes) / len(closes)
    variance = sum((close - mean) ** 2 for close in closes) / len(closes)
    distance = 2 * variance.sqrt()
    return mean - distance, mean + distance


def five_minute_bars(minutes):
    bars = []
    for offset, first in enumerate(minutes[:-4]):
        if first.open_ms % INTERVALS["5m"]:
            continue
        group = minutes[offset:offset + 5]
        bars.append(Candle(first.symbol, "5m", first.open_ms, group[-1].close_ms,
                           first.open, max(bar.high for bar in group),
                           min(bar.low for bar in group), group[-1].close,
                           sum(bar.volume for bar in group)))
    return bars


class ShortWatchEngine(WatchEngine):
    intervals = WATCH_INTERVALS

    def __init__(self):
        super().__init__()
        self.minutes = {}

    def reset_series(self):
        self.minutes.clear()

    def consume(self, candle, known_ms, *, historical=False):
        if candle.interval != "1m" or known_ms < candle.close_ms:
            raise ValueError("Expected a completed one-minute candle")
        minutes = self.minutes.setdefault(candle.symbol, deque(maxlen=MIN_HISTORY))
        if minutes:
            previous = minutes[-1]
            if candle.open_ms <= previous.open_ms:
                if candle.open_ms == previous.open_ms and candle != previous:
                    raise CandleGap("Conflicting closed candle")
                return None
            if candle.open_ms != previous.close_ms:
                raise CandleGap("Missing closed candle")
        minutes.append(candle)
        if historical or len(minutes) < MIN_HISTORY or candle.volume == 0:
            return None

        # The confirming 1m candle must start after the pump has closed.
        minute_bars = list(minutes)
        five = five_minute_bars(minute_bars[:-1])
        pump = five[-3:]
        age = candle.close_ms - pump[-1].close_ms
        if age > CONFIRMATION_MS or any(bar.close <= bar.open for bar in pump):
            return None
        if not pump[0].close < pump[1].close < pump[2].close:
            return None
        gain = 100 * (pump[-1].close / pump[0].open - 1)
        if gain < PUMP_THRESHOLD:
            return None

        rsi = WilderRSI()
        for bar in five:
            rsi.update(bar.close)
        if rsi.value < MIN_RSI_5M:
            return None
        lower_5m, upper_5m = bollinger_bands([bar.close for bar in five[-20:]])
        width = upper_5m - lower_5m
        excess = pump[-1].high - upper_5m
        if width <= 0 or excess < width * MIN_EXCESS_BAND_WIDTH:
            return None

        span = candle.high - candle.low
        body = candle.open - candle.close
        if span <= 0 or body < span * Decimal("0.60") or candle.close - candle.low > span / 4:
            return None
        _, upper_1m = bollinger_bands([bar.close for bar in minute_bars[-20:]])
        _, previous_upper = bollinger_bands([bar.close for bar in minute_bars[-21:-1]])
        previous = minute_bars[-2]
        rejection = candle.close < upper_1m and (
            candle.high >= upper_1m or previous.high >= previous_upper
        )
        breaks_low = candle.close < previous.low
        if not (rejection or breaks_low):
            return None

        score = 2 + int(rejection) + int(breaks_low)
        kind = "WATCH_SHORT_REVERSAL"
        key = (candle.symbol, "1m", kind)
        if known_ms - self.last_watch.get(key, -10**18) < self.cooldown_ms:
            return None
        self.last_watch[key] = known_ms
        identity = f"{PROFILE}|{candle.symbol}|{pump[-1].close_ms}"
        return {
            "observation_id": hashlib.sha256(identity.encode()).hexdigest(),
            "profile": PROFILE, "source": "binance_usdm", "symbol": candle.symbol,
            "interval": "1m", "kind": kind, "bar_close_ms": candle.close_ms,
            "decision_ms": known_ms, "expires_ms": known_ms + 30_000,
            "pump_close_ms": pump[-1].close_ms, "pump_pct": str(gain),
            "price": str(candle.close), "reference_high": str(max(
                [bar.high for bar in pump] +
                [bar.high for bar in minutes if bar.open_ms >= pump[-1].close_ms]
            )),
            "score": score, "bb_rejection": rejection, "breaks_low": breaks_low,
            "rsi_5m": str(rsi.value), "bb_excess_width_5m": str(excess / width),
            "actionable": False,
        }
