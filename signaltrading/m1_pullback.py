"""Experimental M5 structure / M1 reversal; completed candles, no orders."""

from collections import Counter, deque
from dataclasses import asdict, dataclass
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json

from .candles import Candle, CandleGap


MINUTE = 60_000
PROFILE = "m5-m1-pullback-1"


def rounded(value, step, up=False):
    return (value / step).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR) * step


@dataclass(frozen=True)
class Config:
    mode: str = "break"
    warmup: int = 50
    ttl_minutes: int = 5
    cooldown_minutes: int = 10
    reward_r: D = D(3)
    zone_atr: D = D(".30")
    buffer_atr: D = D(".05")

    def __post_init__(self):
        if self.mode not in ("break", "retest"):
            raise ValueError("Unknown trigger mode")
        if any(type(v) is not int or v < 1 for v in
               (self.warmup, self.ttl_minutes, self.cooldown_minutes)):
            raise ValueError("Positive integer lookbacks required")
        if any(not isinstance(v, D) or not v.is_finite() or v <= 0 for v in
               (self.reward_r, self.zone_atr, self.buffer_atr)):
            raise ValueError("Positive Decimal thresholds required")

    @property
    def digest(self):
        return hashlib.sha256(json.dumps(asdict(self), default=str, sort_keys=True).encode()).hexdigest()


class Context:
    def __init__(self):
        self.bars = deque(maxlen=80)
        self.pivots = deque(maxlen=24)
        self.count = 0
        self.atr = None
        self.seed = []

    def update(self, bar):
        if self.bars:
            prev = self.bars[-1]
            tr = max(bar.high - bar.low, abs(bar.high - prev.close), abs(bar.low - prev.close))
            if self.atr is None:
                self.seed.append(tr)
                if len(self.seed) == 14:
                    self.atr = sum(self.seed) / 14
            else:
                self.atr = (13 * self.atr + tr) / 14
        self.bars.append(bar)
        self.count += 1
        if len(self.bars) >= 5:
            group = list(self.bars)[-5:]
            mid = group[2]
            for kind in ("high", "low"):
                value = getattr(mid, kind)
                if all((value > getattr(b, kind) if kind == "high" else value < getattr(b, kind))
                       for i, b in enumerate(group) if i != 2):
                    self.pivots.append({"kind": kind, "price": value,
                                        "open_ms": mid.open_ms, "known_ms": bar.close_ms})

    def trend(self, warmup=50):
        if self.count < warmup or len(self.pivots) < 4 or not self.atr:
            return 0
        pivots = list(self.pivots)[-4:]
        if any(p["open_ms"] < self.bars[-1].close_ms - 120 * MINUTE for p in pivots):
            return 0
        if any(a["kind"] == b["kind"] or a["open_ms"] == b["open_ms"]
               for a, b in zip(pivots, pivots[1:])):
            return 0
        highs = [p["price"] for p in pivots if p["kind"] == "high"]
        lows = [p["price"] for p in pivots if p["kind"] == "low"]
        if highs[1] > highs[0] and lows[1] > lows[0]:
            return 1
        if highs[1] < highs[0] and lows[1] < lows[0]:
            return -1
        return 0


def reversal(bar, previous, direction):
    body, span = direction * (bar.close - bar.open), bar.high - bar.low
    if body <= 0 or span <= 0:
        return None
    engulf = (direction * (previous.close - previous.open) < 0
              and direction * (bar.open - previous.close) <= 0
              and direction * (bar.close - previous.open) >= 0)
    wick = min(bar.open, bar.close) - bar.low if direction == 1 else bar.high - max(bar.open, bar.close)
    location = (bar.close - bar.low) / span if direction == 1 else (bar.high - bar.close) / span
    pin = wick >= 2 * body and body >= D(".1") * span and location >= D(".65")
    return "engulfing" if engulf else "pin_bar" if pin else None


class Pullback:
    def __init__(self, tick, config=None):
        if not isinstance(tick, D) or not tick.is_finite() or tick <= 0:
            raise ValueError("Explicit positive tick required")
        self.tick, self.config = tick, config or Config()
        self.history = deque(maxlen=100)
        self.context = Context()
        self.setup = None
        self.cooldown = 0
        self.funnel = Counter()

    def cancel(self, reason):
        self.funnel[reason] += 1
        self.setup = None

    def consume(self, bar):
        if bar.interval != "1m":
            raise ValueError("Expected completed 1m")
        if self.history:
            previous = self.history[-1]
            if previous.symbol != bar.symbol:
                raise ValueError("One symbol per detector")
            if previous == bar:
                return None
            if bar.open_ms != previous.close_ms or bar.volume <= 0:
                self.history.clear()
                self.context = Context()
                self.cancel("DATA_INVALID")
                raise CandleGap("Gap/conflict/zero-volume; warmup reset")
        if bar.volume <= 0:
            raise CandleGap("Zero-volume candle")
        self.history.append(bar)
        if bar.close_ms % (5 * MINUTE) == 0 and len(self.history) >= 5:
            group = list(self.history)[-5:]
            if group[0].open_ms % (5 * MINUTE) == 0:
                self.context.update(Candle(bar.symbol, "5m", group[0].open_ms, bar.close_ms,
                                          group[0].open, max(b.high for b in group),
                                          min(b.low for b in group), bar.close,
                                          sum(b.volume for b in group)))
        direction = self.context.trend(self.config.warmup)
        if self.setup:
            e = self.setup
            d = e["direction"]
            adverse = bar.low if d == 1 else bar.high
            if direction != d:
                self.cancel("REGIME_CHANGED")
            elif d * (adverse - e["stop"]) <= 0:
                self.cancel("STOP_BEFORE_SIGNAL")
            elif bar.close_ms >= e["detected_ms"] + self.config.ttl_minutes * MINUTE:
                self.cancel("SETUP_EXPIRED")
            elif e["state"] == "retest" and bar.close_ms >= e["break_ms"] + 3 * MINUTE:
                self.cancel("RETEST_EXPIRED")
            elif bar.open_ms >= e["known_ms"]:
                if e["state"] == "break" and d * (bar.close - e["level"]) > e["buffer"]:
                    if self.config.mode == "break":
                        return self.emit(bar)
                    e.update(state="retest", break_ms=bar.close_ms, known_ms=bar.close_ms)
                    self.funnel["BREAK_CONFIRMED"] += 1
                elif e["state"] == "retest":
                    touch = bar.low if d == 1 else bar.high
                    if (abs(touch - e["level"]) <= e["buffer"]
                            and d * (bar.close - e["level"]) > e["buffer"]
                            and d * (bar.close - bar.open) > 0):
                        return self.emit(bar)
            return None
        if not direction or len(self.history) < 5 or bar.close_ms < self.cooldown:
            self.funnel["NO_TREND_OR_WARMUP_OR_COOLDOWN"] += 1
            return None
        atr = self.context.atr
        pattern = reversal(bar, self.history[-2], direction)
        if pattern is None:
            return None
        buffer = max(2 * self.tick, self.config.buffer_atr * atr)
        touch = bar.low if direction == 1 else bar.high
        levels = [p["price"] for p in list(self.context.pivots)[-4:]]
        eligible = [level for level in levels if abs(touch - level) <= self.config.zone_atr * atr
                    and direction * (bar.close - level) >= -buffer]
        if not eligible:
            self.funnel["LOCATION_REJECT"] += 1
            return None
        group = list(self.history)[-5:]
        extreme = min(b.low for b in group) if direction == 1 else max(b.high for b in group)
        stop = rounded(extreme - direction * buffer, self.tick, up=direction == -1)
        distance = direction * (bar.close - stop)
        if not D(".30") * atr <= distance <= 2 * atr:
            self.funnel["STOP_DISTANCE_REJECT"] += 1
            return None
        level = bar.high if direction == 1 else bar.low
        identity = f"{PROFILE}|{self.config.digest}|{bar.symbol}|{direction}|{bar.close_ms}"
        self.setup = {"id": hashlib.sha256(identity.encode()).hexdigest(), "direction": direction,
                      "detected_ms": bar.close_ms, "known_ms": bar.close_ms, "state": "break",
                      "level": level, "stop": stop, "buffer": buffer, "atr": atr,
                      "pattern": pattern, "zone": min(eligible, key=lambda v: abs(touch - v)),
                      "obstacles": [p["price"] for p in self.context.pivots
                                    if p["kind"] == ("high" if direction == 1 else "low")]}
        self.funnel["SETUP"] += 1
        return None

    def emit(self, bar):
        e, d = self.setup, self.setup["direction"]
        distance = d * (bar.close - e["stop"])
        target = rounded(bar.close + d * self.config.reward_r * distance, self.tick, up=d == -1)
        obstacles = [p for p in e["obstacles"] if d * (p - bar.close) > 0]
        self.cooldown = bar.close_ms + self.config.cooldown_minutes * MINUTE
        self.setup = None
        if (target <= 0 or distance <= 0 or distance > 2 * e["atr"]
                or any(d * (target - p) >= -e["buffer"] for p in obstacles)):
            self.funnel["ROOM_OR_DISTANCE_REJECT"] += 1
            return None
        self.funnel["CANDIDATE"] += 1
        return {"profile": PROFILE, "mode": self.config.mode, "config_hash": self.config.digest,
                "setup_id": e["id"], "symbol": bar.symbol, "direction": d,
                "side": "long" if d == 1 else "short", "decision_ms": bar.close_ms,
                "detection_ms": e["detected_ms"], "trigger": str(bar.close),
                "stop": str(e["stop"]), "target": str(target), "atr": str(e["atr"]),
                "pattern": e["pattern"], "zone": str(e["zone"]),
                "expires_ms": bar.close_ms + 30_000, "execution_eligible": False,
                "status": "WATCH_ONLY", "liquidation_check": "UNKNOWN"}