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

**Recovery notice (2026-12-07):** corrupt sources/import caches were repaired or
quarantined. Historical M1/ETH JSON artifacts were also damaged and must not be
silently rehashed. See [BACKTEST_RECOVERY](BACKTEST_RECOVERY.md) for validated
commands, compatibility changes and the new SKYAI research-only smoke result.

| Module | Purpose | Local prerequisite |
| --- | --- | --- |
| `signaltrading.research_health` | Detect source NULs/syntax and broken bytecode; optional backed-up cache quarantine | Local checkout only; no network |
| `signaltrading.symbol_backtest` | Single-symbol fixed-window M5/M1 prepare, offline replay, summary and verification | Explicit cache/output; public Binance preparation, no credentials/orders |
| `signaltrading.pump_fade` | Causal strong-pump rejection short with fixed target/tight stop; run via `tools/backtest_reversal_short.py` | Explicit `symbol_backtest` caches; optional BTC regime cache; see [PUMP_FADE](PUMP_FADE.md) |
| `signaltrading.trend_short` | Causal hourly EMA trend-short portfolio with hold, stop, funding and marked-equity drawdown; run via `tools/backtest_trend_short.py` | Explicit `symbol_backtest` caches and their funding files; see [TREND_SHORT](TREND_SHORT.md) |
| `signaltrading.trend_regime` | Causal hourly trend long/short with BTC regime, ATR stops, risk sizing and funding; run via `tools/walk_forward_trend_regime.py` | Explicit 1h caches from `tools/download_trend_regime.py`; see [TREND_REGIME](TREND_REGIME.md) |
| `signaltrading.capital_profile` | 10M VND sizing, gross-leverage, minimum-notional and liquidation-buffer checks | Local only; see [CAPITAL_PROFILE](CAPITAL_PROFILE.md) |
| `signaltrading.walk_forward` | Purged rolling train/test windows, block bootstrap, cost stress and promotion gates; CLIs in `tools/walk_forward_trend_short.py` and `tools/walk_forward_trend_regime.py` | Explicit caches plus a frozen grid; see [STRATEGY_PROMOTION](STRATEGY_PROMOTION.md) |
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
| `signaltrading.session_vwap_research` | Offline session VWAP range/trend hypotheses; no original Pine parity or profitability claim | Explicit weekly source reports, matching `data/binance-weekly-cache`, tick assumptions; see [SESSION_VWAP_RESEARCH](SESSION_VWAP_RESEARCH.md) |
| `signaltrading.session_vwap_expanded` | Frozen six-month VWAP study, public archive preparation then offline replay; no orders | See [SESSION_VWAP_EXPANDED](SESSION_VWAP_EXPANDED.md) for preregistered scope and [SESSION_VWAP_EXPANDED_RESULTS](SESSION_VWAP_EXPANDED_RESULTS.md) for observed negative base-cost results |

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

## Manual watch and paper-only demos

Neither tool is started by the main watcher/autostart. Both are experimental and
use Linux/WSL. They call public market-data endpoints, never exchange order APIs.

- `signaltrading.focus_short`: temporary single-symbol failed-rebound watch,
  requiring `--symbol` and a timezone-aware ISO `--anchor`; `--hours` defaults to
  four (maximum twelve). **Running this tool enables Telegram sends** using
  `--env-file` (default `.env`); there is no local-only flag. Review credentials
  and destinations before invoking it. `--help` is safe and sends nothing.
- `signaltrading.mexc_paper`: paper-only MEXC quote/candle runner. Defaults are
  `EUL_USDT`, four hours, `data/mexc-paper.sqlite3`, 0.75R target, 0.08% fee per
  side and 0.1% slippage per side. Telegram is disabled unless `--telegram` is
  supplied, which explicitly reads `.env`. It imports scalp research helpers.
  State uses SQLite and a single-owner file lock; use a separate state file when
  changing symbol or cost/target assumptions.

The displayed x10/margin and local TP/SL are simulation calculations, not real
exchange orders or protective stops. Paper positions are evaluated only on
observed quotes, so outages can delay exits. An existing position can keep the
runner alive beyond `--hours`; there is no guarantee of a five-minute exit or a
liquidation model. Unit tests cover sizing, costs, local exits and state helpers,
not live MEXC endpoint compatibility or full strategy/notification acceptance.

## Limits

For the new offline Long-continuation / Short-failed-breakout baseline, contracts,
execution assumptions and remaining research gates, see
[MOMENTUM_RESEARCH](MOMENTUM_RESEARCH.md). It replays local candle logs only and
does not change the live watcher.

- Candle simulations have simplified execution and cost assumptions; intrabar
  ordering, spread, slippage, funding and liquidation are not uniformly modeled.
- Some universes use currently active contracts, introducing survivorship bias.
- Strategy selection across many variants can overfit even with date splits.
- Missing local reports or unavailable archives can stop a run; no live-data
  reproduction or long-running operational acceptance is claimed by the tests.
- The normal `signaltrading.cli replay` still replays observations, not these
  experimental PnL models.