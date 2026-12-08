"""Offline, fixed-rule momentum lifecycle research. No network or order APIs."""

import argparse
from collections import Counter, deque
from dataclasses import asdict, dataclass
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path

from .candles import Candle, CandleGap
from .short_watch import five_minute_bars


MINUTE = 60_000
PROFILE = "momentum-lifecycle-research-1"


@dataclass(frozen=True)
class Config:
    pump_pct: D = D("3")
    volume_multiple: D = D("2")
    buffer_fraction: D = D("0.001")
    hold_bars: int = 3
    failure_bars: int = 3
    breakdown_bars: int = 5
    retest_bars: int = 3
    long_deadline: int = 8
    cooldown_bars: int = 5

    def __post_init__(self):
        for value in (self.pump_pct, self.volume_multiple, self.buffer_fraction):
            if not isinstance(value, D) or not value.is_finite() or value <= 0:
                raise ValueError("Thresholds must be finite positive Decimals")
        for name in ("hold_bars", "failure_bars", "breakdown_bars", "retest_bars",
                     "long_deadline", "cooldown_bars"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 1:
                raise ValueError("Bar counts must be positive integers")
        if self.long_deadline <= self.hold_bars:
            raise ValueError("Long deadline must allow a later continuation bar")


class Lifecycle:
    """One symbol, closed 1m input; independent Long/Short hypotheses per event."""

    def __init__(self, config=None):
        self.config = config or Config()
        self.bars = deque(maxlen=120)
        self.event = None
        self.audit = []
        self.ready_ms = 0

    def transition(self, side, state, candle, known_ms, reason):
        event = self.event
        previous = event[side]
        event[side] = state
        event[side + "_at"] = candle.close_ms
        self.audit.append({"event_id": event["id"], "side": side, "from": previous,
                           "to": state, "bar_close_ms": candle.close_ms,
                           "known_ms": known_ms, "reason": reason,
                           "R": str(event["R"]), "L": str(event["L"]),
                           "buffer": str(event["b"])})

    def consume(self, candle, known_ms):
        if candle.interval != "1m" or known_ms < candle.close_ms:
            raise ValueError("Only known, completed 1m bars are supported")
        if self.bars:
            previous = self.bars[-1]
            if candle.symbol != previous.symbol:
                raise ValueError("Use one Lifecycle per symbol")
            if candle.open_ms == previous.open_ms and candle == previous:
                return []
            if candle.open_ms != previous.close_ms or candle.volume <= 0:
                if self.event:
                    for side in ("long", "short"):
                        if self.event[side] not in ("INVALIDATED", "EXPIRED", "CANDIDATE"):
                            self.transition(side, "INVALIDATED", candle, known_ms, "DATA_INVALID")
                self.event = None
                self.bars.clear()
                raise CandleGap("Discontinuous, conflicting, or zero-volume candle")
        if candle.volume <= 0:
            raise CandleGap("Zero-volume candle")
        prior = list(self.bars)
        self.bars.append(candle)
        if self.event:
            return self.advance(candle, known_ms)
        if len(prior) < 105 or candle.open_ms < self.ready_ms:
            return []
        five = five_minute_bars(prior)
        if len(five) < 20:
            return []
        cfg = self.config
        resistance = max(bar.high for bar in five[-20:])
        support = min(bar.low for bar in five[-3:])
        buffer = resistance * cfg.buffer_fraction
        # Quote turnover proxy is close*base volume, NOT actual exchange quote volume.
        recent = prior[-14:] + [candle]
        baseline = prior[-74:-14]
        recent_volume = sum(bar.close * bar.volume for bar in recent) / 15
        base_volume = sum(bar.close * bar.volume for bar in baseline) / 60
        gain = 100 * (candle.close / recent[0].open - 1)
        if (gain < cfg.pump_pct or recent_volume < base_volume * cfg.volume_multiple
                or candle.close <= resistance + buffer or support >= resistance):
            return []
        identity = f"{PROFILE}|{candle.symbol}|{candle.close_ms}"
        self.event = {"id": hashlib.sha256(identity.encode()).hexdigest(),
                      "detected_ms": candle.close_ms, "R": resistance, "L": support,
                      "b": buffer, "high": candle.high, "long": "HOLD",
                      "short": "BREAKOUT", "long_at": candle.close_ms,
                      "short_at": candle.close_ms, "hold": [], "symbol": candle.symbol}
        self.audit.append({"event_id": self.event["id"], "side": "both", "from": "IDLE",
                           "to": "DETECTED", "known_ms": known_ms,
                           "bar_close_ms": candle.close_ms, "R": str(resistance),
                           "L": str(support), "buffer": str(buffer),
                           "pump_pct": str(gain), "volume_ratio": str(recent_volume/base_volume)})
        return []

    def candidate(self, side, candle, known_ms, stop):
        event = self.event
        self.transition(side, "CANDIDATE", candle, known_ms, "CONFIRMED")
        return {"event_id": event["id"], "profile": PROFILE, "symbol": candle.symbol,
                "side": side, "bar_close_ms": candle.close_ms, "decision_ms": known_ms,
                "trigger": str(candle.close), "stop": str(stop),
                "R": str(event["R"]), "L": str(event["L"]), "actionable": False}

    def advance(self, bar, known_ms):
        e, cfg, output = self.event, self.config, []
        e["high"] = max(e["high"], bar.high)
        age = (bar.close_ms - e["detected_ms"]) // MINUTE
        if e["long"] == "HOLD":
            if bar.low < e["R"] - e["b"]:
                self.transition("long", "INVALIDATED", bar, known_ms, "SUPPORT_LOST")
            else:
                e["hold"].append(bar)
                if len(e["hold"]) == cfg.hold_bars:
                    e["hold_high"] = max(item.high for item in e["hold"])
                    e["hold_low"] = min(item.low for item in e["hold"])
                    self.transition("long", "CONTINUATION", bar, known_ms, "RANGE_FROZEN")
        elif e["long"] == "CONTINUATION":
            if bar.low < e["hold_low"] - e["b"]:
                self.transition("long", "INVALIDATED", bar, known_ms, "HOLD_RANGE_LOST")
            elif age > cfg.long_deadline:
                self.transition("long", "EXPIRED", bar, known_ms, "LONG_DEADLINE")
            elif bar.close > e["hold_high"] + e["b"]:
                output.append(self.candidate("long", bar, known_ms, e["hold_low"] - e["b"]))
        state = e["short"]
        elapsed = (bar.close_ms - e["short_at"]) // MINUTE
        if state == "BREAKOUT":
            if elapsed > cfg.failure_bars:
                self.transition("short", "EXPIRED", bar, known_ms, "FAILURE_DEADLINE")
            elif bar.close < e["R"] - e["b"]:
                self.transition("short", "FAILED", bar, known_ms, "BREAKOUT_FAILED")
        elif state == "FAILED":
            if bar.close > e["R"] + e["b"]:
                self.transition("short", "INVALIDATED", bar, known_ms, "RESISTANCE_RECLAIMED")
            elif elapsed > cfg.breakdown_bars:
                self.transition("short", "EXPIRED", bar, known_ms, "BREAKDOWN_DEADLINE")
            elif bar.close < e["L"] - e["b"]:
                e["break_high"] = e["high"]
                self.transition("short", "RETEST", bar, known_ms, "BREAKDOWN_CONFIRMED")
        elif state == "RETEST":
            if bar.high > e["break_high"] + e["b"] or bar.close > e["L"] + e["b"]:
                self.transition("short", "INVALIDATED", bar, known_ms, "STRUCTURE_RECLAIMED")
            elif elapsed > cfg.retest_bars:
                self.transition("short", "EXPIRED", bar, known_ms, "RETEST_DEADLINE")
            elif (e["L"] - e["b"] <= bar.high <= e["L"] + e["b"]
                  and bar.close < e["L"] - e["b"] and bar.close < bar.open
                  and bar.high > bar.low
                  and (bar.close-bar.low)/(bar.high-bar.low) <= D("0.35")):
                output.append(self.candidate("short", bar, known_ms, e["break_high"] + e["b"]))
        if all(e[side] in ("INVALIDATED", "EXPIRED", "CANDIDATE") for side in ("long", "short")):
            self.ready_ms = bar.close_ms + cfg.cooldown_bars * MINUTE
            self.event = None
        return output


def load_logs(paths, *, quarantine_conflicts=False):
    """Reconstruct candle history, not original arrival/live eligibility semantics."""
    candles, counts, quarantined = {}, Counter(), set()
    for path in paths:
        with Path(path).open(encoding="utf-8") as handle:
            for number, line in enumerate(handle, 1):
                if '"kline_history"' not in line and '"closed_analysis"' not in line:
                    continue
                try:
                    row = json.loads(line)
                    if row["source"] != "binance_usdm" or row["schema_version"] != 1:
                        raise ValueError("Unsupported source/schema")
                    value = row["data"] if row["type"] == "kline_history" else row["data"]["candle"]
                    if value["interval"] != "1m":
                        continue
                    bar = Candle(**{key: D(val) if key in ("open", "high", "low", "close", "volume")
                                    else val for key, val in value.items()})
                    key = bar.symbol, bar.open_ms
                    if key in quarantined:
                        counts["quarantined_records"] += 1
                        continue
                    if key in candles and candles[key] != bar:
                        if quarantine_conflicts:
                            quarantined.add(key)
                            del candles[key]
                            counts["conflicting_keys_removed"] += 1
                            continue
                        raise ValueError("Conflicting historical candle")
                    counts["duplicates" if key in candles else "unique"] += 1
                    candles[key] = bar
                except (ValueError, KeyError, TypeError) as exc:
                    raise ValueError(f"{path}:{number}: {exc}") from exc
    groups = {}
    for bar in sorted(candles.values(), key=lambda item: (item.symbol, item.open_ms)):
        groups.setdefault(bar.symbol, []).append(bar)
    return groups, dict(counts)


def simulate(bars, index, signal, end_ms, *, fee=D("0.0005"), slip=D("0.001"),
             delay_bars=1, hold=30):
    """Fixed 1 USDT price risk, <=100 USDT notional; conservative OHLC fills."""
    if fee < 0 or slip < 0 or not 0 <= slip < 1 or delay_bars < 0 or hold < 1:
        raise ValueError("Invalid execution parameters")
    first = index + 1 + delay_bars
    last = first + hold - 1
    if last >= len(bars) or bars[last].close_ms > end_ms:
        return None, "INCOMPLETE_HORIZON"
    window = bars[index:last+1]
    if any(b.open_ms != a.close_ms for a, b in zip(window, window[1:])):
        return None, "DATA_GAP"
    if bars[first].open_ms < signal["decision_ms"]:
        return None, "ENTRY_BEFORE_DECISION"
    direction = D(1) if signal["side"] == "long" else D(-1)
    stop = D(signal["stop"])
    if any((bar.low <= stop if direction == 1 else bar.high >= stop)
           for bar in bars[index+1:first]):
        return None, "STOP_BEFORE_ENTRY"
    entry = bars[first].open * (1 + direction * slip)
    trigger = D(signal["trigger"])
    if direction * (entry-trigger) > trigger * D("0.003"):
        return None, "CHASE"
    distance = direction * (entry-stop)
    if not entry*D("0.003") <= distance <= entry*D("0.08"):
        return None, "STOP_DISTANCE"
    target = entry + direction * 2 * distance
    quantity = min(1/distance, 100/entry)
    mae = mfe = D(0)
    for bar in bars[first:last+1]:
        adverse = entry-bar.low if direction == 1 else bar.high-entry
        favorable = bar.high-entry if direction == 1 else entry-bar.low
        mae, mfe = max(mae, adverse/distance), max(mfe, favorable/distance)
        stopped = bar.low <= stop if direction == 1 else bar.high >= stop
        targeted = bar.high >= target if direction == 1 else bar.low <= target
        if stopped:
            exit_price = min(stop, bar.open) if direction == 1 else max(stop, bar.open)
            reason = "stop"  # stop wins ambiguous candles
            break
        if targeted:
            exit_price, reason = target, "target"
            break
    else:
        exit_price, reason = bar.close, "timeout"
    exit_price *= 1-direction*slip
    pnl = quantity * (direction*(exit_price-entry)-fee*(entry+exit_price))
    return {**signal, "entry_ms": bars[first].open_ms, "exit_ms": bar.close_ms,
            "entry": str(entry), "exit": str(exit_price), "target": str(target),
            "quantity": str(quantity), "pnl": str(pnl), "reason": reason,
            "mae_r_bar_envelope": str(mae), "mfe_r_bar_envelope": str(mfe)}, None


def summary(trades):
    pnls = [D(trade["pnl"]) for trade in sorted(trades, key=lambda item: item["exit_ms"])]
    equity = peak = drawdown = D(0)
    for pnl in pnls:
        equity += pnl
        peak = max(peak, equity)
        drawdown = max(drawdown, peak-equity)
    return {"trades": len(pnls), "net_usdt": str(sum(pnls, D(0))),
            "mean_usdt": str(sum(pnls)/len(pnls)) if pnls else None,
            "win_rate": sum(pnl > 0 for pnl in pnls)/len(pnls) if pnls else None,
            "max_drawdown_usdt_independent_symbol_accounts": str(drawdown)}


def study(groups, config=None):
    if not groups:
        raise ValueError("No 1m candles found")
    start = min(bars[0].open_ms for bars in groups.values())
    end = max(bars[-1].close_ms for bars in groups.values())
    boundaries = (start, start+(end-start)*6//10, start+(end-start)*8//10, end)
    signals, audit, coverage = [], [], {}
    indexed = []
    for symbol, bars in sorted(groups.items()):
        engine, gaps = Lifecycle(config), 0
        for i, bar in enumerate(bars):
            try:
                found = engine.consume(bar, bar.close_ms)
            except CandleGap:
                gaps += 1
                found = []
                if bar.volume > 0:
                    engine.consume(bar, bar.close_ms)
            for signal in found:
                signal["event_start_ms"] = next(item["bar_close_ms"] for item in reversed(engine.audit)
                                                if item["event_id"] == signal["event_id"]
                                                and item["to"] == "DETECTED")
                signals.append(signal)
                indexed.append((bars, i, signal))
        audit.extend(engine.audit)
        coverage[symbol] = {"candles": len(bars), "gaps_or_invalid": gaps,
                            "start_ms": bars[0].open_ms, "end_ms": bars[-1].close_ms}
    results = {}
    for multiplier in (1, 2):
        for side in ("long", "short"):
            for period, left, right in zip(("development", "validation", "test"), boundaries, boundaries[1:]):
                trades, rejected, busy = [], Counter(), {}
                for bars, i, signal in sorted(indexed, key=lambda item: (item[2]["decision_ms"], item[2]["symbol"])):
                    if signal["side"] != side or not left <= signal["decision_ms"] < right:
                        continue
                    if signal["event_start_ms"] < left:
                        rejected["SPLIT_CROSSING_EVENT"] += 1
                        continue
                    symbol = signal["symbol"]
                    if signal["decision_ms"] <= busy.get(symbol, -1):
                        rejected["OCCUPIED"] += 1
                        continue
                    trade, reason = simulate(bars, i, signal, right,
                                             fee=D("0.0005")*multiplier, slip=D("0.001")*multiplier)
                    if trade:
                        trades.append(trade)
                        busy[symbol] = trade["exit_ms"]
                    else:
                        rejected[reason] += 1
                results[f"{side}/{period}/cost_{multiplier}x"] = {
                    **summary(trades), "rejected": dict(rejected), "ledger": trades}
    return {"profile": PROFILE, "config": asdict(config or Config()), "boundaries_ms": boundaries,
            "status": "INSUFFICIENT_EVIDENCE", "coverage": coverage,
            "signals": signals, "audit": audit, "results": results,
            "limitations": ["Retrospective candle reconstruction, not live arrival replay",
                            "Observed watcher universe only; not an as-of all-market top ranking",
                            "No quotes, actual tick rounding, funding, liquidation or partial fills",
                            "Close*base-volume is only a quote-turnover proxy",
                            "One extra 1m entry delay; 30m complete horizon required",
                            "Independent symbol/side research accounts; not portfolio performance",
                            "MAE/MFE include full exit candle, whose intrabar order is unknown",
                            "No parameter tuning; chronological 60/20/20, crossing horizons purged",
                            "No statistical confidence or forward-paper qualification"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--quarantine-conflicts", action="store_true",
                        help="Remove all versions of conflicting bars; gaps reset warmup")
    args = parser.parse_args()
    if args.output.resolve() in {path.resolve() for path in args.input}:
        parser.error("Output must not overwrite input")
    groups, counts = load_logs(args.input, quarantine_conflicts=args.quarantine_conflicts)
    report = study(groups)
    report["input_counts"] = counts
    report["quarantine_conflicts"] = args.quarantine_conflicts
    report["inputs"] = [str(path.resolve()) for path in args.input]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, default=str, indent=2), encoding="utf-8")
    print(json.dumps({"status": report["status"], "symbols": len(groups),
                      "signals": len(report["signals"]), "results": {
                          key: {k: v for k, v in value.items() if k != "ledger"}
                          for key, value in report["results"].items()}}, indent=2))


if __name__ == "__main__":
    main()