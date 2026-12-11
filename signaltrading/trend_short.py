"""Causal hourly trend-short research on cached 1m perpetual candles.

Signal: at a UTC hour boundary the last completed 1m close is below its hourly
EMA and, optionally, the trailing 24h return is negative. The short sells the
next 1m open, holds a fixed number of hours and stops above the entry. One
position per symbol, explicit fees and funding.

All features only use bars that closed at or before the decision boundary. The
module performs no network access and places no orders. Positive results on the
supplied October-December 2026 cache are a bear-market short bias, not proof of
a universal edge; compare against the always-short benchmark in the runner.
"""

from bisect import bisect_right
from dataclasses import dataclass, field
from decimal import Decimal as D, InvalidOperation
from statistics import mean, pstdev

HOUR = 3_600_000
MINUTE = 60_000

DEFAULT_CONFIG = {
    "ema_hours": 48,
    "hold_hours": 36,
    "stop_pct": "0.10",
    "fee": "0.0005",
    "slip": "0.0005",
    "fraction": None,          # None -> 1 / number of symbols
    "initial": "10000",
    "require_below_ema": True,
    "require_24h_down": True,
    "min_funding_24h": "0",    # e.g. "0" requires non-negative trailing 24h funding
}


def _decimal(value, name, *, allow_none=False):
    if value is None and allow_none:
        return None
    try:
        result = D(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} must be a decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True)
class Config:
    ema_hours: int = 48
    hold_hours: int = 36
    stop_pct: D = D("0.10")
    fee: D = D("0.0005")
    slip: D = D("0.0005")
    fraction: D | None = None
    initial: D = D("10000")
    require_below_ema: bool = True
    require_24h_down: bool = True
    min_funding_24h: D | None = D("0")

    def __post_init__(self):
        for name in ("ema_hours", "hold_hours"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 1:
                raise ValueError(f"{name} must be a positive integer")
        stop = getattr(self, "stop_pct")
        if stop is not None and (not isinstance(stop, D) or not stop.is_finite() or stop <= 0):
            raise ValueError("stop_pct must be a positive Decimal or None")
        for name in ("fee", "slip"):
            value = getattr(self, name)
            if not isinstance(value, D) or not value.is_finite() or value < 0:
                raise ValueError(f"{name} must be a non-negative Decimal")
        if self.fraction is not None and (not isinstance(self.fraction, D)
                                          or not self.fraction.is_finite()
                                          or not 0 < self.fraction <= 1):
            raise ValueError("fraction must be in (0, 1]")
        if not isinstance(self.initial, D) or not self.initial.is_finite() or self.initial <= 0:
            raise ValueError("initial must be a positive Decimal")
        if self.min_funding_24h is not None and not isinstance(self.min_funding_24h, D):
            raise ValueError("min_funding_24h must be a Decimal or None")

    @classmethod
    def from_mapping(cls, values=None):
        values = dict(DEFAULT_CONFIG, **(values or {}))
        result = cls(
            ema_hours=int(values["ema_hours"]),
            hold_hours=int(values["hold_hours"]),
            stop_pct=_decimal(values["stop_pct"], "stop_pct", allow_none=True),
            fee=_decimal(values["fee"], "fee"),
            slip=_decimal(values["slip"], "slip"),
            fraction=_decimal(values["fraction"], "fraction", allow_none=True),
            initial=_decimal(values["initial"], "initial"),
            require_below_ema=bool(values["require_below_ema"]),
            require_24h_down=bool(values["require_24h_down"]),
            min_funding_24h=_decimal(values["min_funding_24h"], "min_funding_24h", allow_none=True),
        )
        return result


@dataclass
class DataSet:
    symbol: str
    bars: list                  # contiguous 1m Candle list, includes warmup
    funding: list               # [(fundingTime, Decimal rate)]
    periods: list = field(default_factory=list)


def ema(values, period):
    """Exponential moving average over a float sequence; None until warmed."""
    if period < 1:
        raise ValueError("period must be positive")
    out, alpha, previous = [None] * len(values), 2.0 / (period + 1.0), None
    for index, value in enumerate(values):
        previous = value if previous is None else value * alpha + previous * (1.0 - alpha)
        if index >= period - 1:
            out[index] = previous
    return out


def hourly_samples(bars):
    """[(hour_boundary_ms, close of the last completed 1m bar)]."""
    samples = []
    for index, bar in enumerate(bars):
        if index and bar.open_ms % HOUR == 0:
            samples.append((bar.open_ms, float(bars[index - 1].close)))
    return samples


def signals(bars, config):
    """hour_boundary -> (close, ema). Causal: both values are known at the boundary."""
    samples = hourly_samples(bars)
    values = ema([close for _, close in samples], config.ema_hours)
    return {boundary: (close, values[index])
            for index, (boundary, close) in enumerate(samples)
            if values[index] is not None}


def funding_index(funding):
    times = [row[0] for row in funding]
    cumulative, total = [0.0], 0.0
    for _, rate in funding:
        total += float(rate)
        cumulative.append(total)
    return times, cumulative


def funding_between(index, start_ms, end_ms):
    """Sum of funding rates for settlements strictly after start_ms, up to end_ms."""
    times, cumulative = index
    return cumulative[bisect_right(times, end_ms)] - cumulative[bisect_right(times, start_ms)]


def intersect_periods(datasets):
    """Per-name intersection of registered splits so a portfolio shares a calendar."""
    names = [name for name, _, _ in datasets[0].periods]
    output = []
    for name in names:
        start, end = None, None
        for data in datasets:
            try:
                _, candidate_start, candidate_end = next(p for p in data.periods if p[0] == name)
            except StopIteration as exc:
                raise ValueError(f"Dataset {data.symbol} lacks period {name}") from exc
            start = candidate_start if start is None else max(start, candidate_start)
            end = candidate_end if end is None else min(end, candidate_end)
        if start is None or end is None or end <= start:
            raise ValueError(f"Period {name} does not overlap across datasets")
        output.append((name, start, end))
    return output


def _bar_index(bars):
    return {bar.open_ms: index for index, bar in enumerate(bars)}


def _close_position(state, position, fill, reason, config):
    entry, notional = position["entry"], position["notional"]
    cover = fill * (1.0 + float(config.slip))
    funding = funding_between(state["funding"], position["entry_ms"], position["exit_ms"])
    net = (entry - cover) / entry - float(config.fee) * (entry + cover) / entry + funding
    trade = {
        "symbol": state["symbol"],
        "entry_ms": position["entry_ms"],
        "exit_ms": position["exit_ms"],
        "direction": -1,
        "entry": entry,
        "exit": cover,
        "reason": reason,
        "funding_rate_sum": funding,
        "net": net,
        "notional": notional,
        "pnl": notional * net,
    }
    return trade


def simulate_phase(states, config, phase):
    """Run one phase with one position per symbol; returns a summary."""
    name, start, end = phase
    fraction = float(config.fraction) if config.fraction is not None else 1.0 / len(states)

    equity = float(config.initial)
    peak = equity
    max_dd = 0.0
    positions = {}
    trades = []
    curve = []

    first = (start // HOUR) * HOUR
    boundary = first
    while boundary < end:
        # 1. time exits at the boundary open
        for state in states:
            position = positions.get(state["symbol"])
            if position and position["exit_ms"] == boundary:
                bar = state["index"].get(boundary)
                if bar is None:
                    raise ValueError(f"Missing exit bar at {boundary} for {state['symbol']}")
                trade = _close_position(state, position, float(state["bars"][bar].open), "TIME", config)
                equity += trade["pnl"]
                trades.append(trade)
                del positions[state["symbol"]]

        # 2. entries at the boundary open
        if boundary + config.hold_hours * HOUR <= end:
            for state in states:
                if state["symbol"] in positions:
                    continue
                signal = state["signals"].get(boundary)
                if signal is None:
                    continue
                close, average = signal
                if config.require_below_ema and close >= average:
                    continue
                if config.require_24h_down:
                    previous = state["signals"].get(boundary - 24 * HOUR)
                    if previous is None or close >= previous[0]:
                        continue
                if config.min_funding_24h is not None:
                    if funding_between(state["funding"], boundary - 24 * HOUR,
                                       boundary) < float(config.min_funding_24h):
                        continue
                bar = state["index"].get(boundary)
                if bar is None:
                    continue
                raw = float(state["bars"][bar].open)
                positions[state["symbol"]] = {
                    "entry_ms": boundary,
                    "exit_ms": boundary + config.hold_hours * HOUR,
                    "entry": raw * (1.0 - float(config.slip)),
                    "raw": raw,
                    "stop": raw * (1.0 + float(config.stop_pct)) if config.stop_pct else None,
                    "notional": equity * fraction,
                }

        # 3. intrabar stop scan over the next hour for every open position
        for state in states:
            position = positions.get(state["symbol"])
            if not position or position["stop"] is None:
                continue
            index = state["index"]
            start_index = index.get(boundary)
            end_index = index.get(boundary + HOUR, len(state["bars"]))
            if start_index is None:
                continue
            for offset in range(start_index, end_index):
                bar = state["bars"][offset]
                if float(bar.high) >= position["stop"]:
                    position["exit_ms"] = bar.open_ms + MINUTE
                    fill = max(position["stop"], float(bar.open))
                    trade = _close_position(state, position, fill, "STOP", config)
                    equity += trade["pnl"]
                    trades.append(trade)
                    del positions[state["symbol"]]
                    break

        # 4. mark-to-market equity and drawdown at the end of this hour
        unrealized = 0.0
        for state in states:
            position = positions.get(state["symbol"])
            if not position:
                continue
            sample = state["signals"].get(boundary + HOUR)
            mark = sample[0] if sample else position["raw"]
            funding = funding_between(state["funding"], position["entry_ms"], boundary + HOUR)
            unrealized += position["notional"] * ((position["entry"] - mark)
                                                  / position["entry"] + funding)
        marked = equity + unrealized
        peak = max(peak, marked)
        max_dd = max(max_dd, (peak - marked) / peak if peak else 0.0)
        curve.append((boundary, marked))
        boundary += HOUR

    # 5. close leftovers (normally impossible because entries require a full hold)
    for state in states:
        position = positions.pop(state["symbol"], None)
        if position:
            bar = state["index"].get(end) or len(state["bars"]) - 1
            trade = _close_position(state, position, float(state["bars"][bar].open), "END", config)
            equity += trade["pnl"]
            trades.append(trade)

    return summarized(name, trades, curve, float(config.initial), max_dd)


def summarized(name, trades, curve, initial, max_dd=None):
    pnl = sum(trade["pnl"] for trade in trades)
    wins = sum(1 for trade in trades if trade["pnl"] > 0)
    if max_dd is None:
        peak, max_dd = initial, 0.0
        for _, value in curve:
            peak = max(peak, value)
            max_dd = max(max_dd, (peak - value) / peak if peak else 0.0)
    daily = {}
    for timestamp, value in curve:
        daily[(timestamp // 86_400_000) * 86_400_000] = value
    ordered = sorted(daily)
    returns = [daily[b] / daily[a] - 1 for a, b in zip(ordered, ordered[1:])]
    sharpe = (mean(returns) / pstdev(returns) * (365 ** 0.5)
              if len(returns) > 1 and pstdev(returns) > 0 else 0.0)
    return {
        "period": name,
        "trades": len(trades),
        "wins": wins,
        "win_pct": 100.0 * wins / len(trades) if trades else 0.0,
        "pnl": pnl,
        "return_pct": 100.0 * pnl / initial,
        "average_pnl": pnl / len(trades) if trades else 0.0,
        "max_drawdown_pct": 100.0 * max_dd,
        "sharpe_daily_annualized": sharpe,
        "funding": sum(trade["notional"] * trade["funding_rate_sum"] for trade in trades),
        "exits": _counts(trade["reason"] for trade in trades),
        "equity_curve": curve,
        "ledger": trades,
    }


def _counts(values):
    output = {}
    for value in values:
        output[value] = output.get(value, 0) + 1
    return output


def prepare_states(datasets, config):
    states = []
    for data in datasets:
        states.append({
            "symbol": data.symbol,
            "bars": data.bars,
            "index": _bar_index(data.bars),
            "signals": signals(data.bars, config),
            "funding": funding_index(data.funding),
        })
    return states


def run(datasets, config=None, phases=None):
    """Simulate every phase independently and aggregate the full window."""
    config = config or Config()
    if not datasets:
        raise ValueError("At least one dataset is required")
    symbols = [data.symbol for data in datasets]
    if len(set(symbols)) != len(symbols):
        raise ValueError("Duplicate symbols are not allowed")
    phases = phases or intersect_periods(datasets)
    states = prepare_states(datasets, config)
    results = {}
    for phase in phases:
        result = simulate_phase(states, config, phase)
        results[phase[0]] = result
    full_start = min(start for _, start, _ in phases)
    full_end = max(end for _, _, end in phases)
    full = simulate_phase(states, config, ("full", full_start, full_end))
    results["full"] = full
    return {"config": config, "phases": phases, "results": results}
