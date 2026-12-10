"""Replay a short at the first rejection of a strong pump using cached Binance data.

Pump definition (all causal on closed 1m bars): the close is >=8% above the
trailing 60m low on at least 1.5x the previous 60m volume, and still within 2%
of the trailing 5m high. The entry is a red rejection bar that closes under the
previous low; the short sells the next open, stops above the pump/rejection
high (<=2% risk) and targets -1% within 30 minutes.

An optional BTC reference cache applies a regime filter: only fade while the
BTC 60m return at the signal close is <= +0.3%.

No orders, Telegram or credentials. Exploratory research, not proof of profit.
"""

import argparse
import json
from pathlib import Path

from signaltrading import pump_fade
from signaltrading.session_vwap_expanded import atomic_json
from signaltrading.symbol_backtest import read_json, validate_rows, verify_files


def load(cache):
    cache = Path(cache)
    dataset = read_json(cache / "dataset.json")
    for key in ("symbol", "tick", "start_ms", "end_ms", "warmup_start_ms", "periods"):
        if key not in dataset:
            raise ValueError(f"Unsupported dataset (missing {key}): {cache}")
    verify_files(dataset["manifest"])
    bars = validate_rows(read_json(dataset["candles"]), dataset["symbol"],
                         dataset["warmup_start_ms"], dataset["end_ms"])
    funding = {
        row["fundingTime"]: pump_fade.dec(row["fundingRate"]) * pump_fade.dec(row["markPrice"])
        for row in read_json(dataset["funding"])
    }
    return dataset, bars, funding


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("caches", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--regime-cache", type=Path,
                        help="BTC-like cache used only for the 60m regime filter")
    parser.add_argument("--config", default="{}", help="JSON overrides for pump_fade.DEFAULTS")
    args = parser.parse_args()

    if args.output.exists():
        parser.error("Output exists")
    cfg = dict(pump_fade.DEFAULTS, **json.loads(args.config))
    regime = None
    if args.regime_cache:
        _, regime_bars, _ = load(args.regime_cache)
        regime = pump_fade.regime_map(regime_bars)

    reports = []
    for cache in args.caches:
        dataset, bars, funding = load(cache)
        reports.append(pump_fade.run_one(dataset, bars, funding, cfg, regime))

    totals = {}
    for report in reports:
        print(f"{report['symbol']:12s} cand={report['candidates']:4d}")
        for label, result in report["results"].items():
            print(f"  {label:22s} trades={result['trades']:3d} wins={result['wins']:3d} "
                  f"pnl={float(result['pnl_vnd']):>14,.0f} "
                  f"dd={float(result['closed_drawdown_pct']):5.2f}% exits={result['exits']}")
            total = totals.setdefault(label, [pump_fade.D(0), 0, 0])
            total[0] += result["pnl_vnd"]
            total[1] += result["trades"]
            total[2] += result["wins"]

    print("\nAggregate")
    for label, (pnl, trades, wins) in totals.items():
        winrate = 100 * wins / trades if trades else 0
        print(f"  {label:22s} trades={trades:3d} wins={wins:3d} "
              f"winrate={winrate:5.1f}% pnl={float(pnl):>14,.0f}")

    atomic_json(args.output, {
        "profile": "pump-fade-rejection-1",
        "config": cfg,
        "regime_cache": str(args.regime_cache) if args.regime_cache else None,
        "regime_policy": "Skip entries while the reference 60m close return is above the threshold.",
        "execution": "Sell-stop not used: short next open after a closed rejection bar; stop-first "
                     "M1; fixed -1% target; 30m time stop; 30m cooldown; 5 bps fee/slippage "
                     "per side; one position at a time; no liquidation model.",
        "status": "EXPLORATORY_IN_SAMPLE",
        "datasets": reports,
        "aggregate": {label: dict(pnl_vnd=str(value[0]), trades=value[1], wins=value[2])
                      for label, value in totals.items()},
    })


if __name__ == "__main__":
    main()
