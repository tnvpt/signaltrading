"""Price action rules from the VCBS article, as pre-registered, closed-bar-only research.

Source: https://www.vcbs.com.vn/chi-tiet-kien-thuc-co-ban/phuong-phap-price-action
Three strategies are coded exactly once, with thresholds fixed before any run:

* trend     - 4.1 trend continuation: confirmed HH/HL (LH/LL) structure, pullback to
              the old swing level just broken or to the trendline, bullish (bearish)
              pin bar or engulfing closes there; stop beyond the signal candle.
* reversal  - 4.2 double bottom / double top: close through the neckline.
* breakout  - 4.3 sideways range, long-body close beyond the range with a volume spike;
              ``breakout`` enters on the next open, ``retest`` waits for a limit fill
              back at the broken level.

Every decision uses only bars closed at decision time (pivots are known k bars late),
entries happen at the next bar open, intrabar stop/target ties resolve to the stop.
Research only: no orders, no execution eligibility. Float math is used for speed;
live sizing must follow docs/RISK_POLICY.md (Decimal, exchange metadata).
"""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import time
from urllib.error import HTTPError

INTERVAL_MS = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}

# Pre-registered parameters (do not tune on the backtest window).
PIVOT_K = 3              # fractal: k closed bars on each side confirm a swing
ATR_N = 14
PIN_WICK_BODY = 2.0      # article checklist: wick >= 2x body
PIN_WICK_RANGE = 0.6     # and the wick dominates the candle
ZONE_TOUCH_ATR = 0.25    # wick must reach level + 0.25 ATR
ZONE_DEPTH_ATR = 1.0     # but not pierce deeper than 1 ATR
STOP_BUFFER_ATR = 0.1
TARGET_R = 2.0
TREND_TIMEOUT = 40
DOUBLE_TOL_ATR = 0.5
DOUBLE_MIN_GAP = 5
DOUBLE_MAX_AGE = 30
DOUBLE_PRIOR_MOVE_ATR = 1.0
DOUBLE_TIMEOUT = 60
RANGE_N = 20
RANGE_MAX_ATR = 3.0
BREAK_BODY_RATIO = 0.6
BREAK_RANGE_ATR = 1.0
BREAK_VOLUME_MULT = 1.5
RETEST_WINDOW = 10
BREAK_TIMEOUT = 40
PARTIAL_FRACTION = 0.5
PARTIAL_FINAL_R = 3.0
TRAIL_ARM_R = 1.0
TRAIL_ATR = 1.5


@dataclass(frozen=True)
class Bar:
    open_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class Signal:
    strategy: str
    direction: int       # 1 long, -1 short
    decision_index: int  # bar whose close triggered the signal
    stop: float
    target_r: float
    timeout: int
    limit: float | None = None       # retest entry price, else market at next open
    cancel_below: float | None = None  # retest cancelled if a close crosses this
    target_price: float | None = None  # measured-move target, else target_r


def bars_from_rows(rows):
    return [Bar(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])) for r in rows]


def wilder_atr(bars, n=ATR_N):
    out, value = [None] * len(bars), None
    for i in range(1, len(bars)):
        b, prev = bars[i], bars[i - 1].close
        tr = max(b.high - b.low, abs(b.high - prev), abs(b.low - prev))
        if i < n:
            value = tr if value is None else value + tr
            continue
        value = value / n if i == n else (value * (n - 1) + tr) / n
        out[i] = value
    return out


def pivots(bars, k=PIVOT_K):
    """Swing points with the index at which they become known (k bars after)."""
    found = []
    for i in range(k, len(bars) - k):
        window = bars[i - k:i + k + 1]
        if bars[i].high == max(b.high for b in window) and all(b.high < bars[i].high for b in bars[i + 1:i + k + 1]):
            found.append(("H", i, bars[i].high, i + k))
        if bars[i].low == min(b.low for b in window) and all(b.low > bars[i].low for b in bars[i + 1:i + k + 1]):
            found.append(("L", i, bars[i].low, i + k))
    return found


def candle_parts(b):
    body = abs(b.close - b.open)
    return body, min(b.open, b.close) - b.low, b.high - max(b.open, b.close), b.high - b.low


def pin_bar(b, direction):
    body, lower, upper, rng = candle_parts(b)
    if rng <= 0:
        return False
    wick = lower if direction == 1 else upper
    return wick >= PIN_WICK_BODY * body and wick >= PIN_WICK_RANGE * rng


def engulfing(prev, cur, direction):
    if direction == 1:
        return (prev.close < prev.open and cur.close > cur.open
                and cur.close >= prev.open and cur.open <= prev.close)
    return (prev.close > prev.open and cur.close < cur.open
            and cur.close <= prev.open and cur.open >= prev.close)


class Structure:
    """Confirmed swing history as of a bar index; fed pivots in known order."""

    def __init__(self, bars, k=PIVOT_K):
        self.pending = sorted(pivots(bars, k), key=lambda p: p[3])
        self.highs, self.lows, self.cursor = [], [], 0

    def advance(self, i):
        while self.cursor < len(self.pending) and self.pending[self.cursor][3] <= i:
            kind, idx, price, _ = self.pending[self.cursor]
            (self.highs if kind == "H" else self.lows).append((idx, price))
            self.cursor += 1

    def trend(self):
        if len(self.highs) < 2 or len(self.lows) < 2:
            return 0
        (_, h1), (_, h2) = self.highs[-2:]
        (_, l1), (_, l2) = self.lows[-2:]
        if h2 > h1 and l2 > l1:
            return 1
        if h2 < h1 and l2 < l1:
            return -1
        return 0


def trend_signals(bars, atr):
    st, out = Structure(bars), []
    for i in range(1, len(bars)):
        st.advance(i)
        a, b = atr[i], bars[i]
        d = st.trend()
        if a is None or d == 0:
            continue
        if not (pin_bar(b, d) or engulfing(bars[i - 1], b, d)):
            continue
        swings = st.highs if d == 1 else st.lows       # old level just broken
        anchors = st.lows if d == 1 else st.highs      # trendline anchors
        (i1, p1), (i2, p2) = anchors[-2:]
        levels = [swings[-2][1], p2 + (p2 - p1) / (i2 - i1) * (i - i2)]
        for level in levels:
            if d == 1:
                touched = level - ZONE_DEPTH_ATR * a <= b.low <= level + ZONE_TOUCH_ATR * a and b.close > level
                stop = b.low - STOP_BUFFER_ATR * a
            else:
                touched = level - ZONE_TOUCH_ATR * a <= b.high <= level + ZONE_DEPTH_ATR * a and b.close < level
                stop = b.high + STOP_BUFFER_ATR * a
            if touched:
                out.append(Signal("trend", d, i, stop, TARGET_R, TREND_TIMEOUT))
                break
    return out


def reversal_signals(bars, atr):
    st, out, used = Structure(bars), [], set()
    for i in range(1, len(bars)):
        st.advance(i)
        a, b = atr[i], bars[i]
        if a is None:
            continue
        for d, points in ((1, st.lows), (-1, st.highs)):
            if len(points) < 2:
                continue
            (ia, pa), (ib, pb) = points[-2:]
            if (d, ia, ib) in used or ib - ia < DOUBLE_MIN_GAP or i - ib > DOUBLE_MAX_AGE:
                continue
            if abs(pb - pa) > DOUBLE_TOL_ATR * a:
                continue
            between = bars[ia + 1:ib]
            prior = bars[max(0, ia - DOUBLE_MAX_AGE):ia]
            if not between or not prior:
                continue
            if d == 1:
                neck, extreme = max(x.high for x in between), min(pa, pb)
                prior_ok = max(x.high for x in prior) >= neck + DOUBLE_PRIOR_MOVE_ATR * a
                trigger = b.close > neck and bars[i - 1].close <= neck
                stop = extreme - STOP_BUFFER_ATR * a
            else:
                neck, extreme = min(x.low for x in between), max(pa, pb)
                prior_ok = min(x.low for x in prior) <= neck - DOUBLE_PRIOR_MOVE_ATR * a
                trigger = b.close < neck and bars[i - 1].close >= neck
                stop = extreme + STOP_BUFFER_ATR * a
            if prior_ok and trigger:
                used.add((d, ia, ib))
                target = neck + d * abs(neck - extreme)
                out.append(Signal("reversal", d, i, stop, TARGET_R, DOUBLE_TIMEOUT, target_price=target))
    return out


def breakout_signals(bars, atr, retest=False):
    out = []
    for i in range(RANGE_N + 1, len(bars)):
        a = atr[i - 1]
        if a is None:
            continue
        window = bars[i - RANGE_N:i]
        top, bottom = max(x.high for x in window), min(x.low for x in window)
        if top - bottom > RANGE_MAX_ATR * a:
            continue
        b = bars[i]
        body, _, _, rng = candle_parts(b)
        avg_vol = sum(x.volume for x in window) / RANGE_N
        strong = rng >= BREAK_RANGE_ATR * a and body >= BREAK_BODY_RATIO * rng and b.volume >= BREAK_VOLUME_MULT * avg_vol
        if not strong:
            continue
        mid = (top + bottom) / 2
        for d, level in ((1, top), (-1, bottom)):
            if (b.close - level) * d > 0 and (b.close - b.open) * d > 0:
                if retest:
                    out.append(Signal("retest", d, i, mid, TARGET_R, BREAK_TIMEOUT, limit=level, cancel_below=mid))
                else:
                    out.append(Signal("breakout", d, i, mid, TARGET_R, BREAK_TIMEOUT))
    return out


@dataclass(frozen=True)
class Costs:
    taker_fee: float = 0.0005   # Binance USDT-M VIP0 taker
    slippage: float = 0.0002    # per market fill, majors
    funding: tuple = ()         # sorted (time_ms, rate)


def funding_paid(costs, direction, start_ms, end_ms):
    """Sum of rates a position pays per unit notional (positive = cost)."""
    return sum(direction * rate for t, rate in costs.funding if start_ms < t <= end_ms)


def simulate(bars, sig, costs, interval_ms, exit_mode="fixed", atr=None):
    """Return a trade dict or None (no fill / invalid risk).

    exit_mode: ``fixed`` (stop / target / timeout), ``partial`` (close PARTIAL_FRACTION
    at 1R, stop to breakeven, rest at PARTIAL_FINAL_R) or ``trail`` (no target; once
    TRAIL_ARM_R is reached the stop trails TRAIL_ATR * ATR behind the extreme,
    updated at bar close and effective from the next bar).
    """
    d, j = sig.direction, sig.decision_index + 1
    if j >= len(bars):
        return None
    slip_entry = costs.slippage
    if sig.limit is None:
        entry = bars[j].open * (1 + d * slip_entry)
    else:
        entry = None
        for k in range(j, min(len(bars), j + RETEST_WINDOW)):
            bk = bars[k]
            if (bk.open - sig.limit) * d <= 0:          # opened through the level
                entry, j = bk.open, k
            elif (bk.low if d == 1 else bk.high) * d <= sig.limit * d:
                entry, j = sig.limit, k
            if entry is not None:
                break
            if (bk.close - sig.cancel_below) * d < 0:
                return None
        if entry is None:
            return None
    risk = (entry - sig.stop) * d
    if risk <= 0:
        return None
    target = sig.target_price if sig.target_price is not None else entry + d * sig.target_r * risk
    if (target - entry) * d <= 0:
        return None
    if exit_mode == "partial":
        target = entry + d * PARTIAL_FINAL_R * risk
    legs, remaining, stop, k, mae = [], 1.0, sig.stop, j, 0.0
    first_target, extreme, armed, stop_reason = entry + d * risk, entry, False, "stop"
    for k in range(j, min(len(bars), j + sig.timeout)):
        bk = bars[k]
        adverse = bk.low if d == 1 else bk.high
        favourable = bk.high if d == 1 else bk.low
        if (adverse - stop) * d <= 0:
            gap = (bk.open - stop) * d <= 0 and k > j
            fill = bk.open if gap else stop
            mae = max(mae, (entry - fill) * d / entry)
            legs.append((remaining, fill * (1 - d * costs.slippage), stop_reason))
            remaining = 0.0
            break
        mae = max(mae, (entry - adverse) * d / entry)
        if exit_mode == "partial" and remaining == 1.0 and (favourable - first_target) * d >= 0:
            legs.append((PARTIAL_FRACTION, first_target, "partial"))
            remaining = 1.0 - PARTIAL_FRACTION
            stop, stop_reason = entry, "breakeven"       # effective from the next bar
            continue
        if exit_mode in ("fixed", "partial") and (favourable - target) * d >= 0 and (exit_mode == "fixed" or remaining < 1.0):
            legs.append((remaining, target, "target"))
            remaining = 0.0
            break
        if exit_mode == "trail":
            extreme = max(extreme * d, favourable * d) * d
            armed = armed or (extreme - entry) * d >= TRAIL_ARM_R * risk
            if armed and atr is not None and atr[k] is not None:
                candidate = extreme - d * TRAIL_ATR * atr[k]
                if (candidate - stop) * d > 0:
                    stop, stop_reason = candidate, "trail"
    if remaining > 0:
        if k - j + 1 < sig.timeout:
            return None                                  # window ran past data end
        legs.append((remaining, bars[k].close * (1 - d * costs.slippage), "timeout"))
    entry_ms, exit_ms = bars[j].open_ms, bars[k].open_ms + interval_ms
    gross = sum(f * (px - entry) * d for f, px, _ in legs)
    exit_price = sum(f * px for f, px, _ in legs)
    fees = costs.taker_fee * (entry + exit_price)
    fund = funding_paid(costs, d, entry_ms, exit_ms) * entry
    net = gross - fees - fund
    return {
        "strategy": sig.strategy, "direction": d, "entry_ms": entry_ms, "exit_ms": exit_ms,
        "entry": entry, "stop": sig.stop, "target": target, "exit": exit_price, "reason": legs[-1][2],
        "partial": any(r == "partial" for _, _, r in legs),
        "bars_held": k - j + 1, "risk_pct": risk / entry, "mae_pct": mae, "gross_r": gross / risk,
        "fee_r": fees / risk, "funding_r": fund / risk, "net_r": net / risk,
    }


def run_strategy(bars, name, costs, interval_ms):
    atr = wilder_atr(bars)
    makers = {
        "trend": lambda: trend_signals(bars, atr),
        "reversal": lambda: reversal_signals(bars, atr),
        "breakout": lambda: breakout_signals(bars, atr),
        "retest": lambda: breakout_signals(bars, atr, retest=True),
    }
    trades, busy_until = [], -1
    for sig in makers[name]():
        if sig.decision_index < busy_until:              # one position per symbol/strategy
            continue
        trade = simulate(bars, sig, costs, interval_ms)
        if trade is None:
            continue
        trades.append(trade)
        busy_until = sig.decision_index + 1 + trade["bars_held"]
    return trades


def account(trades, *, equity=10_000.0, risk_fraction=0.005, max_leverage=5.0):
    """Fixed-fractional sizing; leverage cap reduces size (never increases risk)."""
    events = sorted(trades, key=lambda t: t["entry_ms"])
    open_positions, curve, peak, max_dd, capped, levs = [], [], equity, 0.0, 0, []
    for t in events:
        for p in [p for p in open_positions if p[0] <= t["entry_ms"]]:
            equity += p[1]
            open_positions.remove(p)
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak)
        cash_risk = equity * risk_fraction
        notional = cash_risk / t["risk_pct"]
        if notional > max_leverage * equity:
            notional, capped = max_leverage * equity, capped + 1
        levs.append(notional / equity)
        pnl = t["net_r"] * notional * t["risk_pct"]
        open_positions.append((t["exit_ms"], pnl))
    for _, pnl in sorted(open_positions):
        equity += pnl
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak)
    return {"final_equity": round(equity, 2), "max_drawdown_pct": round(100 * max_dd, 2),
            "median_leverage": round(statistics.median(levs), 2) if levs else None,
            "max_leverage": round(max(levs), 2) if levs else None, "leverage_capped": capped}


def summarize(trades):
    if not trades:
        return {"trades": 0}
    net = [t["net_r"] for t in trades]
    wins = [r for r in net if r > 0]
    losses = [-r for r in net if r <= 0]
    return {
        "trades": len(trades), "win_rate_pct": round(100 * len(wins) / len(net), 1),
        "avg_net_r": round(sum(net) / len(net), 3), "total_net_r": round(sum(net), 2),
        "total_gross_r": round(sum(t["gross_r"] for t in trades), 2),
        "total_fee_r": round(sum(t["fee_r"] for t in trades), 2),
        "total_funding_r": round(sum(t["funding_r"] for t in trades), 2),
        "profit_factor": round(sum(wins) / sum(losses), 2) if losses and sum(losses) > 0 else None,
        "median_stop_pct": round(100 * statistics.median(t["risk_pct"] for t in trades), 2),
        "exits": {r: sum(t["reason"] == r for t in trades) for r in ("target", "stop", "timeout")},
        "long_net_r": round(sum(t["net_r"] for t in trades if t["direction"] == 1), 2),
        "short_net_r": round(sum(t["net_r"] for t in trades if t["direction"] == -1), 2),
    }


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


class RateLimited(RuntimeError):
    """Stop the run; never bypass exchange limits."""


def cached(path, params, cache, pause):
    """Public Binance REST GET with an on-disk cache and a fixed pause per live call."""
    from .watch import request_json
    key = hashlib.sha256(json.dumps([path, params], sort_keys=True).encode()).hexdigest()
    filename = cache / (key + ".json")
    if filename.exists():
        return json.loads(filename.read_text())
    time.sleep(pause)
    try:
        value = request_json(path, params)
    except HTTPError as exc:
        if exc.code in (418, 429):
            raise RateLimited(f"Binance HTTP {exc.code}, Retry-After={exc.headers.get('Retry-After')}") from exc
        raise
    filename.write_text(json.dumps(value), encoding="utf-8")
    return value


def fetch_klines(symbol, interval, start, end, cache):
    rows, cursor, step = [], start, INTERVAL_MS[interval]
    while cursor < end:
        batch = cached("/fapi/v1/klines", {"symbol": symbol, "interval": interval, "startTime": cursor,
                                           "endTime": end - 1, "limit": 1500}, cache, 1.0)
        if not batch:
            break
        if batch[-1][0] < cursor:
            raise ValueError("Non-advancing historical response")
        rows.extend(batch)
        cursor = batch[-1][0] + step
    closed = [r for r in rows if r[6] < end]
    for a, b in zip(closed, closed[1:]):
        if b[0] - a[0] != step:
            raise ValueError(f"{symbol} {interval} gap at {iso(a[0])}")
    return bars_from_rows(closed)


def fetch_funding(symbol, start, end, cache):
    rows, cursor = [], start
    while cursor < end:
        batch = cached("/fapi/v1/fundingRate", {"symbol": symbol, "startTime": cursor,
                                                "endTime": end - 1, "limit": 1000}, cache, 1.0)
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < 1000:
            break
        cursor = batch[-1]["fundingTime"] + 1
    return tuple((int(r["fundingTime"]), float(r["fundingRate"])) for r in rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--symbols", nargs="+", default=["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"])
    parser.add_argument("--intervals", nargs="+", default=["4h", "1h"])
    parser.add_argument("--start", default="2024-12-01")
    parser.add_argument("--end", default="2026-12-01")
    parser.add_argument("--split", default="2025-12-01", help="in-sample / out-of-sample boundary")
    parser.add_argument("--risk", type=float, default=0.005)
    parser.add_argument("--max-leverage", type=float, default=5.0)
    parser.add_argument("--cache", default="data/price_action_cache")
    parser.add_argument("--output", default="data/price-action-backtest.json")
    args = parser.parse_args(argv)

    to_ms = lambda s: int(datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    start, end, split = to_ms(args.start), to_ms(args.end), to_ms(args.split)
    cache = Path(args.cache)
    cache.mkdir(parents=True, exist_ok=True)
    funding = {s: fetch_funding(s, start, end, cache) for s in args.symbols}

    report = {"source": "VCBS price action article", "start": args.start, "end": args.end,
              "split": args.split, "risk_fraction": args.risk, "max_leverage": args.max_leverage,
              "costs": {"taker_fee": Costs.taker_fee, "slippage": Costs.slippage}, "results": []}
    all_trades = []
    for interval in args.intervals:
        series = {s: fetch_klines(s, interval, start, end, cache) for s in args.symbols}
        for name in ("trend", "reversal", "breakout", "retest"):
            trades = []
            for symbol, bars in series.items():
                for t in run_strategy(bars, name, Costs(funding=funding[symbol]), INTERVAL_MS[interval]):
                    trades.append({**t, "symbol": symbol, "interval": interval})
            all_trades.extend(trades)
            row = {"interval": interval, "strategy": name, **summarize(trades),
                   "in_sample": summarize([t for t in trades if t["entry_ms"] < split]),
                   "out_of_sample": summarize([t for t in trades if t["entry_ms"] >= split]),
                   "by_symbol": {s: summarize([t for t in trades if t["symbol"] == s])["total_net_r"]
                                 if any(t["symbol"] == s for t in trades) else 0 for s in args.symbols},
                   "account": account(trades, risk_fraction=args.risk, max_leverage=args.max_leverage)}
            report["results"].append(row)
            acc = row["account"]
            print(f"{interval:>3} {name:<9} n={row['trades']:>4} win={row.get('win_rate_pct', 0):>5}% "
                  f"avgR={row.get('avg_net_r', 0):>7} netR={row.get('total_net_r', 0):>8} "
                  f"grossR={row.get('total_gross_r', 0):>8} feeR={row.get('total_fee_r', 0):>7} "
                  f"PF={row.get('profit_factor')} IS={row['in_sample'].get('total_net_r', 0)} "
                  f"OOS={row['out_of_sample'].get('total_net_r', 0)} equity={acc['final_equity']} "
                  f"DD={acc['max_drawdown_pct']}% lev~{acc['median_leverage']}")
    report["trades"] = [{**t, "entry_time": iso(t["entry_ms"]), "exit_time": iso(t["exit_ms"])} for t in all_trades]
    Path(args.output).write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("report:", args.output)


if __name__ == "__main__":
    main()
