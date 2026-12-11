"""Backtest a causal hourly trend-short portfolio on cached Binance 1m data.

The runner reads explicit ``symbol_backtest`` caches, verifies their manifests,
simulates every registered development/validation/check split independently and
also reports the full window plus an always-short benchmark. It never downloads
data, sends Telegram messages or places orders.

Example:
    .venv/bin/python tools/backtest_trend_short.py data/roi60-BTCUSDT \
        data/roi60-ETHUSDT data/roi60-SOLUSDT data/roi60-BNBUSDT \
        --output data/trend-short-majors4.json
"""

import argparse
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
import json

from signaltrading import trend_short
from signaltrading.session_vwap_expanded import atomic_json, record_file, validate_funding
from signaltrading.symbol_backtest import read_json, validate_rows, verify_files


PROFILE = "trend-short-portfolio-1"
CACHE_KEYS = ("symbol", "start_ms", "end_ms", "warmup_start_ms", "periods", "tick")


def load_cache(cache):
    cache = Path(cache).resolve()
    dataset = read_json(cache / "dataset.json")
    missing = [key for key in CACHE_KEYS if key not in dataset]
    if missing:
        raise ValueError(f"Unsupported dataset (missing {', '.join(missing)}): {cache}")
    verify_files(dataset["manifest"])
    bars = validate_rows(read_json(dataset["candles"]), dataset["symbol"],
                         dataset["warmup_start_ms"], dataset["end_ms"])
    funding_rows = read_json(dataset["funding"])
    validate_funding(funding_rows, dataset["symbol"],
                     dataset["warmup_start_ms"], dataset["end_ms"])
    funding = [(row["fundingTime"], D(row["fundingRate"])) for row in funding_rows]
    periods = [(name, start, end) for name, start, end in dataset["periods"]]
    return trend_short.DataSet(dataset["symbol"], bars, funding, periods)


def serialise(result):
    curve = [[timestamp, value] for timestamp, value in result["equity_curve"]]
    ledger = [{key: (str(value) if isinstance(value, D) else value)
               for key, value in trade.items()} for trade in result["ledger"]]
    return {key: value for key, value in result.items()
            if key not in ("equity_curve", "ledger")} | {"equity_curve": curve, "ledger": ledger}


def benchmark(datasets, config, phases):
    """Always-short control with identical holding, stops, costs and funding."""
    values = {
        "ema_hours": config.ema_hours,
        "hold_hours": config.hold_hours,
        "stop_pct": config.stop_pct,
        "fee": config.fee,
        "slip": config.slip,
        "fraction": config.fraction,
        "initial": config.initial,
        "require_below_ema": False,
        "require_24h_down": False,
        "min_funding_24h": None,
    }
    return trend_short.run(datasets, trend_short.Config.from_mapping(values), phases)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("caches", nargs="+", type=Path,
                        help="symbol_backtest caches, one symbol each")
    parser.add_argument("--output", type=Path, required=True,
                        help="new JSON report; existing files are never overwritten")
    parser.add_argument("--config", default="{}", help="JSON overrides for trend_short.DEFAULT_CONFIG")
    parser.add_argument("--no-benchmark", action="store_true",
                        help="skip the always-short control")
    args = parser.parse_args()

    if args.output.exists():
        parser.error("Output exists; preserve prior experiments and choose another path")
    try:
        values = json.loads(args.config)
    except json.JSONDecodeError as exc:
        parser.error(f"Invalid --config JSON: {exc}")
    if not isinstance(values, dict):
        parser.error("--config must be a JSON object")
    config = trend_short.Config.from_mapping(values)

    datasets = [load_cache(cache) for cache in args.caches]
    if len({data.symbol for data in datasets}) != len(datasets):
        parser.error("Duplicate symbols across caches")
    phases = trend_short.intersect_periods(datasets)
    result = trend_short.run(datasets, config, phases)

    print(f"symbols={','.join(data.symbol for data in datasets)}")
    print(f"config={config}")
    for name, _, _ in phases:
        row = result["results"][name]
        print(f"  {name:22s} trades={row['trades']:3d} wins={row['wins']:3d} "
              f"win={row['win_pct']:5.1f}% pnl={row['pnl']:+9.2f} "
              f"ret={row['return_pct']:+6.2f}% dd={row['max_drawdown_pct']:5.2f}%")
    full = result["results"]["full"]
    print(f"  {'full':22s} trades={full['trades']:3d} wins={full['wins']:3d} "
          f"win={full['win_pct']:5.1f}% pnl={full['pnl']:+9.2f} "
          f"ret={full['return_pct']:+6.2f}% dd={full['max_drawdown_pct']:5.2f}% "
          f"sharpe={full['sharpe_daily_annualized']:.2f}")

    control = None if args.no_benchmark else benchmark(datasets, config, phases)
    if control:
        print("always-short control")
        for name in [p[0] for p in phases] + ["full"]:
            row = control["results"][name]
            print(f"  {name:22s} trades={row['trades']:3d} pnl={row['pnl']:+9.2f} "
                  f"ret={row['return_pct']:+6.2f}% dd={row['max_drawdown_pct']:5.2f}%")

    report = {
        "profile": PROFILE,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "status": "EXPLORATORY_IN_SAMPLE",
        "execution_eligible": False,
        "signal": "short when the last completed 1m close is below its hourly EMA; "
                  "the trailing-24h down and funding filters are configured per run",
        "execution": "one position per symbol; fixed hold; stop-first 1m scan; "
                     "fee/slippage from config; funding settled at observed "
                     "fundingTime; marked-to-market hourly drawdown",
        "config": {key: (str(value) if isinstance(value, D) else value)
                   for key, value in config.__dict__.items()},
        "phases": phases,
        "datasets": [{"symbol": data.symbol, "bars": len(data.bars),
                      "funding_records": len(data.funding),
                      "periods": data.periods}
                     for data in datasets],
        "code": record_file(Path(trend_short.__file__)),
        "results": {name: serialise(row) for name, row in result["results"].items()},
        "benchmark": ({name: serialise(row) for name, row in control["results"].items()}
                      if control else None),
        "caveats": [
            "The cached window is a mostly bearish market; always-short also profits.",
            "Positive PnL is conditional short trend exposure, not a universal edge.",
            "Parameters were selected after exploring the same cache; the split is chronological but not untouched.",
            "Fees, slippage and stop fills are assumptions, not observed executions.",
            "No liquidation, order-book depth or exchange outage model is included.",
            "Not investment advice and not eligible for live trading.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(args.output, report)
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
