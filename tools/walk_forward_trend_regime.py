"""Walk-forward evaluation for the hourly trend long/short research model.

The runner loads explicit 1h caches, builds purged rolling windows, selects
parameters on each train window only, then evaluates the selected configuration
on the next test window. It reports 2x/3x cost stress, an equal-weight
buy-and-hold benchmark and an always-short control. It never downloads data,
sends messages or places orders.

Example:
    .venv/bin/python tools/walk_forward_trend_regime.py \
        data/trend-regime-1h/BTCUSDT.json \
        data/trend-regime-1h/ETHUSDT.json \
        data/trend-regime-1h/SOLUSDT.json \
        --output data/walk-forward-trend-regime.json
"""

import argparse
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
import json

from signaltrading import trend_regime, walk_forward
from signaltrading import capital_profile as capital_profile_module
from signaltrading.capital_profile import CapitalProfile
from signaltrading.session_vwap_expanded import atomic_json, record_file
from signaltrading.walk_forward import DAY, HOUR


PROFILE = "walk-forward-trend-regime-1"
COMPACT_KEYS = ("trades", "wins", "win_pct", "pnl", "return_pct",
                "max_drawdown_pct", "funding", "fees", "long_trades",
                "short_trades", "exits", "rejections", "ruin")


def default_grid():
    return [
        {"ema_hours": ema, "hold_hours": hold, "stop_atr": stop,
         "target_r": "3.0"}
        for ema in (168, 336, 720)
        for hold in (24, 48, 72)
        for stop in ("2.0", "3.0")
    ]


def compact(result):
    return {key: result[key] for key in COMPACT_KEYS if key in result}


def load_cache(path):
    try:
        payload = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read cache {path}: {exc}") from exc
    return trend_regime.dataset_from_dict(payload, strict=False), payload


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
    allowed = set(trend_regime.DEFAULT_CONFIG)
    for item in value:
        unknown = set(item) - allowed
        if unknown:
            parser.error(f"Unknown grid parameter(s): {', '.join(sorted(unknown))}")
    return value


def common_range(datasets, warmup_hours):
    start = max(data.bars[0].open_ms for data in datasets) + warmup_hours * HOUR
    end = min(data.bars[-1].close_ms for data in datasets)
    start, end = ((start + HOUR - 1) // HOUR) * HOUR, (end // HOUR) * HOUR
    if end <= start:
        raise ValueError("Datasets do not share a usable window")
    return start, end


def setup_cost(config, multiple):
    factor = D(multiple)
    return replace(config, fee=config.fee * factor, slip=config.slip * factor)


def diagnostics(folds):
    """Aggregate test-ledger costs and exit mix for honest attribution."""
    trades = [trade for fold in folds if fold.get("test")
              for trade in fold["test"].get("ledger", [])]
    wins = sum(1 for trade in trades if trade["pnl"] > 0)
    exits = {}
    for trade in trades:
        exits[trade["reason"]] = exits.get(trade["reason"], 0) + 1
    return {
        "trades": len(trades),
        "wins": wins,
        "win_pct": 100.0 * wins / len(trades) if trades else 0.0,
        "long_trades": sum(1 for trade in trades if trade["direction"] == 1),
        "short_trades": sum(1 for trade in trades if trade["direction"] == -1),
        "gross_pnl_usdt": sum(trade["gross_pnl"] for trade in trades),
        "funding_pnl_usdt": sum(trade["funding_pnl"] for trade in trades),
        "fees_usdt": sum(trade["fees"] for trade in trades),
        "net_pnl_usdt": sum(trade["pnl"] for trade in trades),
        "exits": exits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("caches", nargs="+", type=Path,
                        help="1h trend-regime caches, one symbol each")
    parser.add_argument("--output", type=Path, required=True,
                        help="new JSON report; existing files are never overwritten")
    parser.add_argument("--train-days", type=int, default=90)
    parser.add_argument("--test-days", type=int, default=30)
    parser.add_argument("--step-days", type=int, default=30)
    parser.add_argument("--embargo-hours", type=int, default=72)
    parser.add_argument("--grid", default=json.dumps(default_grid()),
                        help="JSON array of parameter overrides")
    parser.add_argument("--base-config", default="{}",
                        help="JSON object merged into trend_regime.DEFAULT_CONFIG")
    parser.add_argument("--direction-mode", default="long_short",
                        choices=trend_regime.DIRECTION_MODES)
    parser.add_argument("--no-regime-filter", action="store_true")
    parser.add_argument("--min-trades", type=int, default=8,
                        help="minimum train trades for a candidate to be scorable")
    parser.add_argument("--dd-penalty", type=float, default=0.5)
    parser.add_argument("--capital-vnd", type=int, default=10_000_000)
    parser.add_argument("--vnd-per-usdt", default="26300")
    parser.add_argument("--risk-per-trade", default="0.005")
    parser.add_argument("--max-drawdown", default="0.10")
    parser.add_argument("--bootstrap-blocks", type=int, default=7)
    parser.add_argument("--bootstrap-samples", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--min-gate-folds", type=int, default=3)
    parser.add_argument("--min-gate-trades", type=int, default=30)
    parser.add_argument("--min-gate-return-pct", type=float, default=0.0)
    parser.add_argument("--max-gate-dd-pct", type=float, default=15.0)
    parser.add_argument("--min-positive-fold-pct", type=float, default=60.0)
    parser.add_argument("--min-bootstrap-lower-daily-pct", type=float, default=0.0)
    parser.add_argument("--min-stress-2x-return-pct", type=float, default=0.0)
    parser.add_argument("--max-top-fold-share", type=float, default=0.5)
    parser.add_argument("--min-benchmark-excess-pct", type=float, default=0.0)
    parser.add_argument("--max-benchmark-dd-ratio", type=float, default=1.0)
    parser.add_argument("--min-bootstrap-excess-lower-daily-pct", type=float,
                        default=0.0)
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

    try:
        profile = CapitalProfile(
            capital_vnd=args.capital_vnd,
            vnd_per_usdt=D(args.vnd_per_usdt),
            risk_per_trade=D(args.risk_per_trade),
            max_drawdown=D(args.max_drawdown))
    except (ValueError, ArithmeticError) as exc:
        parser.error(str(exc))

    base = parse_object(args.base_config, "--base-config", parser)
    base.update({
        "initial": str(profile.capital_usdt),
        "direction_mode": args.direction_mode,
        "regime_filter": not args.no_regime_filter,
    })
    grid = parse_grid(args.grid, parser)
    try:
        configs = [trend_regime.Config.from_mapping({**base, **candidate})
                   for candidate in grid]
    except (ValueError, TypeError) as exc:
        parser.error(f"Invalid grid or base config: {exc}")

    loaded = []
    try:
        for cache in args.caches:
            dataset, payload = load_cache(cache)
            loaded.append((cache, dataset, payload))
    except ValueError as exc:
        parser.error(str(exc))
    datasets = [dataset for _, dataset, _ in loaded]
    if len({data.symbol for data in datasets}) != len(datasets):
        parser.error("Duplicate symbols across caches")
    by_symbol = {data.symbol: data for data in datasets}
    if "BTCUSDT" not in by_symbol:
        parser.error("BTCUSDT is required as the regime reference")
    btc = by_symbol["BTCUSDT"]

    warmup_hours = max(
        max(config.ema_hours + config.atr_hours for config in configs),
        max(config.regime_ema_hours + config.regime_slope_hours for config in configs),
        max(config.momentum_hours for config in configs)) + 24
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
          f"step={args.step_days}d embargo={args.embargo_hours}h "
          f"capital={profile.capital_usdt:.2f} USDT")
    print(f"direction_mode={args.direction_mode} regime_filter={not args.no_regime_filter}")

    state_cache = {}

    def states_for(config):
        key = config
        if key not in state_cache:
            state_cache[key] = trend_regime.prepare_states(datasets, config, btc.bars)
        return state_cache[key]

    folds = []
    for window in windows:
        candidates = []
        for candidate, config in zip(grid, configs):
            train = trend_regime.simulate_phase(
                states_for(config), config, profile,
                ("train", window.train_start, window.train_end))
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

        selected = trend_regime.Config.from_mapping({**base, **best["key"]})
        states = states_for(selected)
        test = trend_regime.simulate_phase(
            states, selected, profile, ("test", window.test_start, window.test_end))
        record.update({
            "selected": best["key"],
            "train_score": best["score"],
            "train": compact(best["result"]),
            "test": test,
            "stress_2x": trend_regime.simulate_phase(
                states_for(setup_cost(selected, 2)), setup_cost(selected, 2), profile,
                ("stress_2x", window.test_start, window.test_end)),
            "stress_3x": trend_regime.simulate_phase(
                states_for(setup_cost(selected, 3)), setup_cost(selected, 3), profile,
                ("stress_3x", window.test_start, window.test_end)),
            "benchmark": trend_regime.simulate_static(
                states, selected, ("benchmark", window.test_start, window.test_end),
                direction=1),
            "control_short": compact(trend_regime.simulate_static(
                states, selected, ("control_short", window.test_start, window.test_end),
                direction=-1)),
        })
        folds.append(record)
        control = record["control_short"]["return_pct"]
        print(f"  fold {window.fold}: selected={best['key']} "
              f"train={best['result']['return_pct']:+.2f}%/{best['result']['trades']}t "
              f"test={test['return_pct']:+.2f}%/{test['trades']}t "
              f"dd={test['max_drawdown_pct']:.2f}% "
              f"bench={record['benchmark']['return_pct']:+.2f}% "
              f"short={control:+.2f}%")

    evaluated = [fold for fold in folds if fold.get("test")]
    if evaluated:
        summary = walk_forward.summarize_folds(
            folds, initial=float(profile.capital_usdt),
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
        gates = [{"name": "evaluated_folds", "passed": False, "value": 0, "limit": 1}]

    eligible = walk_forward.promotion_eligible(gates)
    if summary:
        print(f"summary folds={summary['folds']} trades={summary['trades']} "
              f"return={summary['compound_return_pct']:+.2f}% "
              f"dd={summary['max_drawdown_pct']:.2f}% "
              f"positive_folds={summary['positive_fold_pct']:.1f}% "
              f"stress2x={summary['stress_2x_return_pct']} "
              f"benchmark={summary['benchmark_return_pct']} "
              f"excess={summary['benchmark_excess_pct']}")
        diag = diagnostics(folds)
        print(f"diagnostics trades={diag['trades']} win={diag['win_pct']:.1f}% "
              f"gross={diag['gross_pnl_usdt']:+.2f} funding={diag['funding_pnl_usdt']:+.2f} "
              f"fees={diag['fees_usdt']:.2f} net={diag['net_pnl_usdt']:+.2f} USDT")
    print("promotion gates")
    for gate in gates:
        print(f"  {'PASS' if gate['passed'] else 'FAIL'} {gate['name']:34s} "
              f"value={gate['value']} limit={gate['limit']}")
    print(f"promotion_eligible={eligible}")

    report = {
        "profile": PROFILE,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "status": "EXPLORATORY_WALK_FORWARD",
        "execution_eligible": False,
        "capital_profile": profile.summary(),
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
            "direction_mode": args.direction_mode,
            "regime_filter": not args.no_regime_filter,
            "bootstrap_blocks": args.bootstrap_blocks,
            "bootstrap_samples": args.bootstrap_samples,
            "bootstrap_seed": args.seed,
        },
        "data": {
            "symbols": [data.symbol for data in datasets],
            "start": start,
            "end": end,
            "warmup_hours": warmup_hours,
            "bars": {data.symbol: len(data.bars) for data in datasets},
            "funding_records": {data.symbol: len(data.funding) for data in datasets},
            "cache_gaps": {payload["symbol"]: payload.get("hourly_gaps")
                           for _, _, payload in loaded},
            "cache_files": [record_file(cache) for cache, _, _ in loaded],
        },
        "folds": folds,
        "summary": summary,
        "diagnostics": diagnostics(folds),
        "gates": gates,
        "promotion_eligible": eligible,
        "code": {
            "trend_regime": record_file(Path(trend_regime.__file__)),
            "capital_profile": record_file(Path(capital_profile_module.__file__)),
            "walk_forward": record_file(Path(walk_forward.__file__)),
            "runner": record_file(Path(__file__)),
        },
        "caveats": [
            "Walk-forward reduces, but does not remove, selection and regime bias.",
            "Hourly OHLC cannot resolve intrabar path; stop wins ties and gaps fill at the open.",
            "Funding is settled from historical rates but exchange/margin rules can change.",
            "The 10M VND account is small; minimum notional and fees can reject trades.",
            "Forward paper trading and an execution/risk specification are still required.",
            "Not investment advice and not eligible for live trading.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(args.output, report)
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
