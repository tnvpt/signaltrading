"""Closed-candle feasibility prototype. G0 unresolved; never execution eligible."""

from collections import Counter, deque
from decimal import Decimal as D
import hashlib

from .candles import Candle, CandleGap


MINUTE = 60000
PROFILE = "trend-pullback-ohlc-prototype-01"


class Frame:
    def __init__(self, minutes):
        self.minutes = minutes
        self.bars = deque(maxlen=240)
        self.pivots = deque(maxlen=100)
        self.atr = None
        self.seed = []
        self.count = 0

    def update(self, bar):
        if self.bars:
            prev = self.bars[-1]
            tr = max(bar.high-bar.low, abs(bar.high-prev.close), abs(bar.low-prev.close))
            if self.atr is None:
                self.seed.append(tr)
                if len(self.seed) == 14:
                    self.atr = sum(self.seed)/14
            else:
                self.atr = (13*self.atr+tr)/14
        self.bars.append(bar)
        self.count += 1
        if len(self.bars) >= 5:
            five = list(self.bars)[-5:]
            middle = five[2]
            for kind in ("high", "low"):
                price = getattr(middle, kind)
                if all((price > getattr(item, kind) if kind == "high" else price < getattr(item, kind))
                       for j, item in enumerate(five) if j != 2):
                    self.pivots.append({"kind": kind, "price": price, "open_ms": middle.open_ms,
                                        "known_ms": bar.close_ms})

    def regime(self):
        if self.count < 200 or len(self.pivots) < 4:
            return "UNKNOWN", None
        pivots = list(self.pivots)[-4:]
        cutoff = self.bars[-1].close_ms-16*15*MINUTE
        if any(p["open_ms"] < cutoff for p in pivots):
            return "UNKNOWN", None
        if any(a["kind"] == b["kind"] or a["open_ms"] == b["open_ms"]
               for a, b in zip(pivots, pivots[1:])):
            return "UNKNOWN", None
        highs = [p["price"] for p in pivots if p["kind"] == "high"]
        lows = [p["price"] for p in pivots if p["kind"] == "low"]
        if highs[1] > highs[0] and lows[1] > lows[0]:
            return "UP", lows[-1]
        if highs[1] < highs[0] and lows[1] < lows[0]:
            return "DOWN", highs[-1]
        return "RANGE", None


class TrendPullback:
    """Bar extremes approximate LAST invalidation; instantaneous finalization only."""

    def __init__(self, tick):
        if not isinstance(tick, D) or not tick.is_finite() or tick <= 0:
            raise ValueError("Positive explicit tick assumption required")
        self.tick = tick
        self.history = deque(maxlen=15)
        self.frames = {5: Frame(5), 15: Frame(15)}
        self.setup = None
        self.cooldown = 0
        self.audit = []
        self.funnel = Counter()

    def terminal(self, bar, reason):
        self.audit.append({"setup_id": self.setup["id"], "known_ms": bar.close_ms,
                           "state": self.setup["state"], "reason": reason})
        self.funnel[reason] += 1
        self.setup = None
        self.cooldown = bar.close_ms+15*MINUTE

    def consume(self, bar):
        if bar.interval != "1m":
            raise ValueError("Expected completed 1m")
        if self.history:
            prev = self.history[-1]
            if bar.symbol != prev.symbol:
                raise ValueError("One symbol per engine")
            if prev == bar:
                return None
            if bar.open_ms != prev.close_ms or bar.volume <= 0:
                if self.setup:
                    self.terminal(bar, "DATA_INVALID")
                self.history.clear()
                self.frames = {5: Frame(5), 15: Frame(15)}
                raise CandleGap("Gap/conflict/zero-volume resets all warmup")
        if bar.volume <= 0:
            raise CandleGap("Zero volume")
        self.history.append(bar)
        old_atr = self.frames[5].atr
        prior5 = list(self.frames[5].bars)
        completed = {}
        for minutes, frame in self.frames.items():
            if bar.close_ms % (minutes*MINUTE) or len(self.history) < minutes:
                continue
            group = list(self.history)[-minutes:]
            if group[0].open_ms != bar.close_ms-minutes*MINUTE:
                continue
            candle = Candle(bar.symbol, f"{minutes}m", group[0].open_ms, bar.close_ms,
                            group[0].open, max(item.high for item in group),
                            min(item.low for item in group), bar.close, sum(item.volume for item in group))
            frame.update(candle)
            completed[minutes] = candle
        regime, invalidation = self.frames[15].regime()
        if 15 in completed:
            self.funnel["regime_"+regime] += 1
        if self.setup:
            e = self.setup
            direction = e["direction"]
            adverse = bar.low if direction == 1 else bar.high
            bound = e["hold"]-direction*e["b"] if e["state"] == "PULLBACK" else e["stop"]
            crossed = direction*(adverse-bound)
            # Before freeze: strict hold violation; after freeze: touch cancels.
            if regime != e["regime"]:
                self.terminal(bar, "REGIME_CHANGED")
            elif direction*(adverse-(e["invalidation"]-direction*e["b"])) <= 0:
                self.terminal(bar, "TREND_INVALIDATED")
            elif crossed < 0 or (e["state"] != "PULLBACK" and crossed == 0):
                self.terminal(bar, "STRUCTURE_INVALIDATED")
            elif bar.close_ms >= e["detected_ms"]+45*MINUTE:
                self.terminal(bar, "TOTAL_TTL")
            elif e["state"] == "PULLBACK":
                if 5 in completed and completed[5].open_ms >= e["detected_ms"]:
                    item = completed[5]
                    e["pullback"].append(item)
                    if len(e["pullback"]) == 3:
                        group = e["pullback"]
                        closes = [e["impulse_close"]]+[item.close for item in group]
                        ph, pl = max(item.high for item in group), min(item.low for item in group)
                        if not any(direction*(b-a) < 0 for a, b in zip(closes, closes[1:])):
                            self.terminal(bar, "NO_PULLBACK")
                        elif not 0 < ph-pl <= D("1.5")*e["atr"]:
                            self.terminal(bar, "NON_COMPACT")
                        else:
                            e.update(state="BREAK", ph=ph, pl=pl, known_ms=bar.close_ms,
                                     stop=pl-e["b"] if direction == 1 else ph+e["b"])
                            self.funnel["PULLBACK_FROZEN"] += 1
            elif e["state"] == "BREAK":
                if bar.close_ms >= e["known_ms"]+10*MINUTE:
                    self.terminal(bar, "BREAK_TTL")
                elif bar.open_ms >= e["known_ms"]:
                    level = e["ph"] if direction == 1 else e["pl"]
                    if direction*(bar.close-level) > e["b"]:
                        e.update(state="RETEST", level=level, known_ms=bar.close_ms)
                        self.funnel["WATCH"] += 1
            elif e["state"] == "RETEST":
                if bar.close_ms >= e["known_ms"]+3*MINUTE:
                    self.terminal(bar, "RETEST_TTL")
                elif bar.open_ms >= e["known_ms"]:
                    extreme = bar.low if direction == 1 else bar.high
                    span = bar.high-bar.low
                    location = (bar.close-bar.low)/span if span else D(".5")
                    if (abs(extreme-e["level"]) <= e["b"] and
                            direction*(bar.close-e["level"]) > e["b"] and
                            direction*(bar.close-bar.open) > 0 and span > 0 and
                            (location >= D(".65") if direction == 1 else location <= D(".35"))):
                        signal = {"profile": PROFILE, "setup_id": e["id"], "symbol": bar.symbol,
                                  "side": "long" if direction == 1 else "short", "direction": direction,
                                  "decision_ms": bar.close_ms, "detection_ms": e["detected_ms"],
                                  "trigger": str(bar.close), "stop": str(e["stop"]),
                                  "atr": str(e["atr"]), "buffer": str(e["b"]),
                                  "obstacles": [str(p) for p in e["obstacles"]],
                                  "execution_eligible": False}
                        self.terminal(bar, "CANDIDATE")
                        return signal
            return None
        if 5 not in completed or bar.close_ms < self.cooldown:
            return None
        self.funnel["five_minute_evaluations"] += 1
        if self.frames[5].count < 200 or self.frames[15].count < 200 or old_atr is None:
            self.funnel["WARMUP"] += 1
            return None
        if regime not in ("UP", "DOWN"):
            self.funnel["NO_TREND"] += 1
            return None
        direction = 1 if regime == "UP" else -1
        candle = completed[5]
        high, low = max(b.high for b in prior5[-12:]), min(b.low for b in prior5[-12:])
        level = high if direction == 1 else low
        buffer = max(2*self.tick, D(".05")*old_atr)
        span = candle.high-candle.low
        location = (candle.close-candle.low)/span if span else D(".5")
        if (direction*(candle.close-level) <= buffer or
                direction*(candle.close-candle.open) < D(".5")*old_atr or
                span > 2*old_atr or span <= 0 or
                (location < D(".65") if direction == 1 else location > D(".35"))):
            self.funnel["IMPULSE_FILTER"] += 1
            return None
        extreme = candle.low if direction == 1 else candle.high
        if direction*(extreme-(invalidation-direction*buffer)) <= 0:
            self.funnel["IMPULSE_INVALIDATION"] += 1
            return None
        obstacles = [p["price"] for p in self.frames[15].pivots
                     if p["known_ms"] < candle.open_ms and p["open_ms"] >= candle.open_ms-32*15*MINUTE
                     and p["kind"] == ("high" if direction == 1 else "low")]
        identity = f"{PROFILE}|{bar.symbol}|{direction}|{bar.close_ms}"
        self.setup = {"id": hashlib.sha256(identity.encode()).hexdigest(), "state": "PULLBACK",
                      "direction": direction, "regime": regime, "invalidation": invalidation,
                      "detected_ms": bar.close_ms, "hold": level, "b": buffer, "atr": old_atr,
                      "impulse_close": candle.close, "pullback": [], "obstacles": obstacles}
        self.funnel["IMPULSE"] += 1
        return None