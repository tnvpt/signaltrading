"""Purged rolling walk-forward evaluation and promotion gates.

This module is deliberately strategy-agnostic. It builds train/test windows,
selects a candidate on the train window only, aggregates test results, runs a
block bootstrap and applies explicit promotion gates. It never downloads data,
places orders or treats a positive backtest as proof of a durable edge.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import mean
import random

DAY = 86_400_000
HOUR = 3_600_000


@dataclass(frozen=True)
class Window:
    """One train/test fold; all intervals are [start, end) in UTC milliseconds."""

    fold: int
    train_start: int
    train_end: int
    test_start: int
    test_end: int


def rolling_windows(start, end, train, test, step, embargo=0):
    """Build purged rolling windows.

    train and test are durations in milliseconds; step moves the train start.
    The test window begins embargo milliseconds after the train window ends.
    No window is returned unless the whole test interval fits inside [start,end).
    """
    values = (start, end, train, test, step, embargo)
    if any(type(value) is not int for value in values):
        raise ValueError("Window arguments must be integer milliseconds")
    if end <= start:
        raise ValueError("End must be after start")
    if min(train, test, step) <= 0 or embargo < 0:
        raise ValueError("train/test/step must be positive and embargo non-negative")

    windows = []
    cursor, fold = start, 0
    while True:
        train_start = cursor
        train_end = train_start + train
        test_start = train_end + embargo
        test_end = test_start + test
        if test_end > end:
            break
        windows.append(Window(fold, train_start, train_end, test_start, test_end))
        cursor += step
        fold += 1
    if not windows:
        raise ValueError("No complete walk-forward window fits inside the range")
    return windows


def _daily_marks(curve):
    """Last marked equity per UTC day, keyed by the day start in milliseconds."""
    daily = {}
    for timestamp, value in curve:
        daily[(timestamp // DAY) * DAY] = float(value)
    return daily


def daily_returns(curve, initial):
    """Last marked equity per UTC day, converted to simple daily returns."""
    if not curve:
        return []
    if float(initial) <= 0:
        raise ValueError("Initial equity must be positive")
    daily = _daily_marks(curve)
    previous, returns = float(initial), []
    for day in sorted(daily):
        value = daily[day]
        if value <= 0 or previous <= 0:
            raise ValueError("Equity must remain positive")
        returns.append(value / previous - 1.0)
        previous = value
    return returns


def daily_excess_returns(curve, benchmark, initial):
    """Daily strategy minus benchmark returns on days both curves mark equity.

    Only common days are compared, so a benchmark that misses a mark is reported
    as missing evidence rather than silently counted as zero.
    """
    if not curve or not benchmark:
        return []
    if float(initial) <= 0:
        raise ValueError("Initial equity must be positive")
    strategy_marks, benchmark_marks = _daily_marks(curve), _daily_marks(benchmark)
    previous_strategy, previous_benchmark = float(initial), float(initial)
    excess = []
    for day in sorted(set(strategy_marks) & set(benchmark_marks)):
        strategy_value = strategy_marks[day]
        benchmark_value = benchmark_marks[day]
        if min(strategy_value, benchmark_value,
               previous_strategy, previous_benchmark) <= 0:
            raise ValueError("Equity must remain positive")
        excess.append((strategy_value / previous_strategy - 1.0)
                      - (benchmark_value / previous_benchmark - 1.0))
        previous_strategy, previous_benchmark = strategy_value, benchmark_value
    return excess


def chain_curves(curves, initial):
    """Chain independent fold curves (each starting at the same initial equity)."""
    if float(initial) <= 0:
        raise ValueError("Initial equity must be positive")
    equity, output = float(initial), []
    for curve in curves:
        if not curve:
            continue
        for timestamp, value in curve:
            value = float(value)
            if value <= 0:
                raise ValueError("Equity must remain positive")
            output.append((timestamp, equity * value / float(initial)))
        equity = equity * float(curve[-1][1]) / float(initial)
    return output


def max_drawdown(curve, initial=None):
    """Maximum peak-to-trough drawdown in percent, optionally including initial."""
    if not curve:
        return 0.0
    peak = float(initial) if initial is not None else float(curve[0][1])
    worst = 0.0
    for _, value in curve:
        value = float(value)
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return 100.0 * worst


def objective(result, min_trades=5, dd_penalty=0.5):
    """Default selection score: net return penalised by marked drawdown."""
    trades = int(result.get("trades", 0))
    if trades < min_trades:
        return float("-inf")
    return (float(result.get("return_pct", 0.0))
            - float(dd_penalty) * float(result.get("max_drawdown_pct", 0.0)))


def select_best(candidates, min_trades=5, dd_penalty=0.5):
    """Select the highest train score; all candidates remain in the audit table."""
    scored = [{"key": key, "score": objective(result, min_trades, dd_penalty),
               "result": result} for key, result in candidates]
    if not scored:
        raise ValueError("At least one candidate is required")
    best = max(scored, key=lambda row: row["score"])
    return best, scored


def block_bootstrap_lower(values, block=7, samples=2000, confidence=0.95, seed=0):
    """Lower confidence bound of the mean using a circular block bootstrap.

    Returns None when the sample is too short for at least two complete blocks;
    callers must report INSUFFICIENT_EVIDENCE rather than treating it as zero.
    """
    values = [float(value) for value in values]
    if block < 1 or samples < 1 or not 0 < confidence < 1:
        raise ValueError("Invalid bootstrap configuration")
    if len(values) < 2 * block:
        return None
    rng = random.Random(seed)
    means = []
    for _ in range(samples):
        draw = []
        while len(draw) < len(values):
            start = rng.randrange(len(values))
            draw.extend(values[(start + offset) % len(values)] for offset in range(block))
        means.append(mean(draw[:len(values)]))
    means.sort()
    index = min(len(means) - 1, max(0, int((1.0 - confidence) * len(means))))
    return means[index]


def _compound_return(curves, initial):
    chained = chain_curves(curves, initial)
    if not chained:
        return 0.0, chained
    return 100.0 * (chained[-1][1] / float(initial) - 1.0), chained


def summarize_folds(folds, initial=10000.0, bootstrap_block=7,
                    bootstrap_samples=2000, seed=0):
    """Aggregate evaluated folds into one evidence table.

    Each fold must contain a ``test`` result with trades, pnl, return_pct,
    max_drawdown_pct and equity_curve. Stress/benchmark results are optional.
    """
    evaluated = [fold for fold in folds if fold.get("test")]
    if not evaluated:
        raise ValueError("At least one evaluated fold is required")

    test_curves = [fold["test"]["equity_curve"] for fold in evaluated]
    compound, chained = _compound_return(test_curves, initial)
    returns = []
    for fold in evaluated:
        returns.extend(daily_returns(fold["test"]["equity_curve"], initial))

    stress = {}
    stress_curves = {}
    for name in ("stress_2x", "stress_3x", "benchmark"):
        curves = [fold[name]["equity_curve"] for fold in evaluated if fold.get(name)]
        if len(curves) == len(evaluated):
            stress_curves[name] = curves
            stress[name] = _compound_return(curves, initial)[0]
        else:
            stress[name] = None

    benchmark_curve = stress_curves.get("benchmark")
    benchmark_drawdown = (max_drawdown(chain_curves(benchmark_curve, initial), initial)
                          if benchmark_curve else None)
    benchmark_daily = ([value for fold in evaluated
                        for value in daily_returns(fold["benchmark"]["equity_curve"], initial)]
                       if benchmark_curve else [])
    excess_daily = ([value for fold in evaluated
                     for value in daily_excess_returns(
                         fold["test"]["equity_curve"],
                         fold["benchmark"]["equity_curve"], initial)]
                    if benchmark_curve else [])
    excess = (compound - stress["benchmark"]
              if stress["benchmark"] is not None else None)
    excess_lower = (block_bootstrap_lower(excess_daily, block=bootstrap_block,
                                          samples=bootstrap_samples, seed=seed)
                    if benchmark_curve else None)

    pnls = [float(fold["test"]["pnl"]) for fold in evaluated]
    total_pnl = sum(pnls)
    top_share = max(pnls) / total_pnl if total_pnl > 0 else None
    fold_returns = [float(fold["test"]["return_pct"]) for fold in evaluated]
    wins = sum(int(fold["test"].get("wins", 0)) for fold in evaluated)
    trades = sum(int(fold["test"].get("trades", 0)) for fold in evaluated)
    lower = block_bootstrap_lower(returns, block=bootstrap_block,
                                  samples=bootstrap_samples, seed=seed)

    return {
        "folds": len(evaluated),
        "skipped_folds": len(folds) - len(evaluated),
        "trades": trades,
        "wins": wins,
        "win_pct": 100.0 * wins / trades if trades else 0.0,
        "total_pnl": total_pnl,
        "compound_return_pct": compound,
        "max_drawdown_pct": max_drawdown(chained, initial),
        "positive_folds": sum(1 for value in fold_returns if value > 0),
        "positive_fold_pct": (100.0 * sum(1 for value in fold_returns if value > 0)
                              / len(fold_returns) if fold_returns else 0.0),
        "fold_returns_pct": fold_returns,
        "best_fold_return_pct": max(fold_returns) if fold_returns else 0.0,
        "worst_fold_return_pct": min(fold_returns) if fold_returns else 0.0,
        "top_fold_share": top_share,
        "daily_observations": len(returns),
        "bootstrap_lower_daily_pct": lower * 100.0 if lower is not None else None,
        "stress_2x_return_pct": stress["stress_2x"],
        "stress_3x_return_pct": stress["stress_3x"],
        "benchmark_return_pct": stress["benchmark"],
        "benchmark_max_drawdown_pct": benchmark_drawdown,
        "benchmark_daily_observations": len(benchmark_daily),
        "excess_daily_observations": len(excess_daily),
        "benchmark_excess_pct": excess,
        "bootstrap_lower_excess_daily_pct": (excess_lower * 100.0
                                             if excess_lower is not None else None),
    }


@dataclass(frozen=True)
class Thresholds:
    """Governance minima; these are rejection rules, not profit guarantees."""

    min_folds: int = 3
    min_trades: int = 30
    min_compound_return_pct: float = 0.0
    max_drawdown_pct: float = 15.0
    min_positive_fold_pct: float = 60.0
    min_bootstrap_observations: int = 14
    min_bootstrap_lower_daily_pct: float = 0.0
    min_stress_2x_return_pct: float = 0.0
    max_top_fold_share: float = 0.5
    min_benchmark_excess_pct: float = 0.0
    max_benchmark_dd_ratio: float = 1.0
    min_bootstrap_lower_excess_daily_pct: float = 0.0

    def __post_init__(self):
        if min(self.min_folds, self.min_trades,
               self.min_bootstrap_observations) < 0:
            raise ValueError("Count thresholds must be non-negative")
        if not 0 <= self.max_top_fold_share <= 1:
            raise ValueError("max_top_fold_share must be in [0, 1]")
        if self.max_benchmark_dd_ratio <= 0:
            raise ValueError("max_benchmark_dd_ratio must be positive")


def promotion_gates(summary, thresholds=None):
    """Return an auditable pass/fail table for the research promotion gate."""
    thresholds = thresholds or Thresholds()
    checks = []

    def check(name, passed, value, limit):
        checks.append({"name": name, "passed": bool(passed),
                       "value": value, "limit": limit})

    check("fold_count", summary["folds"] >= thresholds.min_folds,
          summary["folds"], thresholds.min_folds)
    check("trade_count", summary["trades"] >= thresholds.min_trades,
          summary["trades"], thresholds.min_trades)
    check("compound_return_pct",
          summary["compound_return_pct"] > thresholds.min_compound_return_pct,
          summary["compound_return_pct"], thresholds.min_compound_return_pct)
    check("max_drawdown_pct",
          summary["max_drawdown_pct"] <= thresholds.max_drawdown_pct,
          summary["max_drawdown_pct"], thresholds.max_drawdown_pct)
    check("positive_fold_pct",
          summary["positive_fold_pct"] >= thresholds.min_positive_fold_pct,
          summary["positive_fold_pct"], thresholds.min_positive_fold_pct)
    check("bootstrap_observations",
          summary["daily_observations"] >= thresholds.min_bootstrap_observations,
          summary["daily_observations"], thresholds.min_bootstrap_observations)
    lower = summary["bootstrap_lower_daily_pct"]
    check("bootstrap_lower_daily_pct",
          lower is not None and lower > thresholds.min_bootstrap_lower_daily_pct,
          lower, thresholds.min_bootstrap_lower_daily_pct)
    stress = summary["stress_2x_return_pct"]
    check("stress_2x_return_pct",
          stress is not None and stress > thresholds.min_stress_2x_return_pct,
          stress, thresholds.min_stress_2x_return_pct)
    share = summary["top_fold_share"]
    check("top_fold_share",
          share is not None and share <= thresholds.max_top_fold_share,
          share, thresholds.max_top_fold_share)
    excess = summary.get("benchmark_excess_pct")
    check("benchmark_excess_pct",
          excess is not None and excess > thresholds.min_benchmark_excess_pct,
          excess, thresholds.min_benchmark_excess_pct)
    benchmark_dd = summary.get("benchmark_max_drawdown_pct")
    ratio = (summary["max_drawdown_pct"] / benchmark_dd
             if benchmark_dd not in (None, 0) else None)
    dd_ok = (benchmark_dd == 0 and summary["max_drawdown_pct"] == 0
             if benchmark_dd == 0
             else ratio is not None and ratio <= thresholds.max_benchmark_dd_ratio)
    check("benchmark_dd_ratio", benchmark_dd is not None and dd_ok,
          ratio, thresholds.max_benchmark_dd_ratio)
    excess_lower = summary.get("bootstrap_lower_excess_daily_pct")
    check("bootstrap_lower_excess_daily_pct",
          excess_lower is not None
          and excess_lower > thresholds.min_bootstrap_lower_excess_daily_pct,
          excess_lower, thresholds.min_bootstrap_lower_excess_daily_pct)
    return checks


def promotion_eligible(gates):
    return bool(gates) and all(gate["passed"] for gate in gates)


def utc_text(milliseconds):
    return datetime.fromtimestamp(milliseconds / 1000, timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")
