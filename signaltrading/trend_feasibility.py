"""Offline development-only OHLC experiment, not reviewed execution simulation."""

import argparse
from decimal import Decimal as D, ROUND_FLOOR, ROUND_CEILING
import json
from pathlib import Path
from unittest.mock import patch

from .candles import CandleGap, rest_candle
from .trend_pullback import TrendPullback, MINUTE
from .weekly_backtest import get_rows, cached


def simulate(bars, index, signal, tick, fee=D(".0005"), slip=D(".001"), *, exploratory=False, hold=60):
    first, last = index+2, index+1+hold
    if last >= len(bars):
        return None, "INCOMPLETE_HORIZON"
    if any(a.close_ms != b.open_ms for a, b in zip(bars[index:last], bars[index+1:last+1])):
        return None, "DATA_GAP"
    d = signal["direction"]
    atr, buffer = D(signal["atr"]), D(signal["buffer"])
    stop = D(signal["stop"])
    stop = (stop/tick).to_integral_value(rounding=ROUND_FLOOR if d == 1 else ROUND_CEILING)*tick
    waiting = bars[index+1]
    if d*((waiting.low if d == 1 else waiting.high)-stop) <= 0:
        return None, "STOP_BEFORE_ENTRY"
    entry = bars[first].open*(1+d*slip)
    distance = d*(entry-stop)
    drift = max(D(".5")*atr, D(".003")*D(signal["trigger"])) if exploratory else min(D(".1")*atr, D(".001")*D(signal["trigger"]))
    if d*(entry-D(signal["trigger"])) > drift:
        return None, "DRIFT"
    if not D(".25")*atr <= distance <= (4 if exploratory else 2)*atr:
        return None, "STOP_DISTANCE"
    target = entry+d*2*distance
    target = (target/tick).to_integral_value(rounding=ROUND_FLOOR if d == 1 else ROUND_CEILING)*tick
    obstacles = [D(p) for p in signal["obstacles"] if d*(D(p)-entry)>0]
    if obstacles and d*(target-(min(obstacles) if d == 1 else max(obstacles))) > -buffer:
        return None, "ROOM"
    stop_fill = stop*(1-d*slip)
    loss = d*(entry-stop_fill)+fee*(entry+stop_fill)
    cost = entry*slip+abs(stop_fill-stop)+fee*(entry+stop_fill)
    reward = d*(target*(1-d*slip)-entry)-fee*(entry+target*(1-d*slip))
    if cost > D(".5" if exploratory else ".25")*distance or reward/loss < D("1" if exploratory else "1.5"):
        return None, "COST_OR_RR"
    for bar in bars[first:last+1]:
        stopped = bar.low <= stop if d == 1 else bar.high >= stop
        targeted = bar.high >= target if d == 1 else bar.low <= target
        if stopped:
            raw = min(stop, bar.open) if d == 1 else max(stop, bar.open)
            reason = "stop"
            break
        if targeted:
            raw, reason = target, "target"
            break
    else:
        raw, reason = bar.close, "timeout"
    exit_price = raw*(1-d*slip)
    net = d*(exit_price-entry)-fee*(entry+exit_price)
    return {**signal, "entry_ms": bars[first].open_ms, "exit_ms": bar.close_ms,
            "entry": str(entry), "exit": str(exit_price), "target": str(target),
            "rounded_stop": str(stop), "raw_entry_open": str(bars[first].open), "raw_exit": str(raw),
            "fees_per_unit": str(fee*(entry+exit_price)),
            "gross_after_slippage_per_unit": str(d*(exit_price-entry)),
            "slippage_drag_per_unit": str(d*(entry-bars[first].open)+d*(raw-exit_price)),
            "net_r": str(net/loss), "net_per_unit": str(net), "loss_per_unit": str(loss),
            "reason": reason}, None


def run(source, cache, tick, *, variant="structure"):
    previous = json.loads(source.read_text())
    symbol = next(iter(previous["coverage"]))
    start, end = previous["start_ms"], previous["end_ms"]
    with patch("signaltrading.weekly_backtest.request_json", side_effect=RuntimeError("OFFLINE_CACHE_MISS")):
        rows = get_rows(symbol, "1m", start-120*MINUTE, end, cache)
        funding = cached("/fapi/v1/fundingRate", {"symbol": symbol, "startTime": start,
                                                "endTime": end-1, "limit": 1000}, cache)
    bars = [rest_candle(symbol, "1m", row) for row in rows]
    from .ema_pullback import EMAPullback
    from .pattern123 import Pattern123
    engine = (Pattern123(tick, "retest" if variant == "123-retest" else "break")
              if variant.startswith("123-") else EMAPullback(tick) if variant == "ema" else TrendPullback(tick))
    candidates, indexed = [], []
    for i, bar in enumerate(bars):
        try:
            signal = engine.consume(bar)
        except CandleGap:
            if bar.volume > 0:
                engine.consume(bar)
            continue
        if signal and signal["detection_ms"] >= start:
            candidates.append(signal)
            indexed.append((i, signal))
    results = {}
    for multiplier in (1, 2):
        equity, busy, trades, rejected = D("10000000"), -1, [], {}
        for i, signal in indexed:
            if signal["decision_ms"] <= busy:
                reason, trade = "OCCUPIED", None
            else:
                trade, reason = simulate(bars, i, signal, tick,
                                         fee=D(".0005")*multiplier, slip=D(".001")*multiplier,
                                         exploratory=variant != "structure",
                                         hold=240 if variant.startswith("123-") else 60)
            if reason:
                rejected[reason] = rejected.get(reason, 0)+1
                continue
            d = signal["direction"]
            entry = D(trade["entry"])
            funding_unit = sum((-d*D(row["fundingRate"])*D(row["markPrice"]) for row in funding
                                if trade["entry_ms"] <= row["fundingTime"] <= trade["exit_ms"]), D(0))
            # VND value per price unit, NOT exchange base quantity: fixed FX cancels here.
            exposure = min(equity*D(".0025")/D(trade["loss_per_unit"]), 2*equity/entry)
            pnl = exposure*(D(trade["net_per_unit"])+funding_unit)
            trade.update(pnl_vnd=str(pnl), funding_vnd=str(exposure*funding_unit),
                         modeled_exposure=str(exposure))
            equity += pnl
            busy = trade["exit_ms"]+15*MINUTE
            trades.append(trade)
        results[f"cost_{multiplier}x"] = {"final_vnd": str(equity), "net_vnd": str(equity-10000000),
                                         "trades": len(trades), "wins": sum(D(t["pnl_vnd"])>0 for t in trades),
                                         "rejected": rejected, "ledger": trades}
    return {"symbol": symbol, "variant": variant, "tick_assumption": str(tick), "source": str(source),
            "funnel": dict(engine.funnel), "audit": engine.audit, "candidates": candidates,
            "results": results, "status": "G0_NEEDS_REVISION_OHLC_FEASIBILITY_ONLY",
            "execution_eligible": False,
            "holding_minutes": 240 if variant.startswith("123-") else 60,
            "experiment_scope": "Previously seen development data; no untouched-test claim",
            "limitations": ["Instant bar finalization, no arrival/LAST/depth replay; no G1/G2/G3 PASS",
                            "Seven previously seen days; 1h/15m model requires ~50h in-window warmup" if variant.startswith("123-") else "Only seven previously seen days; warmup varies by detector",
                            "No 3s latency approximation claim: next open plus extra 1m wait",
                            "No lot/min-notional, daily marked latch, margin/liquidation or capacity certification",
                            "Ticks explicit assumptions, not historical metadata; funding not reserved in sizing",
                            "Net R excludes funding; ledger PnL includes funding; not spec-compliant R metric",
                            "Independent serial accounts, not portfolio; no marked-equity drawdown",
                            "Fixed FX assumption, VND is normalized paper value, not realizable FX profit"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, nargs="+", required=True)
    parser.add_argument("--ticks", type=Path, required=True, help="JSON file mapping symbols to explicit tick assumptions")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--variant", choices=("structure", "ema", "123-break", "123-retest"), default="structure")
    args = parser.parse_args()
    if args.output.resolve() in {p.resolve() for p in args.source}:
        parser.error("Output cannot overwrite source")
    ticks = json.loads(args.ticks.read_text())
    results = []
    for source in args.source:
        symbol = next(iter(json.loads(source.read_text())["coverage"]))
        results.append(run(source, Path("data/binance-weekly-cache"), D(ticks[symbol]), variant=args.variant))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    for result in results:
        print(result["symbol"], result["funnel"],
              {k: {a: b for a, b in v.items() if a != "ledger"} for k, v in result["results"].items()})


if __name__ == "__main__":
    main()