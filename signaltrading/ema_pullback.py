"""Exploratory alternative, not the reviewed structure profile or a live signal."""

from collections import Counter, deque
from decimal import Decimal as D
import hashlib

from .candles import Candle, CandleGap, EMA
from .trend_pullback import Frame, MINUTE


class EMAPullback:
    def __init__(self, tick):
        if tick <= 0:
            raise ValueError("Positive tick required")
        self.tick = tick
        self.history = deque(maxlen=15)
        self.five = Frame(5)
        self.ema5 = EMA(20)
        self.fast = EMA(20)
        self.slow = EMA(50)
        self.slope = deque(maxlen=4)
        self.last15 = None
        self.setup = None
        self.cooldown = 0
        self.audit = []
        self.funnel = Counter()

    def consume(self, bar):
        if bar.interval != "1m":
            raise ValueError("Expected 1m")
        if self.history:
            prev = self.history[-1]
            if prev.symbol != bar.symbol:
                raise ValueError("One symbol per engine")
            if prev == bar:
                return None
            if prev.close_ms != bar.open_ms or bar.volume <= 0:
                self.__init__(self.tick)
                raise CandleGap("Gap/conflict/zero-volume")
        if bar.volume <= 0:
            raise CandleGap("Zero-volume")
        self.history.append(bar)
        completed = {}
        for minutes in (5, 15):
            if bar.close_ms % (minutes*MINUTE) or len(self.history) < minutes:
                continue
            group = list(self.history)[-minutes:]
            completed[minutes] = Candle(bar.symbol, f"{minutes}m", group[0].open_ms, bar.close_ms,
                                        group[0].open, max(b.high for b in group),
                                        min(b.low for b in group), bar.close, sum(b.volume for b in group))
        if 15 in completed:
            self.last15 = bar.close
            self.slope.append(self.fast.update(bar.close))
            self.slow.update(bar.close)
        if 5 in completed:
            self.five.update(completed[5])
            self.ema5.update(bar.close)
        direction = 0
        if self.slow.value is not None and len(self.slope) == 4 and self.slope[0] is not None:
            if self.fast.value > self.slow.value and self.fast.value > self.slope[0] and self.last15 > self.slow.value:
                direction = 1
            elif self.fast.value < self.slow.value and self.fast.value < self.slope[0] and self.last15 < self.slow.value:
                direction = -1
        if self.setup:
            e = self.setup
            d = e["direction"]
            extreme = bar.low if d == 1 else bar.high
            reason = None
            if direction != d:
                reason = "TREND_CHANGED"
            elif d*(extreme-e["stop"]) <= 0:
                reason = "STOP_BEFORE_TRIGGER"
            elif bar.close_ms >= e["decision_ms"]+10*MINUTE:
                reason = "TRIGGER_TTL"
            elif bar.open_ms >= e["decision_ms"] and d*(bar.close-e["level"]) > e["buffer"]:
                self.setup = None
                self.cooldown = bar.close_ms+30*MINUTE
                self.funnel["CANDIDATE"] += 1
                return {"profile": "ema-pullback-experiment-01", "symbol": bar.symbol,
                        "setup_id": e["id"], "direction": d, "side": "long" if d == 1 else "short",
                        "decision_ms": bar.close_ms, "detection_ms": e["decision_ms"],
                        "trigger": str(bar.close), "stop": str(e["stop"]), "atr": str(e["atr"]),
                        "buffer": str(e["buffer"]), "obstacles": [], "execution_eligible": False}
            if reason:
                self.funnel[reason] += 1
                self.audit.append({"setup_id": e["id"], "known_ms": bar.close_ms, "reason": reason})
                self.setup = None
            return None
        if 5 not in completed or bar.close_ms < self.cooldown:
            return None
        self.funnel["EVALUATIONS"] += 1
        if not direction or self.five.count < 60 or self.ema5.value is None:
            self.funnel["NO_TREND_OR_WARMUP"] += 1
            return None
        candle, atr, ema = completed[5], self.five.atr, self.ema5.value
        d = direction
        touch = candle.low <= ema if d == 1 else candle.high >= ema
        span = candle.high-candle.low
        location = (candle.close-candle.low)/span if span else D(".5")
        if not (touch and d*(candle.close-ema)>0 and d*(candle.close-candle.open)>0
                and (location >= D(".6") if d == 1 else location <= D(".4"))):
            self.funnel["PULLBACK_FILTER"] += 1
            return None
        group = list(self.five.bars)[-3:]
        buffer = max(2*self.tick, D(".1")*atr)
        stop = min(b.low for b in group)-buffer if d == 1 else max(b.high for b in group)+buffer
        identity = f"ema01|{bar.symbol}|{d}|{bar.close_ms}"
        self.setup = {"direction": d, "stop": stop, "level": candle.high if d == 1 else candle.low,
                      "decision_ms": bar.close_ms, "buffer": buffer, "atr": atr,
                      "id": hashlib.sha256(identity.encode()).hexdigest()}
        self.funnel["PULLBACK"] += 1
        return None