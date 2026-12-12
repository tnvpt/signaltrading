# Strategy promotion protocol

Status: **research governance, not a profitability claim.** This document defines
how a research strategy may become eligible for paper trading and later for a
separate live-execution review. Passing a backtest gate never authorizes real
orders. Live execution still requires the separate security/execution
specification and explicit owner approval described in
[SOLUTION_BLUEPRINT](SOLUTION_BLUEPRINT.md).

## 1. What "sustainable" means here

There is no guaranteed stable positive PnL. For this project, "sustainable"
means all of the following are demonstrated on data the strategy was not
selected on:

1. positive net expectancy after realistic fees, slippage and funding;
2. acceptable marked-to-market drawdown;
3. performance spread across folds and market regimes, not one lucky month;
4. parameter neighbourhood stability, not one isolated optimum;
5. capacity at the intended size;
6. deterministic replay, so paper and live can be compared to the same model;
7. forward paper evidence before any real order.

A strategy that fails one gate is rejected or kept in research. It is not
"almost live".

## 2. Research protocol

### 2.1 Freeze the hypothesis before evaluating

Record, before looking at the test result:

- economic rationale and exact entry/exit rules;
- symbol universe rule and as-of selection time;
- timeframe, holding horizon, stop and sizing;
- fee, slippage and funding assumptions;
- parameter grid and selection objective;
- walk-forward train/test/step/embargo lengths;
- every trial, including rejected variants.

Changing any of these after seeing test results creates a new experiment. The
old test can no longer be called untouched.

### 2.2 Purged rolling walk-forward

Use rolling windows, not one fixed 60/20/20 split:

```text
|---- train ----|-- embargo --|-- test --|
        roll forward by step, repeat
```

Defaults used by `tools/walk_forward_trend_short.py`:

| Item | Default |
| --- | ---: |
| train | 21 days |
| test | 7 days |
| step | 7 days |
| purge/embargo | 36 hours |
| selection | highest train objective only |
| objective | `return_pct - 0.5 * max_drawdown_pct` |

The test window is never used to choose parameters. The runner logs every
candidate's train result, the selected parameters, the test result, 2x/3x cost
stress and an always-short control.

The embargo must be at least the maximum holding horizon (or event lifetime).
For the hourly trend-short model, 36 hours equals the default hold. A longer
hold or slower strategy needs a larger embargo.

### 2.3 Data requirements

Minimum for a directional perpetual model:

- complete 1m or coarser candles, with manifest and gap validation;
- funding history covering every exposed interval;
- instrument metadata: tick size, quantity step, minimum notional, fee tier;
- as-of universe, including delisted instruments where data permits;
- mark/index price and liquidation rules before claiming leverage safety.

For market-neutral or intraday models add spot prices, basis, open interest,
depth snapshots and latency measurements as needed. Missing data is reported as
UNKNOWN or INSUFFICIENT_EVIDENCE, never filled with optimistic assumptions.

### 2.4 Cost and execution stress

Every candidate is re-run with at least:

- 2x modeled fee and slippage per side;
- 3x modeled fee and slippage per side;
- adverse stop fill at the stop or the bar open, whichever is worse;
- funding settled at observed funding times;
- latency scenarios appropriate to the strategy (for example 250ms automated,
  1s/3s/5s manual).

A model that only survives at base costs is not promoted. Capacity must be
reported at the intended notional; a fill assumption without visible size is
limited-fidelity only.

## 3. Evidence metrics

Report at least:

- net return and PnL after all costs;
- maximum marked-to-market drawdown;
- daily-return Sharpe (short samples are noisy, not a forecast);
- win rate, profit factor and average win/loss;
- trades and active days;
- positive fold/month percentage;
- worst fold and best fold;
- top-fold share of total PnL;
- block-bootstrap lower bound of mean daily return;
- stress results at 2x and 3x costs;
- always-short or relevant benchmark return;
- benchmark excess return and its block-bootstrap lower bound;
- drawdown relative to the benchmark;
- parameter stability across neighbouring values;
- capacity and slippage at intended size.

Trade count alone is not evidence. A few outlier trades, one regime or one
symbol must not carry the result.

## 4. Promotion gates

Defaults in `signaltrading.walk_forward.Thresholds`:

| Gate | Default | Meaning |
| --- | ---: | --- |
| folds | ≥ 3 | at least three out-of-sample test windows |
| trades | ≥ 30 | enough completed test trades to inspect |
| compound return | > 0% | positive net test return |
| max drawdown | ≤ 15% | acceptable marked drawdown |
| positive folds | ≥ 60% | not dependent on one window |
| bootstrap observations | ≥ 14 daily returns | enough for two 7-day blocks |
| bootstrap lower bound | > 0% daily | positive lower confidence bound |
| 2x cost return | > 0% | survives doubled costs |
| top-fold share | ≤ 50% | no single fold dominates PnL |
| benchmark excess | > 0 pp | beats the always-short/control after costs |
| drawdown vs benchmark | ≤ 1.0x | drawdown no worse than the control |
| bootstrap excess lower bound | > 0% daily | lower confidence bound of daily excess return is positive |

The benchmark-relative gates are mandatory. A short-only model in a falling
market can look profitable while only harvesting market beta; without these
gates it would be promoted without an edge. If the report has no benchmark, the
gates fail rather than pass silently.

These are governance minima, not statistical guarantees. They are intentionally
strict for a small sample. A `FAIL` is useful evidence, not a bug to tune away.

## 5. Promotion lifecycle

| Stage | Required evidence | Permitted action |
| --- | --- | --- |
| Research | deterministic replay, costs, walk-forward, gates | offline reports only |
| Paper | ≥ 30–90 days, ≥ 100 trades, live data, broker fills | simulated orders only |
| Canary | paper results match model, risk limits, reconciliation | small live size after separate approval |
| Scaled live | canary stable, incident review, ongoing monitoring | gradual size increase |
| Demotion | drawdown/latency/error breach | stop new entries, keep exits, review |

Any live stage requires a standalone execution specification covering API-key
permissions (trade only, no withdrawal), IP allowlist, idempotent order IDs,
position reconciliation, rate limits, clock synchronization, kill switch and
incident response. Tests on historical candles do not satisfy that requirement.

## 6. Required artifacts

Each run should produce a JSON report with:

- code hashes and creation time;
- exact data files, symbols, start/end and warmup;
- protocol: grid, objective, train/test/step/embargo;
- every candidate's train result;
- selected parameters and test result per fold;
- cost-stress and benchmark results;
- summary, gate table and `promotion_eligible`;
- explicit caveats.

Reports are research artifacts. They are not investment advice and are not
committed with private data.

## 7. Current walk-forward check

Command:

```bash
.venv/bin/python tools/walk_forward_trend_short.py \
  data/roi60-BTCUSDT data/roi60-ETHUSDT data/roi60-SOLUSDT data/roi60-BNBUSDT \
  --output data/walk-forward-majors4.json
```

Observed on 2026-10-12 to 2026-12-08, four families, 21-day train / 7-day test /
36-hour embargo:

| Item | Result |
| --- | ---: |
| folds | 4 |
| test trades | 48 |
| compound test return | +25.11% |
| max marked drawdown | 7.19% |
| positive folds | 75.0% |
| 2x cost return | +22.25% |
| always-short benchmark | +24.29% |
| benchmark max drawdown | 11.20% |
| benchmark excess | +0.82 pp |
| bootstrap lower excess | −0.159% daily |
| top-fold share | 62.3% |
| promotion eligible | **NO** |

The run fails PnL concentration (one fold contributes 62.3% of total test PnL)
and the benchmark-relative bootstrap gate: the daily excess return over
always-short is not reliably positive. The point estimate beats the benchmark by
only 0.82 pp while taking less drawdown, so the filter does not demonstrate
durable alpha. This model remains research-only.

The same protocol on all eight cached symbols produces +20.90% compound test
return, 9.56% max drawdown and 75% positive folds, but fails the bootstrap lower
bound (-0.035% daily), the benchmark excess (-4.39 pp), the benchmark-relative
bootstrap gate and the top-fold share (67.4%). Adding smaller alts does not fix
the problem; on eight symbols the strategy is worse than simply staying short.

### Trend regime long/short, 2023-12 → 2026-12

The next candidate used 1h BTC/ETH/SOL data, 90-day train / 30-day test /
30-day step, a 72-hour embargo and 18 pre-registered candidates. It was rejected
by every profit gate. Full evidence: [TREND_REGIME](TREND_REGIME.md).

| Metric | Long/short | Long-only fallback |
| --- | ---: | ---: |
| Compound return | −26.77% | −11.59% |
| Max drawdown | 42.79% | 24.51% |
| Positive folds | 43.8% | 37.5% |
| Bootstrap lower daily | −0.097% | −0.052% |
| 2x cost return | −61.56% | −38.41% |
| Benchmark (buy-and-hold) | −47.28% | −47.28% |
| Benchmark excess | +20.51 pp | +35.69 pp |
| Promotion eligible | **NO** | **NO** |

Cost attribution explains the failure: the long/short model had +47.37 USDT
gross PnL but paid 136.34 USDT in fees and slippage over 1,517 test trades. The
gross edge existed but was smaller than the cost of trading it at 380 USDT. This
is a turnover problem, not a reason to loosen gates.

## 8. Next research candidates

In priority order, evaluated under this same protocol:

1. **Lower-turnover regime trend** — daily or 4h signals, hold 1–4 weeks, enter
   only on regime flips, and model maker/limit fills. The 1h model lost to
   turnover, so the next test must reduce trades before adding complexity.
2. **Funding carry when capital grows** — spot long plus perpetual short,
   market-neutral, funding and basis modeled; see
   `signaltrading.carry_research`. Not viable at 380 USDT after fees and minimum
   notionals.
3. **Cross-sectional long-short basket** — dollar-neutral momentum/reversal with
   funding-aware ranking; see `signaltrading.basket_research`. Needs a larger
   universe and more capital than 10M VND.
4. **Paper-only observation** — if no candidate passes, keep the account in cash
   and paper-trade the process rather than forcing a live strategy.

Do not add another short-only filter to the current 60-day window. Do not re-tune
the rejected trend-regime grid on its own test windows. Both would increase
selection bias without new out-of-sample evidence.
