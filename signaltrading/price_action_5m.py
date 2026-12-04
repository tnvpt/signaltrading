"""5m price action backtest on as-of daily universes of Binance USDT-M perpetuals.

Universes are chosen each UTC day D from the completed day D-1 only:
* ``top_volume``  - TOP_VOLUME_N symbols by quote volume;
* ``top_gainers`` - TOP_GAINERS_N symbols by % change with quote volume >= GAINER_MIN_QV.
Signals (from ``price_action``) are taken only when the decision bar is inside day D.
Each symbol-day is replayed on 5m bars from D-3d (warm-up, 1h context) to D+1d (exits).

Variants: strategy x exit mode (fixed / partial / trail) x 1h-structure filter.
The cost gate from docs/RISK_POLICY.md (round-trip fees+slippage <= 25% of the
stop distance, judged at decision time) is on, with an ungated reference row.
Accounts: risk-based sizing (leverage is the output) and fixed-margin leverage
profiles with an approximate isolated liquidation check. Research only.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics

from .price_action import (Bar, Costs, Structure, bars_from_rows, breakout_signals, cached, reversal_signals,
                           simulate, trend_signals, wilder_atr)
from .watch import active_perpetuals, request_json

DAY = 86_400_000
M5 = 300_000
H1 = 3_600_000
CHUNK_BARS = 1000
CHUNK_MS = CHUNK_BARS * M5
WARMUP_DAYS = 3
TOP_VOLUME_N = 10
TOP_GAINERS_N = 5
GAINER_MIN_QV = 50_000_000.0
COST_GATE = 0.25
STRATEGIES = ("trend", "reversal", "breakout", "retest")
EXITS = ("fixed", "partial", "trail")


def daily_rows(symbol, start, end, cache):
    return cached("/fapi/v1/klines", {"symbol": symbol, "interval": "1d", "startTime": start,
                                      "endTime": end - 1, "limit": 500}, cache, 0.25)


def select_universes(daily, start, end):
    """{day_ms: {"top_volume": [...], "top_gainers": [...]}} using day D-1 candles only."""
    by_day = {}
    for symbol, rows in daily.items():
        for r in rows:
            open_, close, qv = float(r[1]), float(r[4]), float(r[7])
            if open_ > 0:
                by_day.setdefault(int(r[0]), []).append((symbol, close / open_ - 1, qv))
    out = {}
    for day in range(start, end, DAY):
        prev = by_day.get(day - DAY, [])
        volume = [s for s, _, _ in sorted(prev, key=lambda x: -x[2])[:TOP_VOLUME_N]]
        gainers = [s for s, _, _ in sorted((x for x in prev if x[2] >= GAINER_MIN_QV),
                                             key=lambda x: -x[1])[:TOP_GAINERS_N]]
        out[day] = {"top_volume": volume, "top_gainers": gainers}
    return out


def chunk(symbol, index, cache):
    start = index * CHUNK_MS
    return cached("/fapi/v1/klines", {"symbol": symbol, "interval": "5m", "startTime": start,
                                      "endTime": start + CHUNK_MS - 1, "limit": CHUNK_BARS}, cache, 0.3)


def window_bars(symbol, day, cache):
    """Contiguous closed 5m bars over [day - WARMUP_DAYS, day + 1d + 1d), or None."""
    lo, hi = day - WARMUP_DAYS * DAY, day + 2 * DAY
    rows = []
    for index in range(lo // CHUNK_MS, (hi - 1) // CHUNK_MS + 1):
        rows.extend(r for r in chunk(symbol, index, cache) if lo <= r[0] < hi)
    if len(rows) != (hi - lo) // M5:
        return None                                      # listing, delisting or gap
    return bars_from_rows(rows)


def funding_history(symbol, start, end, cache):
    rows, cursor = [], start
    while cursor < end:
        batch = cached("/fapi/v1/fundingRate", {"symbol": symbol, "startTime": cursor,
                                                "endTime": end - 1, "limit": 1000}, cache, 0.7)
        rows.extend(batch)
        if len(batch) < 1000:
            break
        cursor = batch[-1]["fundingTime"] + 1
    return tuple((int(r["fundingTime"]), float(r["fundingRate"])) for r in rows)


def hourly_trend(bars):
    """Per 5m index: 1h structure direction from 1h bars closed at that 5m close."""
    hours = []
    for i in range(0, len(bars) - 11, 12):
        group = bars[i:i + 12]
        hours.append(Bar(group[0].open_ms, group[0].open, max(b.high for b in group),
                         min(b.low for b in group), group[-1].close, sum(b.volume for b in group)))
    st, out = Structure(hours), []
    for i in range(len(bars)):
        closed = (i + 1) // 12                           # 1h bars fully closed at this close
        if closed:
            st.advance(closed - 1)
        out.append(st.trend() if closed else 0)
    return out


def signals_for(name, bars, atr):
    if name == "trend":
        return trend_signals(bars, atr)
    if name == "reversal":
        return reversal_signals(bars, atr)
    return breakout_signals(bars, atr, retest=(name == "retest"))


def cost_ok(sig, bars, costs):
    ref = sig.limit if sig.limit is not None else bars[sig.decision_index].close
    stop_pct = abs(ref - sig.stop) / ref
    return stop_pct > 0 and 2 * (costs.taker_fee + costs.slippage) <= COST_GATE * stop_pct


def risk_account(trades, *, equity=10_000.0, risk_fraction=0.005, max_leverage=10.0, max_open=3):
    open_pos, peak, max_dd, levs, taken, skipped = [], equity, 0.0, [], 0, 0
    for t in sorted(trades, key=lambda t: t["entry_ms"]):
        for p in sorted([p for p in open_pos if p[0] <= t["entry_ms"]]):
            equity += p[1]
            open_pos.remove(p)
            peak, max_dd = max(peak, equity), max(max_dd, (peak - equity) / peak)
        if len(open_pos) >= max_open or any(p[2] == t["symbol"] for p in open_pos):
            skipped += 1
            continue
        notional = min(equity * risk_fraction / t["risk_pct"], max_leverage * equity)
        levs.append(notional / equity)
        open_pos.append((t["exit_ms"], t["net_r"] * notional * t["risk_pct"], t["symbol"]))
        taken += 1
    for p in sorted(open_pos):
        equity += p[1]
        peak, max_dd = max(peak, equity), max(max_dd, (peak - equity) / peak)
    return {"taken": taken, "skipped_capacity": skipped, "final_equity": round(equity, 2),
            "return_pct": round(equity / 100 - 100, 2), "max_drawdown_pct": round(100 * max_dd, 2),
            "median_leverage": round(statistics.median(levs), 2) if levs else None,
            "p90_leverage": round(sorted(levs)[int(0.9 * (len(levs) - 1))], 2) if levs else None}


def margin_account(trades, leverage, *, equity=10_000.0, margin_fraction=0.10, mmr=0.01,
                   liq_fee=0.005, max_open=3):
    """Fixed margin per trade; liquidated if the adverse move reaches ~1/L - mmr first."""
    liq_dist = 1 / leverage - mmr
    open_pos, peak, max_dd, liquidations = [], equity, 0.0, 0
    for t in sorted(trades, key=lambda t: t["entry_ms"]):
        for p in sorted([p for p in open_pos if p[0] <= t["entry_ms"]]):
            equity += p[1]
            open_pos.remove(p)
            peak, max_dd = max(peak, equity), max(max_dd, (peak - equity) / peak)
        if equity <= 0:
            break
        if len(open_pos) >= max_open or any(p[2] == t["symbol"] for p in open_pos):
            continue
        margin = equity * margin_fraction
        notional = margin * leverage
        if t["mae_pct"] >= liq_dist:
            pnl, liquidations = -margin - liq_fee * notional, liquidations + 1
        else:
            pnl = t["net_r"] * notional * t["risk_pct"]
        open_pos.append((t["exit_ms"], pnl, t["symbol"]))
    for p in sorted(open_pos):
        equity += p[1]
        peak, max_dd = max(peak, equity), max(max_dd, (peak - equity) / peak)
    return {"leverage": leverage, "final_equity": round(max(equity, 0), 2),
            "max_drawdown_pct": round(100 * min(max_dd, 1), 2), "liquidations": liquidations}


def stats(trades):
    if len(trades) < 2:
        return {"trades": len(trades)}
    net = [t["net_r"] for t in trades]
    mean, sd = statistics.mean(net), statistics.stdev(net)
    losses = -sum(r for r in net if r <= 0)
    return {"trades": len(net), "win_rate_pct": round(100 * sum(r > 0 for r in net) / len(net), 1),
            "avg_net_r": round(mean, 3), "t_stat": round(mean / (sd / len(net) ** 0.5), 2) if sd else None,
            "total_net_r": round(sum(net), 1), "total_gross_r": round(sum(t["gross_r"] for t in trades), 1),
            "avg_fee_r": round(statistics.mean(t["fee_r"] for t in trades), 3),
            "median_stop_pct": round(100 * statistics.median(t["risk_pct"] for t in trades), 3),
            "profit_factor": round(sum(r for r in net if r > 0) / losses, 2) if losses else None}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", default="2026-06-01")
    parser.add_argument("--end", default="2026-12-01")
    parser.add_argument("--split", default="2026-09-01")
    parser.add_argument("--cache", default="data/price_action_5m_cache")
    parser.add_argument("--output", default="data/price-action-5m.json")
    args = parser.parse_args(argv)
    to_ms = lambda s: int(datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    start, end, split = to_ms(args.start), to_ms(args.end), to_ms(args.split)
    cache = Path(args.cache)
    cache.mkdir(parents=True, exist_ok=True)

    symbols = sorted(active_perpetuals(request_json("/fapi/v1/exchangeInfo")))
    print(f"daily candles for {len(symbols)} symbols", flush=True)
    daily = {s: daily_rows(s, start - 2 * DAY, end, cache) for s in symbols}
    selection = select_universes(daily, start, end)
    pairs = sorted({(s, day) for day, u in selection.items() for names in u.values() for s in names})
    print(f"{len(pairs)} symbol-days, {len({s for s, _ in pairs})} symbols", flush=True)

    funding = {}
    trades = []           # one row per (signal, exit mode)
    for n, (symbol, day) in enumerate(pairs):
        if n % 200 == 0:
            print(f"replay {n}/{len(pairs)}", flush=True)
        bars = window_bars(symbol, day, cache)
        if bars is None:
            continue
        if symbol not in funding:
            funding[symbol] = funding_history(symbol, start - WARMUP_DAYS * DAY, end + DAY, cache)
        costs = Costs(funding=funding[symbol])
        atr, htf = wilder_atr(bars), hourly_trend(bars)
        universes = [u for u, names in selection[day].items() if symbol in names]
        for name in STRATEGIES:
            for sig in signals_for(name, bars, atr):
                if not day <= bars[sig.decision_index].open_ms < day + DAY:
                    continue
                gated = cost_ok(sig, bars, costs)
                aligned = htf[sig.decision_index] == sig.direction
                for mode in EXITS:
                    t = simulate(bars, sig, costs, M5, exit_mode=mode, atr=atr)
                    if t is None:
                        continue
                    trades.append({**t, "symbol": symbol, "day": day, "universes": universes,
                                   "exit_mode": mode, "cost_ok": gated, "htf_aligned": aligned,
                                   "decision_ms": bars[sig.decision_index].open_ms})

    def dedupe(rows):
        """One open position per symbol and variant: drop overlapping signals."""
        kept, busy = [], {}
        for t in sorted(rows, key=lambda t: t["decision_ms"]):
            if t["decision_ms"] < busy.get(t["symbol"], -1):
                continue
            kept.append(t)
            busy[t["symbol"]] = t["exit_ms"]
        return kept

    results = []
    for universe in ("top_volume", "top_gainers"):
        for name in STRATEGIES:
            for mode in EXITS:
                for gate, htf_req in ((False, False), (True, False), (True, True)):
                    if htf_req and name == "reversal":
                        continue
                    if not gate and mode != "fixed":
                        continue
                    rows = dedupe([t for t in trades if universe in t["universes"] and t["strategy"] == name
                                   and t["exit_mode"] == mode and (t["cost_ok"] or not gate)
                                   and (t["htf_aligned"] or not htf_req)])
                    row = {"universe": universe, "strategy": name, "exit": mode, "cost_gate": gate,
                           "htf_filter": htf_req, **stats(rows),
                           "in_sample": stats([t for t in rows if t["entry_ms"] < split]),
                           "out_of_sample": stats([t for t in rows if t["entry_ms"] >= split]),
                           "risk_account": risk_account(rows),
                           "margin_accounts": [margin_account(rows, lev) for lev in (5, 10, 20, 50)]}
                    results.append(row)
                    ra = row["risk_account"]
                    print(f"{universe:<11} {name:<8} {mode:<7} gate={int(gate)} htf={int(htf_req)} "
                          f"n={row['trades']:>5} win={row.get('win_rate_pct', '-'):>5} "
                          f"avgR={row.get('avg_net_r', '-'):>7} t={row.get('t_stat', '-'):>6} "
                          f"netR={row.get('total_net_r', '-'):>8} feeR={row.get('avg_fee_r', '-'):>6} "
                          f"stop%={row.get('median_stop_pct', '-'):>6} "
                          f"IS={row['in_sample'].get('total_net_r', '-'):>7} OOS={row['out_of_sample'].get('total_net_r', '-'):>7} "
                          f"ret={ra['return_pct']:>7}% DD={ra['max_drawdown_pct']:>6}% lev~{ra['median_leverage']}",
                          flush=True)
    report = {"start": args.start, "end": args.end, "split": args.split, "symbol_days": len(pairs),
              "selection": {datetime.fromtimestamp(d / 1000, timezone.utc).strftime("%Y-%m-%d"): u
                            for d, u in selection.items()},
              "results": results, "trades": trades}
    Path(args.output).write_text(json.dumps(report), encoding="utf-8")
    print("report:", args.output)


if __name__ == "__main__":
    main()
