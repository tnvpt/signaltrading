"""Research-only short at the first rejection of a strong pump high.

No orders, Telegram or network. All features are causal: the pump gain uses a
trailing rolling low, the peak uses a trailing rolling high, and the regime
reference is read at the signal bar's close. The BTC regime filter only fades a
pump while the reference 60m return is not strongly positive.

Pairs with ``tools/backtest_reversal_short.py``.
"""

from collections import Counter, deque
from decimal import Decimal as D

MINUTE = 60_000
CAPITAL = D(5_000_000)
EXPOSURE = D(5)  # notional / capital: 25% margin at 20x isolated proxy

DEFAULTS = dict(
    pump_window=60,          # minutes for the trailing gain/volume baseline
    pump_gain="0.08",        # >=8% above the trailing 60m low ("strong" pump)
    vol_ratio="1.5",         # pump-window volume vs the previous equal window
    peak_age=5,              # the trailing high must be within 5 minutes
    near_top="0.02",         # still within 2% of that high
    body_frac="0.6",         # red body >=60% of the rejection bar range
    close_loc="0.25",        # close in the bottom 25% of that range
    max_risk="0.02",         # reject entries with stop >2% away
    target_pct="0.01",       # fixed 1% profit target below the entry
    hold=30,                 # maximum minutes in the trade
    cooldown=30,             # minutes after an exit before the next idea
    fee="0.0005",            # 5 bps per side
    slip="0.0005",           # 5 bps per side
    regime_threshold="0.003",  # optional BTC filter: skip while 60m return > +0.3%
)


def dec(value):
    return D(str(value))


def rolling_min_low(lows, window):
    out = [None] * len(lows)
    queue = deque()
    for index, value in enumerate(lows):
        while queue and lows[queue[-1]] >= value:
            queue.pop()
        queue.append(index)
        if queue[0] <= index - window - 1:
            queue.popleft()
        if index >= window:
            out[index] = lows[queue[0]]
    return out


def rolling_max_high(highs, window):
    out = [None] * len(highs)
    queue = deque()
    for index, value in enumerate(highs):
        while queue and highs[queue[-1]] <= value:
            queue.pop()
        queue.append(index)
        if queue[0] <= index - window - 1:
            queue.popleft()
        if index >= window:
            out[index] = highs[queue[0]]
    return out


def regime_map(bars, window=60):
    """close_ms -> trailing window-minute close return, causal at that close."""
    return {
        bars[index].close_ms: bars[index].close / bars[index - window].close - 1
        for index in range(window, len(bars))
    }


def regime_ok(regime, close_ms, threshold):
    if regime is None:
        return True
    value = regime.get(close_ms)
    return value is not None and value <= threshold


def candidates(bars, cfg, regime=None):
    """Yield (index, stop) for a red rejection close under the trailing high."""
    count = len(bars)
    tick = cfg["tick"]
    window = cfg["pump_window"]
    gain = dec(cfg["pump_gain"])
    ratio = dec(cfg["vol_ratio"])
    near = dec(cfg["near_top"])
    body_frac = dec(cfg["body_frac"])
    close_loc = dec(cfg["close_loc"])
    threshold = dec(cfg["regime_threshold"])

    lows = [bar.low for bar in bars]
    highs = [bar.high for bar in bars]
    closes = [bar.close for bar in bars]
    rolling_low = rolling_min_low(lows, window)
    rolling_high = rolling_max_high(highs, cfg["peak_age"])
    volume = [D(0)]
    for bar in bars:
        volume.append(volume[-1] + bar.volume)

    for index in range(2 * window, count - cfg["hold"] - 1):
        reference = rolling_low[index]
        peak = rolling_high[index]
        if not reference or reference <= 0 or not peak or peak <= 0:
            continue
        if closes[index] / reference - 1 < gain:
            continue
        pump_volume = volume[index + 1] - volume[index + 1 - window]
        base_volume = volume[index + 1 - window] - volume[index + 1 - 2 * window]
        if base_volume <= 0 or pump_volume / base_volume < ratio:
            continue
        if closes[index] < peak * (1 - near):
            continue
        if not regime_ok(regime, bars[index].close_ms, threshold):
            continue
        bar, previous = bars[index], bars[index - 1]
        span = bar.high - bar.low
        if span <= 0:
            continue
        if (
            bar.close < previous.low
            and bar.open - bar.close >= span * body_frac
            and bar.close - bar.low <= span * close_loc
        ):
            yield index, max(peak, bar.high) + tick


def path(bars, funding, idea, cfg, tick):
    index, stop = idea
    slip = dec(cfg["slip"])
    fee = dec(cfg["fee"])
    first = index + 1
    if first >= len(bars):
        return None
    bar = bars[first]
    if bar.volume <= 0 or bar.open >= stop:
        return None
    entry = bar.open * (1 - slip)
    risk = stop - entry
    if risk <= 0 or risk / entry > dec(cfg["max_risk"]):
        return None
    target = entry * (1 - dec(cfg["target_pct"]))
    if target >= entry:
        return None

    carry = D(0)
    raw = reason = exit_ms = None
    for cursor in range(first, first + cfg["hold"]):
        if cursor >= len(bars):
            return None
        current = bars[cursor]
        settlement = funding.get(current.open_ms)
        if settlement is not None:
            carry += settlement
        if current.volume <= 0:
            return None
        # Without intrabar ordering, assume a stop takes precedence.
        if current.high >= stop:
            raw, reason, exit_ms = max(stop, current.open), "SL", current.close_ms
            break
        if current.low <= target:
            raw, reason, exit_ms = min(target, current.open), "TP", current.close_ms
            break
    if raw is None:
        following = bars[first + cfg["hold"]]
        settlement = funding.get(following.open_ms)
        if settlement is not None:
            carry += settlement
        raw, reason, exit_ms = following.open, "TIME", following.open_ms

    cover = raw * (1 + slip)
    net = (entry - cover - fee * (entry + cover) + carry) / entry
    return dict(
        decision_ms=bars[index].close_ms, entry_ms=bar.open_ms, exit_ms=exit_ms,
        stop=str(stop), target=str(target), entry=str(entry), exit=str(cover),
        reason=reason, net_price_return=net,
    )


def replay(bars, funding, ideas, cfg, tick):
    equity = peak = CAPITAL
    drawdown = D(0)
    free_at = -1
    fills = []
    for idea in ideas:
        if bars[idea[0]].close_ms < free_at:
            continue
        trade = path(bars, funding, idea, cfg, tick)
        if not trade:
            continue
        pnl = equity * EXPOSURE * trade["net_price_return"]
        equity += pnl
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
        fills.append(dict(trade, pnl_vnd=pnl))
        free_at = trade["exit_ms"] + cfg["cooldown"] * MINUTE
        if equity <= 0:
            break
    return dict(
        trades=len(fills), wins=sum(fill["pnl_vnd"] > 0 for fill in fills),
        pnl_vnd=equity - CAPITAL, closed_drawdown_pct=drawdown * 100,
        exits=dict(Counter(fill["reason"] for fill in fills)), ledger=fills,
    )


def evaluate(bars, funding, ideas, cfg, tick, start, end):
    chosen = [idea for idea in ideas if start <= bars[idea[0]].close_ms < end]
    return len(chosen), replay(bars, funding, chosen, cfg, tick)


def phases(dataset):
    return [(phase[0], phase[1], phase[2]) for phase in dataset["periods"]]


def run_one(dataset, bars, funding, cfg, regime=None):
    cfg = dict(cfg, tick=D(dataset["tick"]))
    tick = D(dataset["tick"])
    ideas = list(candidates(bars, cfg, regime))
    full = evaluate(bars, funding, ideas, cfg, tick, dataset["start_ms"], dataset["end_ms"])
    parts = {}
    for name, start, end in phases(dataset):
        parts[name] = evaluate(bars, funding, ideas, cfg, tick, start, end)
    return dict(
        symbol=dataset["symbol"], candidates=full[0],
        results={"full": full[1], **{name: part[1] for name, part in parts.items()}},
        candidates_by_phase={"full": full[0],
                             **{name: part[0] for name, part in parts.items()}},
    )
