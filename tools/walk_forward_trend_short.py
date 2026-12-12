"""Walk-forward evaluation for the causal hourly trend-short research model.

The runner verifies explicit ``symbol_backtest`` caches, builds purged rolling
train/test windows, selects parameters on each train window only, then evaluates
the selected configuration on the following test window. It reports cost stress,
an always-short control and explicit promotion gates. It never downloads data,
sends messages or places orders.

Example:
    .venv/bin/python tools/walk_forward_trend_short.py \
        data/roi60-BTCUSDT data/roi60-ETHUSDT data/roi60-SOLUSDT data/roi60-BNBUSDT \
        --output data/walk-forward-trend-short.json
"""

import argparse
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
import json

from signaltrading import trend_short, walk_forward
from signaltrading.session_vwap_expanded import atomic_json, record_file
from signaltrading.walk_forward import DAY, HOUR

try:  # script execution vs. ``python -m tools...`` / test import
    from tools.backtest_trend_short import load_cache, serialise
except ImportError:  # pragma: no cover - exercised by the CLI entry point
    from backtest_trend_short import load_cache, serialise


PROFILE = "walk-forward-trend-short-1"
DEFAULT_GRID = [
    {"ema_hours": 24, "hold_hours": 24},
    {"ema_hours": 24, "hold_hours": 36},
    {"ema_hours": 48, "hold_hours": 24},
    {"ema_hours": 48, "hold_hours": 36},
    {"ema_hours": 48, "hold_hours": 48},
    {"ema_hours": 72, "hold_hours": 36},
    {"ema_hours": 72, "hold_hours": 48},
]
COMPACT_KEYS = ("trades", "wins", "win_pct", "pnl", "return_pct",
                "max_drawdown_pct", "funding", "exits")


def compact(result):
    return {key: result[key] for key in COMPACT_KEYS if key in result}


def make_config(base, candidate):
    return trend_short.Config.from_mapping({**base, **candidate})


def run_window(datasets, config, name, start, end):
    states = trend_short.prepare_states(datasets, config)
    return trend_short.simulate_phase(states, config, (name, start, end))


def setup_cost(config, multiple):
    factor = D(multiple)
    return replace(config, fee=config.fee * factor, slip=config.slip * factor)


def parse_object(text, label, parser):
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        parser.error(f"Invalid {label} JSON: {exc}")
    if not isinstance(value, dict):
        parser.error(f"{label} must be a JSON object")
    return value


def parse_grid(text, parser):
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        parser.error(f"Invalid --grid JSON: {exc}")
    if not isinstance(value, list) or not value:
        parser.error("--grid must be a non-empty JSON array")
    if not all(isinstance(item, dict) for item in value):
        parser.error("Every --grid item must be a JSON object")
    allowed = set(trend_short.DEFAULT_CONFIG)
    for item in value:
        unknown = set(item) - allowed
        if unknown:
            parser.error(f"Unknown grid parameter(s): {', '.join(sorted(unknown))}")
    return value


def common_range(datasets, warmup_hours):
    start = max(data.bars[0].open_ms for data in datasets) + warmup_hours * HOUR
    end = min(data.bars[-1].close_ms for data in datasets)
    start, end = (start // HOUR) * HOUR, (end // HOUR) * HOUR
    if end <= start:
        raise ValueError("Datasets do not share a usable window")
    return start, end


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("caches", nargs="+", type=Path,
                        help="symbol_backtest caches, one symbol each")
    parser.add_argument("--output", type=Path, required=True,
                        help="new JSON report; existing files are never overwritten")
    parser.add_argument("--train-days", type=int, default=21,
                        help="train window length in days (default 21)")
    parser.add_argument("--test-days", type=int, default=7,
                        help="test window length in days (default 7)")
    parser.add_argument("--step-days", type=int, default=7,
                        help="train-start roll step in days (default 7)")
    parser.add_argument("--embargo-hours", type=int, default=36,
                        help="purge/embargo between train and test (default 36h)")
    parser.add_argument("--grid", default=json.dumps(DEFAULT_GRID),
                        help="JSON array of parameter overrides")
    parser.add_argument("--base-config", default="{}",
                        help="JSON object merged into trend_short.DEFAULT_CONFIG")
    parser.add_argument("--min-trades", type=int, default=5,
                        help="minimum train trades for a candidate to be scorable")
    parser.add_argument("--dd-penalty", type=float, default=0.5,
                        help="objective = return_pct - penalty * max_drawdown_pct")
    parser.add_argument("--no-benchmark", action="store_true",
                        help="skip the always-short control")
    parser.add_argument("--no-cost-stress", action="store_true",
                        help="skip 2x and 3x fee/slippage stress")
    parser.add_argument("--bootstrap-blocks", type=int, default=7,
                        help="daily returns per circular block (default 7)")
    parser.add_argument("--bootstrap-samples", type=int, default=2000,
                        help="bootstrap resamples (default 2000)")
    parser.add_argument("--seed", type=int, default=0, help="bootstrap seed")
    parser.add_argument("--min-gate-folds", type=int, default=3)
    parser.add_argument("--min-gate-trades", type=int, default=30)
    parser.add_argument("--min-gate-return-pct", type=float, default=0.0)
    parser.add_argument("--max-gate-dd-pct", type=float, default=15.0)
    parser.add_argument("--min-positive-fold-pct", type=float, default=60.0)
    parser.add_argument("--min-bootstrap-lower-daily-pct", type=float, default=0.0)
    parser.add_argument("--min-stress-2x-return-pct", type=float, default=0.0)
    parser.add_argument("--max-top-fold-share", type=float, default=0.5)
    parser.add_argument("--min-benchmark-excess-pct", type=float, default=0.0,
                        help="required return above the always-short control (default 0)")
    parser.add_argument("--max-benchmark-dd-ratio", type=float, default=1.0,
                        help="strategy drawdown / benchmark drawdown cap (default 1.0)")
    parser.add_argument("--min-bootstrap-excess-lower-daily-pct", type=float,
                        default=0.0,
                        help="bootstrap lower bound for daily excess vs benchmark (default 0)")
    args = parser.parse_args()

    if args.output.exists():
        parser.error("Output exists; preserve prior experiments and choose another path")
    for name in ("train_days", "test_days", "step_days"):
        if getattr(args, name) <= 0:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    if args.embargo_hours < 0:
        parser.error("--embargo-hours must be non-negative")
    if args.min_trades < 0:
        parser.error("--min-trades must be non-negative")
    if args.bootstrap_blocks < 1 or args.bootstrap_samples < 1:
        parser.error("Bootstrap blocks and samples must be positive")
    if args.max_benchmark_dd_ratio <= 0:
        parser.error("--max-benchmark-dd-ratio must be positive")

    base = parse_object(args.base_config, "--base-config", parser)
    grid = parse_grid(args.grid, parser)
    try:
        configs = [make_config(base, candidate) for candidate in grid]
    except (ValueError, TypeError) as exc:
        parser.error(f"Invalid grid or base config: {exc}")
    warmup_hours = max([config.ema_hours for config in configs] + [24]) + 1

    try:
        datasets = [load_cache(cache) for cache in args.caches]
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if len({data.symbol for data in datasets}) != len(datasets):
        parser.error("Duplicate symbols across caches")
    try:
        start, end = common_range(datasets, warmup_hours)
        windows = walk_forward.rolling_windows(
            start, end,
            train=args.train_days * DAY,
            test=args.test_days * DAY,
            step=args.step_days * DAY,
            embargo=args.embargo_hours * HOUR)
    except ValueError as exc:
        parser.error(str(exc))

    print(f"symbols={','.join(data.symbol for data in datasets)}")
    print(f"walk-forward {walk_forward.utc_text(start)} -> {walk_forward.utc_text(end)} "
          f"folds={len(windows)} train={args.train_days}d test={args.test_days}d "
          f"step={args.step_days}d embargo={args.embargo_hours}h")

    folds = []
    for window in windows:
        candidates = []
        for candidate, config in zip(grid, configs):
            train = run_window(datasets, config, "train",
                               window.train_start, window.train_end)
            candidates.append((candidate, train))
        best, scored = walk_forward.select_best(
            candidates, min_trades=args.min_trades, dd_penalty=args.dd_penalty)

        record = {
            "window": {
                "fold": window.fold,
                "train_start": window.train_start,
                "train_end": window.train_end,
                "test_start": window.test_start,
                "test_end": window.test_end,
            },
            "candidates": sorted(
                [{"params": row["key"], "score": row["score"],
                  **compact(row["result"])} for row in scored],
                key=lambda row: row["score"], reverse=True),
        }
        if best["score"] == float("-inf"):
            record["skipped"] = "NO_TRAIN_CANDIDATE"
            folds.append(record)
            print(f"  fold {window.fold}: skipped (no train candidate met min trades)")
            continue

        selected = make_config(base, best["key"])
        test = run_window(datasets, selected, "test",
                          window.test_start, window.test_end)
        record.update({
            "selected": best["key"],
            "train_score": best["score"],
            "train": compact(best["result"]),
            "test": serialise(test),
        })
        if not args.no_cost_stress:
            record["stress_2x"] = serialise(run_window(
                datasets, setup_cost(selected, 2), "stress_2x",
                window.test_start, window.test_end))
            record["stress_3x"] = serialise(run_window(
                datasets, setup_cost(selected, 3), "stress_3x",
                window.test_start, window.test_end))
        if not args.no_benchmark:
            record["benchmark"] = serialise(run_window(
                datasets, replace(selected, require_below_ema=False,
                                  require_24h_down=False, min_funding_24h=None),
                "benchmark", window.test_start, window.test_end))
        folds.append(record)
        print(f"  fold {window.fold}: selected={best['key']} "
              f"train={best['result']['return_pct']:+.2f}%/{best['result']['trades']}t "
              f"test={test['return_pct']:+.2f}%/{test['trades']}t "
              f"dd={test['max_drawdown_pct']:.2f}%")

    evaluated = [fold for fold in folds if fold.get("test")]
    if evaluated:
        summary = walk_forward.summarize_folds(
            folds, initial=float(trend_short.Config.from_mapping(base).initial),
            bootstrap_block=args.bootstrap_blocks,
            bootstrap_samples=args.bootstrap_samples, seed=args.seed)
        thresholds = walk_forward.Thresholds(
            min_folds=args.min_gate_folds,
            min_trades=args.min_gate_trades,
            min_compound_return_pct=args.min_gate_return_pct,
            max_drawdown_pct=args.max_gate_dd_pct,
            min_positive_fold_pct=args.min_positive_fold_pct,
            min_bootstrap_observations=2 * args.bootstrap_blocks,
            min_bootstrap_lower_daily_pct=args.min_bootstrap_lower_daily_pct,
            min_stress_2x_return_pct=args.min_stress_2x_return_pct,
            max_top_fold_share=args.max_top_fold_share,
            min_benchmark_excess_pct=args.min_benchmark_excess_pct,
            max_benchmark_dd_ratio=args.max_benchmark_dd_ratio,
            min_bootstrap_lower_excess_daily_pct=(
                args.min_bootstrap_excess_lower_daily_pct))
        gates = walk_forward.promotion_gates(summary, thresholds)
    else:
        summary = None
        gates = [{"name": "evaluated_folds", "passed": False,
                  "value": 0, "limit": 1}]

    eligible = walk_forward.promotion_eligible(gates)
    if summary:
        print(f"summary folds={summary['folds']} trades={summary['trades']} "
              f"return={summary['compound_return_pct']:+.2f}% "
              f"dd={summary['max_drawdown_pct']:.2f}% "
              f"positive_folds={summary['positive_fold_pct']:.1f}% "
              f"stress2x={summary['stress_2x_return_pct']} "
              f"benchmark={summary['benchmark_return_pct']} "
              f"excess={summary['benchmark_excess_pct']}")
    print("promotion gates")
    for gate in gates:
        print(f"  {'PASS' if gate['passed'] else 'FAIL'} {gate['name']:32s} "
              f"value={gate['value']} limit={gate['limit']}")
    print(f"promotion_eligible={eligible}")

    report = {
        "profile": PROFILE,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "status": "EXPLORATORY_WALK_FORWARD",
        "execution_eligible": False,
        "protocol": {
            "selection": "highest train objective only; test is never used for selection",
            "objective": "return_pct - dd_penalty * max_drawdown_pct",
            "train_days": args.train_days,
            "test_days": args.test_days,
            "step_days": args.step_days,
            "embargo_hours": args.embargo_hours,
            "min_train_trades": args.min_trades,
            "dd_penalty": args.dd_penalty,
            "grid": grid,
            "base_config": base,
            "bootstrap_blocks": args.bootstrap_blocks,
            "bootstrap_samples": args.bootstrap_samples,
            "bootstrap_seed": args.seed,
            "gates": {
                "min_benchmark_excess_pct": args.min_benchmark_excess_pct,
                "max_benchmark_dd_ratio": args.max_benchmark_dd_ratio,
                "min_bootstrap_lower_excess_daily_pct": (
                    args.min_bootstrap_excess_lower_daily_pct),
            },
        },
        "data": {
            "symbols": [data.symbol for data in datasets],
            "start": start,
            "end": end,
            "warmup_hours": warmup_hours,
            "bars": {data.symbol: len(data.bars) for data in datasets},
            "funding_records": {data.symbol: len(data.funding) for data in datasets},
        },
        "folds": folds,
        "summary": summary,
        "gates": gates,
        "promotion_eligible": eligible,
        "code": {
            "trend_short": record_file(Path(trend_short.__file__)),
            "walk_forward": record_file(Path(walk_forward.__file__)),
            "runner": record_file(Path(__file__)),
        },
        "caveats": [
            "Walk-forward reduces, but does not remove, selection and regime bias.",
            "The cached window is mostly bearish; compare against the always-short control.",
            "Forward paper trading and an execution/risk specification are still required.",
            "No liquidation, order-book depth, latency or exchange outage model is included.",
            "Not investment advice and not eligible for live trading.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(args.output, report)
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
