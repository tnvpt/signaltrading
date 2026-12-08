"""Experimental 1h trend / confirmed 15m 1-2-3 / 5m entry. No live orders."""

from collections import Counter, deque
from decimal import Decimal as D
import hashlib

from .candles import Candle, CandleGap, EMA
from .trend_pullback import Frame, MINUTE


class Pattern123:
    def __init__(self, tick, mode="break"):
        if mode not in ("break", "retest") or tick <= 0:
            raise ValueError("Invalid experimental configuration")
        self.tick, self.mode = tick, mode
        self.history = deque(maxlen=60)
        self.frame = Frame(15)
        self.fast, self.slow = EMA(20), EMA(50)
        self.slope = deque(maxlen=4)
        self.direction = 0
        self.used = set()
        self.setup = None
        self.cooldown = 0
        self.funnel = Counter()
        self.audit = []

    def consume(self, bar):
        if bar.interval != "1m":
            raise ValueError("Expected 1m")
        if self.history:
            previous = self.history[-1]
            if previous.symbol != bar.symbol:
                raise ValueError("One symbol per engine")
            if previous == bar:
                return None
            if previous.close_ms != bar.open_ms or bar.volume <= 0:
                self.__init__(self.tick, self.mode)
                raise CandleGap("Invalid continuous history")
        if bar.volume <= 0:
            raise CandleGap("Zero volume")
        self.history.append(bar)
        completed = {}
        for minutes in (5, 15, 60):
            if bar.close_ms % (minutes*MINUTE) or len(self.history) < minutes:
                continue
            group = list(self.history)[-minutes:]
            completed[minutes] = Candle(bar.symbol, "1h" if minutes == 60 else f"{minutes}m",
                                        group[0].open_ms, bar.close_ms, group[0].open,
                                        max(b.high for b in group), min(b.low for b in group),
                                        bar.close, sum(b.volume for b in group))
        if 60 in completed:
            self.slope.append(self.fast.update(bar.close))
            self.slow.update(bar.close)
            self.direction = 0
            if self.slow.value is not None and len(self.slope) == 4 and self.slope[0] is not None:
                if bar.close > self.fast.value > self.slow.value and self.fast.value > self.slope[0]:
                    self.direction = 1
                elif bar.close < self.fast.value < self.slow.value and self.fast.value < self.slope[0]:
                    self.direction = -1
        if 15 in completed:
            self.frame.update(completed[15])
        if self.setup:
            e, d = self.setup, self.setup["direction"]
            extreme = bar.low if d == 1 else bar.high
            reason = None
            if self.direction != d:
                reason = "REGIME_CHANGED"
            elif d*(extreme-e["stop"]) <= 0:
                reason = "STOP_INVALIDATED"
            elif bar.close_ms >= e["known_ms"]+60*MINUTE:
                reason = "PATTERN_TTL"
            elif e["state"] == "RETEST" and bar.close_ms >= e["break_ms"]+15*MINUTE:
                reason = "RETEST_TTL"
            elif 5 in completed:
                candle = completed[5]
                if candle.open_ms >= e["known_ms"] and e["state"] == "BREAK":
                    if d*(candle.close-e["level"]) > e["buffer"]:
                        self.funnel["BREAK_CONFIRMED"] += 1
                        if self.mode == "break":
                            return self.emit(bar)
                        e.update(state="RETEST", break_ms=bar.close_ms)
                elif e["state"] == "RETEST" and candle.open_ms >= e["break_ms"]:
                    touch = candle.low if d == 1 else candle.high
                    if (abs(touch-e["level"]) <= e["buffer"] and
                            d*(candle.close-e["level"]) > e["buffer"] and
                            d*(candle.close-candle.open) > 0):
                        return self.emit(bar)
            if reason:
                self.funnel[reason] += 1
                self.audit.append({"known_ms": bar.close_ms, "reason": reason, "setup_id": e["id"]})
                self.setup = None
            return None
        if 15 not in completed or bar.close_ms < self.cooldown:
            return None
        self.funnel["EVALUATIONS"] += 1
        if not self.direction or self.frame.atr is None or len(self.frame.pivots) < 3:
            self.funnel["NO_TREND_OR_WARMUP"] += 1
            return None
        p1, p2, p3 = list(self.frame.pivots)[-3:]
        d = self.direction
        kinds = ("low", "high", "low") if d == 1 else ("high", "low", "high")
        if (tuple(p["kind"] for p in (p1, p2, p3)) != kinds or
                not p1["open_ms"] < p2["open_ms"] < p3["open_ms"] or
                d*(p3["price"]-p1["price"]) <= 0 or
                d*(p2["price"]-p3["price"]) <= 0 or
                bar.close_ms-p1["open_ms"] > 8*60*MINUTE):
            self.funnel["PATTERN_FILTER"] += 1
            return None
        key = (p1["open_ms"], p2["open_ms"], p3["open_ms"], d)
        if key in self.used:
            return None
        self.used.add(key)
        buffer = max(2*self.tick, D(".1")*self.frame.atr)
        # Do not enter old breakouts already completed before pattern confirmation.
        if d*(bar.close-p2["price"]) > buffer:
            self.funnel["ALREADY_BROKEN"] += 1
            return None
        self.setup = {"id": hashlib.sha256(f"123|{self.mode}|{bar.symbol}|{key}".encode()).hexdigest(),
                      "state": "BREAK", "direction": d, "known_ms": bar.close_ms,
                      "level": p2["price"], "stop": p3["price"]-d*buffer,
                      "atr": self.frame.atr, "buffer": buffer,
                      "pivots": [{k: str(v) if isinstance(v, D) else v for k, v in p.items()}
                                 for p in (p1, p2, p3)]}
        self.funnel["PATTERN"] += 1
        return None

    def emit(self, bar):
        e = self.setup
        signal = {"profile": "123-continuation-experiment-01", "entry_mode": self.mode,
                  "symbol": bar.symbol, "direction": e["direction"],
                  "side": "long" if e["direction"] == 1 else "short", "setup_id": e["id"],
                  "decision_ms": bar.close_ms, "detection_ms": e["known_ms"],
                  "trigger": str(bar.close), "stop": str(e["stop"]), "atr": str(e["atr"]),
                  "buffer": str(e["buffer"]), "obstacles": [], "pivots": e["pivots"],
                  "execution_eligible": False}
        self.funnel["CANDIDATE"] += 1
        self.setup = None
        self.cooldown = bar.close_ms+60*MINUTE
        return signal