"""Research-only confirmed swing breakdown/retest; consumes closed 1m candles."""

from collections import deque
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path

from .candles import CandleGap, rest_candle
from .weekly_backtest import DAY, account, context, get_rows


PROFILE = "post-pump-structure-short-1"


class PostPumpShort:
    """Fixed baseline: >=8%/60m, 180m TTL, 2-right-bar swing, 10m retest."""

    def __init__(self):
        self.history = deque(maxlen=61)
        self.event = None
        self.audit = []
        self.ready_ms = 0

    def log(self, bar, state, reason):
        self.audit.append({"bar_close_ms": bar.close_ms, "state": state, "reason": reason,
                           "event_id": self.event["id"], "peak": str(self.event["peak"]),
                           "support": str(self.event.get("support"))})

    def consume(self, bar):
        if bar.interval != "1m":
            raise ValueError("Expected closed 1m data")
        if self.history:
            previous = self.history[-1]
            if bar.symbol != previous.symbol:
                raise ValueError("One symbol per engine")
            if bar == previous:
                return None
            if bar.open_ms != previous.close_ms or bar.volume <= 0:
                if self.event:
                    self.log(bar, "INVALIDATED", "DATA_INVALID")
                self.event = None
                self.history.clear()
                raise CandleGap("Missing/conflicting/zero-volume bar")
        if bar.volume <= 0:
            raise CandleGap("Zero volume")
        prior = list(self.history)
        self.history.append(bar)
        if self.event is None:
            if len(prior) >= 60 and bar.open_ms >= self.ready_ms and bar.close/prior[-60].open >= D("1.08"):
                identity = f"{PROFILE}|{bar.symbol}|{bar.close_ms}"
                self.event = {"id": hashlib.sha256(identity.encode()).hexdigest(), "start": bar.close_ms,
                              "peak": bar.high, "peak_ms": bar.open_ms, "state": "TRACK"}
                self.log(bar, "TRACK", "PUMP_8PCT_60M")
            return None
        e = self.event
        if bar.close_ms-e["start"] > 180*60000:
            self.log(bar, "EXPIRED", "EVENT_TTL")
            self.event = None
            return None
        if e["state"] == "TRACK":
            if bar.high > e["peak"]:
                e.update(peak=bar.high, peak_ms=bar.open_ms)
                e.pop("support", None)
            # Confirm a strict 2-left/2-right pivot, only AFTER its two right bars closed.
            recent = list(self.history)[-5:]
            pivot = recent[2]
            if (pivot.open_ms > e["peak_ms"] and
                    all(pivot.low < other.low for j, other in enumerate(recent) if j != 2)):
                e.update(support=pivot.low, support_known_ms=bar.close_ms)
                self.log(bar, "TRACK", "SWING_LOW_CONFIRMED")
            if "support" in e and bar.close_ms > e["support_known_ms"]:
                buffer = e["support"]*D(".001")
                if bar.close < e["support"]-buffer:
                    e.update(state="RETEST", breakdown_ms=bar.close_ms, buffer=buffer)
                    self.log(bar, "RETEST", "BREAKDOWN")
            return None
        level, buffer = e["support"], e["buffer"]
        if bar.high > e["peak"] or bar.close > level+buffer:
            self.log(bar, "INVALIDATED", "STRUCTURE_RECLAIMED")
            self.event = None
        elif bar.close_ms-e["breakdown_ms"] > 10*60000:
            self.log(bar, "EXPIRED", "RETEST_TTL")
            self.event = None
        elif (level-buffer <= bar.high <= level+buffer and bar.close < level-buffer
              and bar.close < bar.open and bar.high > bar.low
              and (bar.close-bar.low)/(bar.high-bar.low) <= D(".35")):
            self.log(bar, "CANDIDATE", "RETEST_REJECTED")
            result = {"profile": PROFILE, "event_id": e["id"], "symbol": bar.symbol,
                      "side": "short", "decision_ms": bar.close_ms, "bar_close_ms": bar.close_ms,
                      "detection_ms": e["start"], "trigger": str(bar.close),
                      "stop": str(bar.high+buffer), "support": str(level),
                      "support_known_ms": e["support_known_ms"], "actionable": False}
            self.event = None
            self.ready_ms = bar.close_ms+30*60000
            return result
        return None


def run(source, cache):
    """Offline rerun using exact cached HTTP requests from an earlier weekly report."""
    report = json.loads(source.read_text())
    start, end = report["start_ms"], report["end_ms"]
    symbol = next(iter(report["coverage"]))
    # Deny network even if one cache entry is absent.
    from unittest.mock import patch
    with patch("signaltrading.weekly_backtest.request_json", side_effect=RuntimeError("Offline cache miss")):
        rows = get_rows(symbol, "1m", start-120*60000, end, cache)
        marks = get_rows(symbol, "1m", start, end, cache, mark=True)
    from .weekly_backtest import cached
    with patch("signaltrading.weekly_backtest.request_json", side_effect=RuntimeError("Offline cache miss")):
        funding = cached("/fapi/v1/fundingRate", {"symbol": symbol, "startTime": start,
                                                "endTime": end-1, "limit": 1000}, cache)
    bars = [rest_candle(symbol, "1m", row) for row in rows]
    engine, opps, gaps = PostPumpShort(), [], 0
    for i, bar in enumerate(bars):
        try:
            signal = engine.consume(bar)
        except CandleGap:
            gaps += 1
            if bar.volume > 0:
                engine.consume(bar)
            continue
        if signal and start <= signal["detection_ms"] <= signal["decision_ms"] < end:
            signal.update(context_5m=context(bars, i, 5), context_15m=context(bars, i, 15))
            opps.append((bars, i, signal))
    results = {}
    for cost in (1, 2):
        for label, left, right in (("full", start, end), ("development", start, start+5*DAY),
                                    ("previously_seen_last_two_days", start+5*DAY, end)):
            subset = [item for item in opps if left <= item[2]["detection_ms"] <= item[2]["decision_ms"] < right]
            results[f"cost_{cost}x/{label}"] = account(subset, {symbol: {row[0]: row for row in marks}},
                                                      {symbol: funding}, left, right, cost=cost)
    return {"profile": PROFILE, "symbol": symbol, "source_report": str(source.resolve()),
            "start_ms": start, "end_ms": end, "audit": engine.audit, "data_resets": gaps,
            "candidates": [item[2] for item in opps], "results": results,
            "status": "EXPLORATORY_NOT_OUT_OF_SAMPLE",
            "limitations": report["limitations"] + ["New rules designed after inspecting RIVER; all three symbols previously seen",
                                                      "Retest-local stop, not protection from a renewed pump; no live alerts"]}


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, nargs="+", required=True)
    parser.add_argument("--cache", type=Path, default=Path("data/binance-weekly-cache"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() in {path.resolve() for path in args.source}:
        parser.error("Cannot overwrite source reports")
    results = [run(source, args.cache) for source in args.source]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    for result in results:
        print(result["symbol"], "candidates", len(result["candidates"]))
        for key, value in result["results"].items():
            print(key, {k: v for k, v in value.items() if k != "ledger"})


if __name__ == "__main__":
    main()