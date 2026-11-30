# Experimental research and candle backtests

These modules preserve research code, not validated trading strategies. They do
not place orders and are not started by the normal watcher or autostart script.
Imports and syntax are checked, but the existing unit suite does not validate
every research model or establish profitability.

Run modules from the checkout root on Linux/WSL using Python 3.11+ and the project
environment. Entry points may download substantial public exchange data. Respect
exchange limits and review the fixed dates, symbol selection and cost assumptions
in each module before running. Do not use a reported win rate or `passed` flag as
evidence that a strategy is safe for live trading.

## Entry points and prerequisites

| Module | Purpose | Local prerequisite |
| --- | --- | --- |
| `signaltrading.backtest_short` | Closed-bar short signals and virtual positions, chronological development/holdout split | Explicit symbols, dates and output; `--archive` selects public monthly archives |
| `signaltrading.jdk_backtest` | Price-only failed-break candidates | Helper selected through `backtest_short --jdk`, not a standalone CLI |
| `signaltrading.long_short_research` | Compare deterministic long/short rules | `data/short-entry-65-trades.json` containing the research symbol universe |
| `signaltrading.swing_research` | Slower Futures rules | Public exchange metadata and archives |
| `signaltrading.regime_research` | Slower rules with BTC regime and funding | Public exchange metadata, archives and REST candles/funding |
| `signaltrading.activity_research` | Activity-conditioned reversal baskets | Public exchange data, via regime helpers |
| `signaltrading.basket_research` | Momentum/reversal or funding-ranked baskets | `data/long-short-regime-research.json`; funding mode also needs `data/long-short-basket-research.json` |
| `signaltrading.carry_research` | Spot-long/perpetual-short funding carry | `data/long-short-{regime,basket,funding}-research.json` |
| `signaltrading.parabolic_research` | Parabolic reversals and breakout retests | `data/short-entry-65-trades.json` |
| `signaltrading.scalp_research` | Five-minute maximum-hold candle simulations | `data/short-entry-65-trades.json` |
| `signaltrading.scalp_short_expanded` | Expand a frozen short-scalp rule across months | `data/scalp-five-minute-research.json` |
| `signaltrading.scalp_room_research` | Compare scalp room/cost filters | `data/scalp-five-minute-research.json` |

Create the ignored `data/` directory before running research entry points. Reports,
raw data, credentials and runtime state are deliberately not committed. A fresh
clone will not contain prerequisite JSON reports: generate them in the documented
order or supply a reviewed equivalent symbol-universe report. For example, after
reviewing the selected symbols and time windows:

```bash
mkdir -p data
.venv/bin/python -m signaltrading.backtest_short \
  --symbols BTCUSDT ETHUSDT --start 2026-08-02 --split 2026-09-01 --end 2026-11-01 \
  --archive --output data/short-entry-65-trades.json
```

The filename is a research input convention, not a promise of 65 trades or a
specific win rate. Backtest date arguments use UTC+7; other research modules may
use fixed UTC windows. Several scripts require a much larger symbol universe or
complete archived months, so the two-symbol example is not a full reproduction.

## Limits

- Candle simulations have simplified execution and cost assumptions; intrabar
  ordering, spread, slippage, funding and liquidation are not uniformly modeled.
- Some universes use currently active contracts, introducing survivorship bias.
- Strategy selection across many variants can overfit even with date splits.
- Missing local reports or unavailable archives can stop a run; no live-data
  reproduction or long-running operational acceptance is claimed by the tests.
- The normal `signaltrading.cli replay` still replays observations, not these
  experimental PnL models.