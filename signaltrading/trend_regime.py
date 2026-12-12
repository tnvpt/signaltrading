"""Causal hourly trend long/short research with volatility-aware sizing.

Rules
-----
* Features are computed only from bars that have already closed.
* A long requires the close above its hourly EMA and a bullish BTC regime; a
  short requires the close below the EMA and a bearish BTC regime.
* Entry is the next hourly open. The stop is ``stop_atr * ATR`` away; the target
  is ``target_r`` times the stop distance; the time exit is ``hold_hours``.
* Size comes from the account risk budget, not from the exchange leverage cap.
  The simulator enforces the gross-notional cap and rejects orders below the
  exchange minimum or with a stop too wide for isolated liquidation.

The model is deliberately simple. It is a research harness, not a promise of
profit, and it never downloads data or places orders.
"""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from decimal import Decimal as D, InvalidOperation
from statistics import mean, pstdev
from typing import NamedTuple

from .capital_profile import CapitalProfile

HOUR = 3_600_000
DAY = 86_400_000
MINUTE = 60_000


class Bar(NamedTuple):
    open_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @property
    def close_ms(self):
        return self.open_ms + HOUR


@dataclass
class DataSet:
    symbol: str
    bars: list
    funding: list


DEFAULT_CONFIG = {
    "ema_hours": 336,
    "hold_hours": 48,
    "atr_hours": 24,
    "stop_atr": "2.5",
    "target_r": "3.0",
    "momentum_hours": 24,
    "fee": "0.0005",
    "slip": "0.0005",
    "initial": "10000",
    "direction_mode": "long_short",   # long_short | long_only | short_only
    "regime_filter": True,
    "regime_ema_hours": 200,
    "regime_slope_hours": 24,
}
DIRECTION_MODES = ("long_short", "long_only", "short_only")


def _decimal(value, name):
    try:
        result = D(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} must be a decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True)
class Config:
    ema_hours: int = 336
    hold_hours: int = 48
    atr_hours: int = 24
    stop_atr: D = D("2.5")
    target_r: D = D("3.0")
    momentum_hours: int = 24
    fee: D = D("0.0005")
    slip: D = D("0.0005")
    initial: D = D("10000")
    direction_mode: str = "long_short"
    regime_filter: bool = True
    regime_ema_hours: int = 200
    regime_slope_hours: int = 24

    def __post_init__(self):
        for name in ("ema_hours", "hold_hours", "atr_hours",
                     "regime_ema_hours", "regime_slope_hours"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if type(self.momentum_hours) is not int or self.momentum_hours < 0:
            raise ValueError("momentum_hours must be a non-negative integer")
        for name in ("stop_atr", "target_r"):
            value = getattr(self, name)
            if not isinstance(value, D) or not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be a positive Decimal")
        for name in ("fee", "slip"):
            value = getattr(self, name)
            if not isinstance(value, D) or not value.is_finite() or value < 0:
                raise ValueError(f"{name} must be a non-negative Decimal")
        if not isinstance(self.initial, D) or self.initial <= 0:
            raise ValueError("initial must be a positive Decimal")
        if self.direction_mode not in DIRECTION_MODES:
            raise ValueError(f"direction_mode must be one of {DIRECTION_MODES}")

    @classmethod
    def from_mapping(cls, values=None):
        values = dict(DEFAULT_CONFIG, **(values or {}))
        return cls(
            ema_hours=int(values["ema_hours"]),
            hold_hours=int(values["hold_hours"]),
            atr_hours=int(values["atr_hours"]),
            stop_atr=_decimal(values["stop_atr"], "stop_atr"),
            target_r=_decimal(values["target_r"], "target_r"),
            momentum_hours=int(values["momentum_hours"]),
            fee=_decimal(values["fee"], "fee"),
            slip=_decimal(values["slip"], "slip"),
            initial=_decimal(values["initial"], "initial"),
            direction_mode=str(values["direction_mode"]),
            regime_filter=bool(values["regime_filter"]),
            regime_ema_hours=int(values["regime_ema_hours"]),
            regime_slope_hours=int(values["regime_slope_hours"]),
        )


def dataset_from_dict(payload, strict=True):
    """Build and validate a DataSet from the cached JSON shape."""
    if not isinstance(payload, dict):
        raise ValueError("Dataset must be a JSON object")
    symbol = payload.get("symbol")
    if not isinstance(symbol, str) or not symbol:
        raise ValueError("Dataset symbol is required")
    raw_bars = payload.get("bars")
    raw_funding = payload.get("funding", [])
    if not isinstance(raw_bars, list) or len(raw_bars) < 2:
        raise ValueError(f"{symbol}: at least two bars are required")
    if not isinstance(raw_funding, list):
        raise ValueError(f"{symbol}: funding must be a list")

    bars = []
    for row in raw_bars:
        if not isinstance(row, (list, tuple)) or len(row) < 5:
            raise ValueError(f"{symbol}: malformed bar")
        try:
            bar = Bar(int(row[0]), float(row[1]), float(row[2]), float(row[3]),
                      float(row[4]), float(row[5]) if len(row) > 5 else 0.0)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{symbol}: malformed bar") from exc
        if min(bar.open, bar.high, bar.low, bar.close) <= 0:
            raise ValueError(f"{symbol}: non-positive price")
        if bar.high < max(bar.open, bar.close) or bar.low > min(bar.open, bar.close):
            raise ValueError(f"{symbol}: inconsistent OHLC")
        if bar.open_ms % HOUR:
            raise ValueError(f"{symbol}: bar is not hour-aligned")
        if bars and bar.open_ms <= bars[-1].open_ms:
            raise ValueError(f"{symbol}: bars are not strictly increasing")
        if strict and bars and bar.open_ms - bars[-1].open_ms != HOUR:
            raise ValueError(f"{symbol}: gap between hourly bars")
        bars.append(bar)

    funding = []
    for row in raw_funding:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            raise ValueError(f"{symbol}: malformed funding row")
        timestamp, rate = int(row[0]), float(row[1])
        if funding and timestamp <= funding[-1][0]:
            raise ValueError(f"{symbol}: funding is not strictly increasing")
        funding.append((timestamp, rate))
    return DataSet(symbol, bars, funding)


def ema(values, period):
    """EMA over a float sequence; None until the period is warmed."""
    if period < 1:
        raise ValueError("period must be positive")
    output, alpha, previous = [None] * len(values), 2.0 / (period + 1.0), None
    for index, value in enumerate(values):
        previous = value if previous is None else value * alpha + previous * (1.0 - alpha)
        if index >= period - 1:
            output[index] = previous
    return output


def atr_values(bars, period):
    """Simple ATR over the last ``period`` true ranges; None until warmed."""
    if period < 1:
        raise ValueError("period must be positive")
    output, true_ranges = [None] * len(bars), []
    for index, bar in enumerate(bars):
        if index == 0:
            true_ranges.append(bar.high - bar.low)
        else:
            previous = bars[index - 1].close
            true_ranges.append(max(bar.high - bar.low,
                                   abs(bar.high - previous),
                                   abs(bar.low - previous)))
        if index >= period - 1:
            output[index] = mean(true_ranges[-period:])
    return output


def regime_map(bars, config):
    """BTC regime keyed by the close time of each hourly bar."""
    closes = [bar.close for bar in bars]
    averages = ema(closes, config.regime_ema_hours)
    output = {}
    for index, bar in enumerate(bars):
        average = averages[index]
        if average is None or index < config.regime_slope_hours:
            continue
        previous = averages[index - config.regime_slope_hours]
        if previous is None:
            continue
        if bar.close > average > previous:
            value = 1
        elif bar.close < average < previous:
            value = -1
        else:
            value = 0
        output[bar.close_ms] = value
    return output


def build_signals(bars, config, regime=None):
    """Map entry-time (next bar open) to a causal long/short signal."""
    closes = [bar.close for bar in bars]
    averages = ema(closes, config.ema_hours)
    atrs = atr_values(bars, config.atr_hours)
    signals = {}
    for index in range(len(bars) - 1):
        average, atr = averages[index], atrs[index]
        if average is None or atr is None or atr <= 0:
            continue
        close = closes[index]
        direction = 1 if close > average else -1 if close < average else 0
        if direction == 0:
            continue
        if config.direction_mode == "long_only" and direction < 0:
            continue
        if config.direction_mode == "short_only" and direction > 0:
            continue
        decision_ms = bars[index].close_ms
        if bars[index + 1].open_ms != decision_ms:
            continue
        if config.regime_filter:
            if regime is None or regime.get(decision_ms, 0) != direction:
                continue
        if config.momentum_hours:
            if index < config.momentum_hours:
                continue
            if direction * (close - closes[index - config.momentum_hours]) <= 0:
                continue
        strength = abs(close - average) / atr
        signals[decision_ms] = {
            "direction": direction,
            "close": close,
            "ema": average,
            "atr": atr,
            "strength": strength,
            "decision_ms": decision_ms,
        }
    return signals


def funding_index(funding):
    times = [row[0] for row in funding]
    cumulative, total = [0.0], 0.0
    for _, rate in funding:
        total += float(rate)
        cumulative.append(total)
    return times, cumulative


def funding_between(index, start_ms, end_ms):
    """Sum of funding rates for settlements after start and up to end."""
    times, cumulative = index
    return cumulative[bisect_right(times, end_ms)] - cumulative[bisect_right(times, start_ms)]


def _bar_index(bars):
    return {bar.open_ms: index for index, bar in enumerate(bars)}


def prepare_states(datasets, config, regime_bars=None):
    """Precompute bars, funding and signals once per configuration."""
    if config.regime_filter and regime_bars is None:
        raise ValueError("regime_bars is required when regime_filter is enabled")
    regime = regime_map(regime_bars, config) if config.regime_filter else None
    states = []
    for data in datasets:
        states.append({
            "symbol": data.symbol,
            "bars": data.bars,
            "index": _bar_index(data.bars),
            "closes": {bar.open_ms: bar.close for bar in data.bars},
            "signals": build_signals(data.bars, config, regime),
            "funding": funding_index(data.funding),
        })
    return states


def _exit_price(direction, fill, slip):
    return fill * (1.0 - slip) if direction == 1 else fill * (1.0 + slip)


def _close_position(state, position, fill, reason, config):
    direction = position["direction"]
    notional = position["notional"]
    exit_price = _exit_price(direction, fill, float(config.slip))
    gross = notional * direction * (exit_price - position["entry"]) / position["entry"]
    rate = funding_between(state["funding"], position["entry_ms"], position["exit_ms"])
    funding_pnl = -direction * rate * notional
    exit_fee = notional * float(config.fee)
    pnl = gross + funding_pnl - exit_fee - position["entry_fee"]
    return {
        "symbol": state["symbol"],
        "direction": direction,
        "entry_ms": position["entry_ms"],
        "exit_ms": position["exit_ms"],
        "entry": position["entry"],
        "exit": exit_price,
        "stop": position["stop"],
        "target": position["target"],
        "reason": reason,
        "funding_rate_sum": rate,
        "notional": notional,
        "gross_pnl": gross,
        "funding_pnl": funding_pnl,
        "fees": position["entry_fee"] + exit_fee,
        "pnl": pnl,
        "net": pnl / notional,
    }


def _mark_value(state, position, mark_ms, config):
    direction = position["direction"]
    mark = state["closes"].get(mark_ms, position["last_mark"])
    position["last_mark"] = mark
    gross = position["notional"] * direction * (mark - position["entry"]) / position["entry"]
    rate = funding_between(state["funding"], position["entry_ms"], mark_ms + HOUR)
    funding_pnl = -direction * rate * position["notional"]
    exit_fee = position["notional"] * float(config.fee)
    return gross + funding_pnl - exit_fee


def _marked_equity(states, cash, positions, mark_ms, config):
    by_symbol = {state["symbol"]: state for state in states}
    value = cash
    for symbol, position in positions.items():
        value += _mark_value(by_symbol[symbol], position, mark_ms, config)
    return value


def simulate_phase(states, config, profile, phase):
    """Run one phase with a shared equity account and one position per symbol."""
    name, start, end = phase
    if end <= start:
        raise ValueError("Phase end must be after start")
    initial = float(config.initial)
    cash = initial
    peak = initial
    day_start = initial
    positions = {}
    trades = []
    curve = []
    rejections = {}
    ruin = False

    first = ((start + HOUR - 1) // HOUR) * HOUR
    boundary = first
    while boundary < end:
        # 1. time exits at the boundary open
        for state in states:
            position = positions.get(state["symbol"])
            if not position or position["exit_ms"] != boundary:
                continue
            bar_index = state["index"].get(boundary)
            if bar_index is None:
                continue
            trade = _close_position(state, position, state["bars"][bar_index].open,
                                    "TIME", config)
            cash += trade["gross_pnl"] + trade["funding_pnl"] - (
                trade["fees"] - position["entry_fee"])
            trades.append(trade)
            del positions[state["symbol"]]

        equity_now = _marked_equity(states, cash, positions, boundary - HOUR, config)
        if boundary % DAY == 0:
            day_start = equity_now
        peak = max(peak, equity_now)
        checks = profile.risk_checks(str(equity_now), str(day_start), str(peak))

        # 2. entries, strongest signal first, only when a full hold fits
        if checks["allow_new_entries"] and boundary + config.hold_hours * HOUR <= end:
            candidates = []
            for state in states:
                if state["symbol"] in positions:
                    continue
                signal = state["signals"].get(boundary)
                if signal is None or boundary not in state["index"]:
                    continue
                candidates.append((signal["strength"], state["symbol"], state, signal))
            candidates.sort(reverse=True)
            gross = sum(position["notional"] for position in positions.values())
            for _, _, state, signal in candidates:
                direction = signal["direction"]
                raw = state["bars"][state["index"][boundary]].open
                stop_distance = float(config.stop_atr) * signal["atr"] / raw
                if stop_distance <= 0:
                    continue
                stop = raw - direction * float(config.stop_atr) * signal["atr"]
                entry = raw * (1.0 + float(config.slip)) if direction == 1 else (
                    raw * (1.0 - float(config.slip)))
                target = entry + direction * float(config.target_r) * abs(entry - stop)
                if stop <= 0 or target <= 0:
                    rejections["INVALID_STOP"] = rejections.get("INVALID_STOP", 0) + 1
                    continue
                plan = profile.position_plan(str(entry), str(stop),
                                             equity_usdt=str(equity_now),
                                             gross_notional=str(gross))
                if not plan["accepted"]:
                    rejections[plan["reason"]] = rejections.get(plan["reason"], 0) + 1
                    continue
                notional = float(plan["notional_usdt"])
                entry_fee = notional * float(config.fee)
                cash -= entry_fee
                positions[state["symbol"]] = {
                    "direction": direction,
                    "entry_ms": boundary,
                    "exit_ms": boundary + config.hold_hours * HOUR,
                    "entry": entry,
                    "raw": raw,
                    "stop": stop,
                    "target": target,
                    "atr": signal["atr"],
                    "notional": notional,
                    "entry_fee": entry_fee,
                    "last_mark": entry,
                }
                gross += notional

        # 3. intrabar stop/target scan; stop wins ties (conservative)
        for state in list(states):
            position = positions.get(state["symbol"])
            if not position:
                continue
            bar_index = state["index"].get(boundary)
            if bar_index is None:
                continue
            bar = state["bars"][bar_index]
            direction = position["direction"]
            reason = fill = None
            if direction == 1:
                if bar.low <= position["stop"]:
                    reason, fill = "STOP", min(position["stop"], bar.open)
                elif bar.high >= position["target"]:
                    reason, fill = "TARGET", position["target"]
            else:
                if bar.high >= position["stop"]:
                    reason, fill = "STOP", max(position["stop"], bar.open)
                elif bar.low <= position["target"]:
                    reason, fill = "TARGET", position["target"]
            if reason:
                position["exit_ms"] = boundary + HOUR
                trade = _close_position(state, position, fill, reason, config)
                cash += trade["gross_pnl"] + trade["funding_pnl"] - (
                    trade["fees"] - position["entry_fee"])
                trades.append(trade)
                del positions[state["symbol"]]

        # 4. mark at the end of the bar
        marked = _marked_equity(states, cash, positions, boundary, config)
        if marked <= 0:
            marked = 1e-9
            ruin = True
            positions.clear()
        peak = max(peak, marked)
        curve.append((boundary + HOUR, marked))
        boundary += HOUR

    # 5. close leftovers at the last available close
    for state in list(states):
        position = positions.pop(state["symbol"], None)
        if not position:
            continue
        bar_index = max((index for index, bar in enumerate(state["bars"])
                         if bar.open_ms < end), default=len(state["bars"]) - 1)
        trade = _close_position(state, position, state["bars"][bar_index].close, "END", config)
        cash += trade["gross_pnl"] + trade["funding_pnl"] - (
            trade["fees"] - position["entry_fee"])
        trades.append(trade)

    if cash <= 0:
        cash = 1e-9
        ruin = True
    if not curve or curve[-1][1] != cash:
        curve.append((max(curve[-1][0] if curve else start, end), cash))
    return summarized(name, trades, curve, initial, rejections, ruin)


def summarize_curve(curve, initial):
    peak, drawdown = initial, 0.0
    for _, value in curve:
        peak = max(peak, value)
        drawdown = max(drawdown, (peak - value) / peak if peak > 0 else 0.0)
    return 100.0 * drawdown


def summarized(name, trades, curve, initial, rejections=None, ruin=False):
    pnl = curve[-1][1] - initial if curve else 0.0
    wins = sum(1 for trade in trades if trade["pnl"] > 0)
    daily = {}
    for timestamp, value in curve:
        daily[(timestamp // DAY) * DAY] = value
    ordered = sorted(daily)
    returns = [daily[b] / daily[a] - 1 for a, b in zip(ordered, ordered[1:])
               if daily[a] > 0 and daily[b] > 0]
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
        "max_drawdown_pct": summarize_curve(curve, initial),
        "sharpe_daily_annualized": sharpe,
        "funding": sum(trade["funding_pnl"] for trade in trades),
        "fees": sum(trade["fees"] for trade in trades),
        "long_trades": sum(1 for trade in trades if trade["direction"] == 1),
        "short_trades": sum(1 for trade in trades if trade["direction"] == -1),
        "exits": _counts(trade["reason"] for trade in trades),
        "rejections": rejections or {},
        "ruin": ruin,
        "equity_curve": curve,
        "ledger": trades,
    }


def _counts(values):
    output = {}
    for value in values:
        output[value] = output.get(value, 0) + 1
    return output


def simulate_static(states, config, phase, direction=1):
    """Equal-weight buy-and-hold (or short-and-hold) control over one phase."""
    name, start, end = phase
    if not states:
        raise ValueError("At least one state is required")
    if direction not in (-1, 1):
        raise ValueError("direction must be -1 or 1")
    initial = float(config.initial)
    per_symbol = initial / len(states)
    fee = float(config.fee)
    slip = float(config.slip)
    cash = initial
    positions = {}
    curve = []
    for state in states:
        entry_index = bisect_left([bar.open_ms for bar in state["bars"]], start)
        if entry_index >= len(state["bars"]):
            continue
        bar = state["bars"][entry_index]
        entry = bar.open * (1.0 + slip) if direction == 1 else bar.open * (1.0 - slip)
        cash -= per_symbol * fee
        positions[state["symbol"]] = {
            "direction": direction,
            "entry_ms": bar.open_ms,
            "exit_ms": None,
            "entry": entry,
            "stop": None,
            "target": None,
            "notional": per_symbol,
            "entry_fee": per_symbol * fee,
            "last_mark": entry,
        }
    boundary = ((start + HOUR - 1) // HOUR) * HOUR
    while boundary < end:
        marked = cash
        for state in states:
            position = positions.get(state["symbol"])
            if not position:
                continue
            marked += _mark_value(state, position, boundary, config)
        curve.append((boundary + HOUR, max(marked, 1e-9)))
        boundary += HOUR
    for state in states:
        position = positions.get(state["symbol"])
        if not position:
            continue
        last = max((bar for bar in state["bars"] if bar.open_ms < end),
                   key=lambda bar: bar.open_ms, default=None)
        if last is None:
            continue
        position["exit_ms"] = last.close_ms
        cash += _close_position(state, position, last.close, "END", config)["pnl"]
        cash += position["entry_fee"]
    if not curve or curve[-1][1] != cash:
        curve.append((max(curve[-1][0] if curve else start, end), max(cash, 1e-9)))
    return summarized(name, [], curve, initial)


def run(datasets, config=None, profile=None, regime_bars=None, phases=None):
    """Simulate every phase independently and aggregate the full window."""
    config = config or Config()
    profile = profile or CapitalProfile()
    if not datasets:
        raise ValueError("At least one dataset is required")
    symbols = [data.symbol for data in datasets]
    if len(set(symbols)) != len(symbols):
        raise ValueError("Duplicate symbols are not allowed")
    if phases is None:
        start = max(data.bars[0].open_ms for data in datasets)
        end = min(data.bars[-1].close_ms for data in datasets)
        phases = [("full", start, end)]
    states = prepare_states(datasets, config, regime_bars)
    results = {phase[0]: simulate_phase(states, config, profile, phase)
               for phase in phases}
    return {"config": config, "phases": phases, "results": results}
