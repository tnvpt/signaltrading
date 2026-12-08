"""Offline session-VWAP hypotheses, not a copy of an unavailable Pine script."""

import argparse
from collections import Counter, deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json
from pathlib import Path

from .candles import Candle, CandleGap, rest_candle


MINUTE = 60_000
DAY = 1_440 * MINUTE
PROFILE = "session-vwap-exploratory-1"
VARIANTS = (("range", "vwap"), ("range", "opposite2"),
            ("range", "fixed2r"), ("trend", "fixed2r"))


@dataclass(frozen=True)
class Config:
    volume_lookback: int = 20
    volume_multiple: D = D("1.2")
    cooldown_bars: int = 10
    efficiency_lookback: int = 12
    slope_lookback: int = 6
    range_efficiency: D = D(".30")
    trend_efficiency: D = D(".40")
    slope_atr: D = D(".20")
    fee: D = D(".0005")
    slippage: D = D(".001")
    hold_minutes: int = 60
    delay_minutes: int = 1
    risk_usdt: D = D("10")
    notional_cap: D = D("1000")

    def __post_init__(self):
        for name in ("volume_lookback", "cooldown_bars", "efficiency_lookback",
                     "slope_lookback", "hold_minutes"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 1:
                raise ValueError("Lookbacks and horizons must be positive integers")
        if type(self.delay_minutes) is not int or self.delay_minutes < 0:
            raise ValueError("Delay must be a nonnegative integer")
        for name in ("volume_multiple", "slope_atr", "risk_usdt", "notional_cap"):
            value = getattr(self, name)
            if not isinstance(value, D) or not value.is_finite() or value <= 0:
                raise ValueError("Thresholds must be finite positive Decimals")
        if any(not isinstance(v, D) or not v.is_finite()
               for v in (self.range_efficiency, self.trend_efficiency)):
            raise ValueError("Efficiency thresholds must be finite Decimals")
        if not D(0) <= self.range_efficiency < self.trend_efficiency <= D(1):
            raise ValueError("Efficiency thresholds must be ordered in [0, 1]")
        if any(not isinstance(v, D) or not v.is_finite() or not D(0) <= v < D(1)
               for v in (self.fee, self.slippage)):
            raise ValueError("Costs must be finite Decimal fractions in [0, 1)")


class SessionVWAP:
    """Weighted Welford variance of closed-bar HLC3, reset at 00:00 UTC."""

    def __init__(self):
        self.day = self.previous = None
        self.complete = False
        self.weight = self.mean = self.m2 = D(0)

    def update(self, bar):
        day = bar.open_ms // DAY
        contiguous = self.previous is None or bar.open_ms == self.previous
        if day != self.day or not contiguous:
            self.day = day
            self.complete = bar.open_ms % DAY == 0
            self.weight = self.mean = self.m2 = D(0)
        self.previous = bar.close_ms
        if bar.volume <= 0:
            self.complete = False
            return None
        price = (bar.high + bar.low + bar.close) / 3
        weight = self.weight + bar.volume
        delta = price - self.mean
        mean = self.mean + delta * bar.volume / weight
        self.m2 += bar.volume * delta * (price - mean)
        self.weight, self.mean = weight, mean
        sigma = max(D(0), self.m2 / weight).sqrt()
        return {"vwap": mean, "sigma": sigma, "complete_anchor": self.complete,
                "session": day}


def aggregate_minutes(minutes):
    """Validate one series; emit only complete UTC-aligned 5m bars."""
    output, group = [], []
    previous = None
    for bar in minutes:
        if bar.interval != "1m" or bar.volume <= 0:
            raise CandleGap("Expected positive-volume 1m candles")
        if previous and (bar.symbol != previous.symbol or bar.open_ms != previous.close_ms):
            raise CandleGap("Mixed symbols, duplicates or missing minutes")
        previous = bar
        if bar.open_ms % (5 * MINUTE) == 0:
            group = []
        group.append(bar)
        if len(group) == 5 and group[0].open_ms % (5 * MINUTE) == 0:
            output.append(Candle(bar.symbol, "5m", group[0].open_ms, bar.close_ms,
                                 group[0].open, max(b.high for b in group),
                                 min(b.low for b in group), bar.close,
                                 sum(b.volume for b in group)))
            group = []
    return output


def features(bars, config=None):
    cfg, anchor = config or Config(), SessionVWAP()
    result, tr_seed, atr = [], [], None
    volumes = deque(maxlen=cfg.volume_lookback)
    for i, bar in enumerate(bars):
        if bar.interval != "5m" or (i and (bar.symbol != bars[i-1].symbol
                                          or bar.open_ms != bars[i-1].close_ms)):
            raise CandleGap("Features require one contiguous 5m series")
        value = anchor.update(bar)
        if value is None:
            raise CandleGap("Zero-volume feature bar")
        if i:
            previous = bars[i-1]
            tr = max(bar.high-bar.low, abs(bar.high-previous.close), abs(bar.low-previous.close))
            if atr is None:
                tr_seed.append(tr)
                if len(tr_seed) == 14:
                    atr = sum(tr_seed) / 14
            else:
                atr = (13*atr+tr)/14
        value.update(atr=atr, volume_ratio=bar.volume/(sum(volumes)/len(volumes))
                     if len(volumes) == cfg.volume_lookback and sum(volumes) > 0 else None,
                     regime="UNKNOWN", slope=None, efficiency=None)
        volumes.append(bar.volume)  # current bar is NOT in its own baseline
        n, k = cfg.efficiency_lookback, cfg.slope_lookback
        if i >= max(n, k) and atr and value["complete_anchor"]:
            earlier = result[i-k]
            path = sum(abs(bars[j].close-bars[j-1].close) for j in range(i-n+1, i+1))
            er = abs(bar.close-bars[i-n].close)/path if path else D(0)
            if earlier["session"] == value["session"]:
                slope = (value["vwap"]-earlier["vwap"])/atr
                value.update(slope=slope, efficiency=er)
                if er <= cfg.range_efficiency and abs(slope) <= cfg.slope_atr:
                    value["regime"] = "RANGE"
                elif er >= cfg.trend_efficiency:
                    if slope >= cfg.slope_atr and bar.close > value["vwap"]:
                        value["regime"] = "UP"
                    elif slope <= -cfg.slope_atr and bar.close < value["vwap"]:
                        value["regime"] = "DOWN"
        result.append(value)
    return result


def setup(bars, values, i, config=None):
    """All levels and regime available at this close; no future-bar pivots."""
    cfg = config or Config()
    if i < 1:
        return None
    bar, prev, now, old = bars[i], bars[i-1], values[i], values[i-1]
    ratio, atr = now["volume_ratio"], now["atr"]
    if (not atr or ratio is None or ratio <= cfg.volume_multiple
            or not old["complete_anchor"] or old["session"] != now["session"]
            or not now["complete_anchor"] or old["sigma"] <= 0):
        return None
    direction = 0
    if now["regime"] == "RANGE":
        lower, upper = old["vwap"]-2*old["sigma"], old["vwap"]+2*old["sigma"]
        if prev.close < lower < bar.close < now["vwap"] and bar.close > bar.open:
            direction = 1
            stop = min(prev.low, bar.low, old["vwap"]-3*old["sigma"])-D(".1")*atr
        elif prev.close > upper > bar.close > now["vwap"] and bar.close < bar.open:
            direction = -1
            stop = max(prev.high, bar.high, old["vwap"]+3*old["sigma"])+D(".1")*atr
        hypothesis = "range"
    elif now["regime"] in ("UP", "DOWN"):
        d = 1 if now["regime"] == "UP" else -1
        extreme = bar.low if d == 1 else bar.high
        touch = d*(extreme-old["vwap"])
        if (d*(prev.close-old["vwap"]) > 0 and -D(".5")*atr <= touch <= D(".15")*atr
                and d*(bar.close-old["vwap"]) > D(".1")*atr
                and d*(bar.close-bar.open) > 0):
            direction = d
            stop = (min(prev.low, bar.low)-D(".2")*atr if d == 1
                    else max(prev.high, bar.high)+D(".2")*atr)
        hypothesis = "trend"
    if not direction or stop <= 0:
        return None
    return {"profile": PROFILE, "symbol": bar.symbol, "hypothesis": hypothesis,
            "direction": direction, "side": "long" if direction == 1 else "short",
            "decision_ms": bar.close_ms, "trigger": bar.close, "stop": stop,
            "vwap": now["vwap"], "sigma": now["sigma"], "volume_ratio": ratio,
            "regime": now["regime"], "execution_eligible": False}


def candidates(bars, values, config=None):
    cfg, last, output = config or Config(), {}, []
    for i in range(len(bars)):
        signal = setup(bars, values, i, cfg)
        if signal and i-last.get(signal["hypothesis"], -cfg.cooldown_bars) >= cfg.cooldown_bars:
            output.append(signal)
            last[signal["hypothesis"]] = i
    return output


def round_level(value, tick, upward):
    return (value/tick).to_integral_value(rounding=ROUND_CEILING if upward else ROUND_FLOOR)*tick


def simulate(minutes, index, signal, exit_mode, tick, funding, end_ms, config=None, cost=1):
    cfg = config or Config()
    if exit_mode not in ("vwap", "opposite2", "fixed2r") or cost not in (1, 2):
        raise ValueError("Unknown exit or cost scenario")
    if not isinstance(tick, D) or not tick.is_finite() or tick <= 0:
        raise ValueError("Explicit positive tick assumption required")
    if not 0 <= index < len(minutes) or minutes[index].close_ms != signal["decision_ms"]:
        raise ValueError("Signal must match the closed decision minute")
    first = index+1+cfg.delay_minutes
    last = first+cfg.hold_minutes-1
    session_end = (signal["decision_ms"]-1)//DAY*DAY+DAY
    if last >= len(minutes) or minutes[last].close_ms > min(end_ms, session_end):
        return None, "INCOMPLETE_OR_CROSS_SESSION_HORIZON"
    window = minutes[index:last+1]
    if any(b.symbol != window[0].symbol or b.interval != "1m" or b.volume <= 0 for b in window):
        return None, "DATA_INVALID"
    if any(a.close_ms != b.open_ms for a, b in zip(window, window[1:])):
        return None, "DATA_GAP"
    d, fee, slip = signal["direction"], cfg.fee*cost, cfg.slippage*cost
    if d not in (-1, 1) or slip >= 1 or fee >= 1:
        raise ValueError("Invalid direction or stressed costs")
    stop = round_level(signal["stop"], tick, d == -1)
    intended = signal["trigger"]*(1+d*slip)
    if d*(intended-stop) <= 0:
        return None, "INVALID_STOP"
    target = (signal["vwap"] if exit_mode == "vwap" else
              signal["vwap"]+d*2*signal["sigma"] if exit_mode == "opposite2" else
              intended+d*2*abs(intended-stop))
    target = round_level(target, tick, d == -1)
    if target <= 0:
        return None, "INVALID_TARGET"
    for waiting in minutes[index+1:first]:
        if d*((waiting.low if d == 1 else waiting.high)-stop) <= 0:
            return None, "STOP_BEFORE_ENTRY"
        if d*((waiting.high if d == 1 else waiting.low)-target) >= 0:
            return None, "TARGET_BEFORE_ENTRY"
    entry = minutes[first].open*(1+d*slip)
    distance = d*(entry-stop)
    if distance <= 0 or d*(target-entry) <= 0:
        return None, "INVALID_LEVELS_AT_ENTRY"
    if d*(entry-signal["trigger"]) > D(".003")*signal["trigger"]:
        return None, "CHASE"
    stop_fill = stop*(1-d*slip)
    loss = d*(entry-stop_fill)+fee*(entry+stop_fill)
    target_fill = target*(1-d*slip)
    reward = d*(target_fill-entry)-fee*(entry+target_fill)
    modeled_cost = abs(entry-minutes[first].open)+abs(stop_fill-stop)+fee*(entry+stop_fill)
    if modeled_cost > D(".25")*distance:
        return None, "COST_GATE"
    if reward/loss < D("1.5"):
        return None, "NET_RR_GATE"
    quantity = min(cfg.risk_usdt/loss, cfg.notional_cap/entry)
    mae = mfe = D(0)
    for bar in minutes[first:last+1]:
        mae = max(mae, (entry-bar.low if d == 1 else bar.high-entry)/distance)
        mfe = max(mfe, (bar.high-entry if d == 1 else entry-bar.low)/distance)
        stopped = bar.low <= stop if d == 1 else bar.high >= stop
        targeted = bar.high >= target if d == 1 else bar.low <= target
        if stopped:
            raw, reason = (min(stop, bar.open) if d == 1 else max(stop, bar.open)), "stop"
            break
        if targeted:
            raw, reason = target, "target"
            break
    else:
        raw, reason = bar.close, "timeout"
    exit_price = raw*(1-d*slip)
    funding_unit = D(0)
    for row in funding:
        when = row["fundingTime"]
        if minutes[first].open_ms <= when < bar.close_ms:
            value = -d*D(row["fundingRate"])*D(row["markPrice"])
            # Intrabar exit time unknown: debit but do not credit exit-candle funding.
            funding_unit += value if when < bar.open_ms or reason == "timeout" else min(D(0), value)
    fees = fee*(entry+exit_price)
    price_unit = d*(exit_price-entry)
    net_unit = price_unit-fees+funding_unit
    return {**signal, "exit_mode": exit_mode, "cost_multiplier": cost,
            "entry_ms": minutes[first].open_ms, "exit_ms": bar.close_ms,
            "entry": entry, "exit": exit_price, "stop": stop, "target": target,
            "quantity": quantity, "modeled_stop_risk_usdt": quantity*loss,
            "pnl_usdt": quantity*net_unit, "net_r": net_unit/loss,
            "price_pnl_after_slippage_usdt": quantity*price_unit,
            "fees_usdt": quantity*fees, "funding_usdt": quantity*funding_unit,
            "mae_price_r_envelope": mae, "mfe_price_r_envelope": mfe,
            "reason": reason}, None


def metrics(trades):
    ordered = sorted(trades, key=lambda t: (t["exit_ms"], t["symbol"]))
    values = [t["pnl_usdt"] for t in ordered]
    gains, losses = sum((v for v in values if v > 0), D(0)), -sum((v for v in values if v < 0), D(0))
    equity = peak = drawdown = D(0)
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak-equity)
    return {"trades": len(trades), "wins": sum(v > 0 for v in values),
            "win_rate_pct": D(100)*sum(v > 0 for v in values)/len(values) if values else None,
            "pnl_usdt": sum(values, D(0)),
            "mean_usdt": sum(values, D(0))/len(values) if values else None,
            "mean_net_r": sum((t["net_r"] for t in trades), D(0))/len(trades) if trades else None,
            "profit_factor": gains/losses if losses else None,
            "closed_pnl_drawdown_usdt_not_portfolio": drawdown,
            "active_utc_days": len({t["entry_ms"]//DAY for t in trades}),
            "price_pnl_after_slippage_usdt": sum((t["price_pnl_after_slippage_usdt"] for t in trades), D(0)),
            "fees_usdt": sum((t["fees_usdt"] for t in trades), D(0)),
            "funding_usdt": sum((t["funding_usdt"] for t in trades), D(0)),
            "exits": dict(Counter(t["reason"] for t in trades))}


def stable_json(path, manifest):
    path = Path(path).resolve()
    before = path.stat()
    raw = path.read_bytes()
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError(f"Input changed while reading: {path}")
    info = {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "mtime_ns": after.st_mtime_ns}
    if str(path) in manifest and manifest[str(path)] != info:
        raise ValueError(f"Previously read input changed: {path}")
    manifest[str(path)] = info
    return json.loads(raw)


def cached_rows(path, params, cache, manifest):
    key = hashlib.sha256(json.dumps([path, params], sort_keys=True).encode()).hexdigest()
    return stable_json(Path(cache)/(key+".json"), manifest)


def load_source(source, cache, manifest):
    """Use existing weekly-cache keys without imports/network fallback/mocking."""
    previous = stable_json(source, manifest)
    coverage = previous["coverage"]
    if len(coverage) != 1:
        raise ValueError("Expected one symbol in source coverage")
    symbol = next(iter(coverage))
    start, end = previous["start_ms"], previous["end_ms"]
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise ValueError("Invalid source bounds")
    if end > int(datetime.now(timezone.utc).timestamp()*1000):
        raise ValueError("Future data is not allowed")
    cursor, rows = start-120*MINUTE, []
    while cursor < end:
        batch = cached_rows("/fapi/v1/klines", {"symbol": symbol, "interval": "1m",
                            "startTime": cursor, "endTime": end-1, "limit": 1000}, cache, manifest)
        if not batch or int(batch[0][0]) != cursor or int(batch[-1][0]) < cursor:
            raise CandleGap(f"Incomplete/nonadvancing cache for {symbol}")
        rows.extend(batch)
        cursor = int(batch[-1][0])+MINUTE
    if cursor != end:
        raise CandleGap("Cache exceeds requested interval")
    minutes = [rest_candle(symbol, "1m", row) for row in rows]
    funding = cached_rows("/fapi/v1/fundingRate", {"symbol": symbol, "startTime": start,
                          "endTime": end-1, "limit": 1000}, cache, manifest)
    if len(funding) >= 1000:
        raise ValueError("Funding may be truncated; paginate before using this source")
    seen = set()
    for row in funding:
        when = row["fundingTime"]
        rate, mark = D(row["fundingRate"]), D(row["markPrice"])
        if (type(when) is not int or not start <= when < end or when in seen
                or row.get("symbol") != symbol or not rate.is_finite()
                or not mark.is_finite() or mark <= 0):
            raise ValueError("Invalid/duplicate funding observation")
        seen.add(when)
    return symbol, start, end, minutes, funding


def study(minutes, funding, start, end, tick, config=None):
    cfg = config or Config()
    bars = aggregate_minutes(minutes)
    values = features(bars, cfg)
    signals = [s for s in candidates(bars, values, cfg) if start <= s["decision_ms"] < end]
    # Split by UTC days, not bar count. Previously inspected data is NOT an untouched test.
    days = list(range((start+DAY-1)//DAY*DAY, end//DAY*DAY, DAY))
    if len(days) < 5:
        raise ValueError("At least five complete UTC sessions required")
    boundaries = (start, days[len(days)*3//5], days[len(days)*4//5], end)
    periods = ("development_seen", "validation_seen", "test_seen_not_untouched")
    indices = {bar.close_ms: i for i, bar in enumerate(minutes)}
    results = {}
    for period, left, right in zip(periods, boundaries, boundaries[1:]):
        for hypothesis, exit_mode in VARIANTS:
            for cost in (1, 2):
                key = f"{period}/{hypothesis}/{exit_mode}/cost_{cost}x"
                trades, rejected, busy = [], Counter(), -1
                for signal in signals:
                    if signal["hypothesis"] != hypothesis or not left <= signal["decision_ms"] < right:
                        continue
                    if signal["decision_ms"] <= busy:
                        rejected["OCCUPIED"] += 1
                        continue
                    trade, reason = simulate(minutes, indices[signal["decision_ms"]], signal,
                                             exit_mode, tick, funding, right, cfg, cost)
                    if reason:
                        rejected[reason] += 1
                    else:
                        trades.append(trade)
                        busy = trade["exit_ms"]
                results[key] = {"metrics": metrics(trades), "rejected": dict(rejected),
                                "by_side": {side: metrics([t for t in trades if t["side"] == side])
                                            for side in ("long", "short")}, "ledger": trades}
    return {"start_ms": start, "end_ms": end, "split_boundaries_ms": boundaries,
            "tick_assumption": tick,
            "minute_bars": len(minutes), "five_minute_bars": len(bars),
            "complete_anchor_bars": sum(v["complete_anchor"] for v in values),
            "regime_counts": dict(Counter(v["regime"] for v in values)),
            "candidate_counts": dict(Counter(s["hypothesis"] for s in signals)),
            "results": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", nargs="+", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--ticks", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    manifest = {}
    ticks = stable_json(args.ticks, manifest)
    results = {}
    for source in args.source:
        symbol, start, end, minutes, funding = load_source(source, args.cache, manifest)
        if symbol in results:
            raise ValueError("Duplicate symbol sources are not independent accounts")
        if args.output.resolve() in {Path(p).resolve() for p in manifest}:
            raise ValueError("Output cannot overwrite an input")
        results[symbol] = study(minutes, funding, start, end, D(ticks[symbol]))
        print(symbol, results[symbol]["candidate_counts"], flush=True)
    for path, info in manifest.items():
        stat = Path(path).stat()
        if (stat.st_size, stat.st_mtime_ns) != (info["bytes"], info["mtime_ns"]):
            raise ValueError(f"Input changed during experiment: {path}")
    combined = {}
    for key in next(iter(results.values()))["results"]:
        trades = [t for result in results.values() for t in result["results"][key]["ledger"]]
        combined[key] = {"metrics": metrics(trades),
                         "by_side": {side: metrics([t for t in trades if t["side"] == side])
                                     for side in ("long", "short")}}
    report = {"profile": PROFILE, "status": "INSUFFICIENT_EVIDENCE", "execution_eligible": False,
              "created_utc": datetime.now(timezone.utc).isoformat(), "config": asdict(Config()),
              "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "scope": "Previously used local development data; no parameter selection or untouched-test claim",
              "limitations": ["Independent fixed-budget symbol accounts, not capital-constrained portfolio returns",
                              "OHLC HLC3/volume proxy, not exact trade VWAP or verified Pine parity",
                              "No quotes, depth, partial fills, arrival replay or actual notification latency",
                              "Tick assumptions, no historical lot/min-notional or liquidation certification",
                              "Funding not reserved in risk; exit-candle debits only for unknown intrabar exits",
                              "Stops/targets frozen at decision; no moving VWAP exit in this version",
                              "One-minute extra entry wait, not a claim of second-level latency",
                              "Full horizon must fit session/split; late-session entries are excluded",
                              "MAE/MFE include entire exit bar; closed PnL drawdown is not marked equity",
                              "Short, previously selected universe; no statistical profitability conclusion"],
              "input_manifest": manifest, "symbols": results, "combined": combined}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    for key, row in combined.items():
        m = row["metrics"]
        print(key, "trades=", m["trades"], "net=", round(m["pnl_usdt"], 4),
              "PF=", round(m["profit_factor"], 3) if m["profit_factor"] is not None else None)


if __name__ == "__main__":
    main()