# Hourly trend-short portfolio (experimental)

Status: **EXPLORATORY_IN_SAMPLE / NOT EXECUTION ELIGIBLE.** This is a research
model, not investment advice and not a live signal. It places no orders and uses
only cached public candles.

## Idea

In a sustained downtrend, a short can be held for more than one day instead of
fading a single pump. The model shorts a symbol when three causal conditions are
true at a UTC hour boundary:

1. the last completed 1m close is below its hourly EMA (`ema_hours`, default 48);
2. the trailing 24h return is negative;
3. the trailing 24h funding sum is non-negative, i.e. longs are not being paid
   to hold the position (default threshold `0`).

Entry is the open of the next 1m bar after the boundary. Each position is held
for `hold_hours` (default 36) and has a stop `stop_pct` above the entry (default
10%). Only one position per symbol is allowed. Positions are sized as
`equity / number_of_symbols`, so four majors at full occupancy use 100% of capital
without leverage.

Fees and slippage default to 5 bps per side. Funding is settled at every observed
`fundingTime` inside the holding window. The report marks open positions to the
last hourly close, so drawdown includes unrealised losses.

All features are read at or before the decision boundary:

- the hourly sample at boundary `t` is the close of the 1m bar that ends at `t`;
- the EMA only uses samples up to `t`;
- the 24h return compares the current sample with the sample 24h earlier;
- the funding filter only sums settlements at or before `t`;
- the entry fill is the open of the bar that starts at `t`.

## Reproduction

The four majors were cached with `signaltrading.symbol_backtest` for 60 days:

```bash
.venv/bin/python tools/backtest_trend_short.py \
  data/roi60-BTCUSDT data/roi60-ETHUSDT data/roi60-SOLUSDT data/roi60-BNBUSDT \
  --output data/trend-short-majors4.json
```

The runner verifies each cache manifest, validates 1m coverage and funding, runs
every registered split independently (each split starts flat, and every trade
must open and close inside that split), and also reports the full window and an
always-short control with the same holding period, stop, costs and funding.

All eight available caches can be used instead; the default fraction becomes
1/8:

```bash
.venv/bin/python tools/backtest_trend_short.py \
  data/roi60-BTCUSDT data/roi60-ETHUSDT data/roi60-SOLUSDT data/roi60-BNBUSDT \
  data/roi60-XRPUSDT data/roi60-DOGEUSDT data/roi60-EDENUSDT data/roi60-ZETAUSDT \
  --output data/trend-short-all8.json
```

Unit tests:

```bash
.venv/bin/python -m unittest tests.test_trend_short -v
```

## Observed result (4 majors, 2026-10-10 to 2026-12-09)

Capital 10,000 USDT, 5 bps fee + 5 bps slippage per side, funding included.

| Split | Trades | Win rate | PnL USDT | Return | Max marked DD |
| --- | ---: | ---: | ---: | ---: | ---: |
| development (60%) | 71 | 60.6% | +1,469.77 | +14.70% | 6.42% |
| validation (20%) | 17 | 52.9% | +592.78 | +5.93% | 5.38% |
| chronological check (20%) | 23 | 47.8% | +1,725.49 | +17.25% | 8.32% |
| full window | 117 | 57.3% | +5,147.31 | +51.47% | 9.92% |

Daily-return Sharpe of the full marked curve is about 5.1 (short sample; not a
forecast).

Always-short control with identical execution and costs:

| Split | Trades | Return | Max marked DD |
| --- | ---: | ---: | ---: |
| development | 89 | +16.38% | 6.63% |
| validation | 28 | +3.41% | 13.58% |
| chronological check | 28 | +12.37% | 12.74% |
| full window | 153 | +50.44% | 13.03% |

The signal filter adds little raw return over simply staying short, but it
reduces the full-window drawdown from about 13.0% to 9.9% and improves the
validation and check splits. This is best described as **risk-managed short
trend exposure**, not a market-neutral alpha.

### Cost stress (4 majors)

| Assumption | Development | Validation | Check | Full | Full DD |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2x costs (10 bps/side) | +10.8% | +5.1% | +16.0% | +43.1% | 10.8% |
| 3x costs (15 bps/side) | +6.9% | +4.2% | +14.7% | +35.2% | 11.6% |

### Eight symbols (adds XRP, DOGE, EDEN, ZETA)

| Split | Trades | Return | Max marked DD |
| --- | ---: | ---: | ---: |
| development | 145 | +15.95% | 6.74% |
| validation | 36 | +2.61% | 7.41% |
| chronological check | 47 | +13.32% | 9.07% |
| full window | 241 | +43.96% | 11.74% |

Always-short on the same eight symbols returns +46.27% with 14.35% drawdown.
Adding the smaller alts lowers the return but keeps every split positive.

### Other checks

- **Leave one major out:** full-window return stays between +46.2% and +57.4%,
  and all three splits stay positive in every variant.
- **Parameter neighborhood:** EMA 24-96h, hold 24-60h and stop 6-15% all keep
  development, validation and check positive with 4 majors over the tested grid.
- **Funding threshold:** the result is sensitive near zero. Requiring `>= 0`
  gives +51.5% full; using no funding filter gives -1.8% in validation; using
  `>= +0.0001` keeps all splits positive but cuts the sample. Treat the funding
  filter as an assumption to re-test, not a proven law.
- **Monthly:** October +333.70, November +2,322.90, December +2,490.80 USDT.
- **Exits:** all 117 base trades exited on time; the 10% stop never triggered in
  the 4-major sample. The stop is a tail-risk cap, not a source of the result.

## Walk-forward check

The fixed-split result above is not sufficient for promotion. A purged rolling
check selects parameters on each train window only and evaluates the following
test window. Protocol, gates and current evidence:
[STRATEGY_PROMOTION](STRATEGY_PROMOTION.md).

```bash
.venv/bin/python tools/walk_forward_trend_short.py \
  data/roi60-BTCUSDT data/roi60-ETHUSDT data/roi60-SOLUSDT data/roi60-BNBUSDT \
  --output data/walk-forward-majors4.json
```

Observed on 2026-10-12 to 2026-12-08 with 21-day train, 7-day test, 7-day step
and 36-hour embargo:

| Item | Result |
| --- | ---: |
| folds | 4 |
| test trades | 48 |
| compound test return | +25.11% |
| max marked drawdown | 7.19% |
| positive folds | 75.0% |
| 2x cost return | +22.25% |
| always-short benchmark | +24.29% |
| benchmark excess | +0.82 pp |
| bootstrap lower excess | −0.159% daily |
| top-fold share | 62.3% |
| promotion eligible | **NO** |

Two gates fail: one fold contributes 62.3% of total test PnL, and the daily
excess return over always-short is not reliably positive. The point estimate
beats the benchmark by only 0.82 pp, so most of the result is short market beta
rather than filter alpha. The model remains research-only.

## Why this is not a universal edge

1. The cache covers a strongly bearish crypto window. BTC, ETH, SOL, BNB, XRP and
   DOGE fell roughly 39-46%. An always-short control also profits.
2. The parameters and the funding threshold were selected after inspecting the
   same cache. The chronological split limits, but does not remove, selection
   bias.
3. The validation split has only 17 trades in the base portfolio. Per-symbol
   results are much noisier; BNB, XRP, EDEN and ZETA each have a negative split.
4. Stops are filled at the stop or the bar open, whichever is worse, with 5 bps
   additional slippage. Real gaps, thin books and exchange outages can be worse.
5. There is no liquidation, leverage, margin, borrow, tax or Vietnamese exchange
   fee model. The model is a USDT perpetual proxy.
6. Funding records are validated for coverage, but the strategy assumes the
   observed funding rate can be traded at the mark price without basis risk.
7. The drawdown is an hourly marked curve, not a tick-level equity curve.

Do not present this as guaranteed profit. The walk-forward check above also
fails the concentration gate. The honest next steps are a longer untouched
window, a market-neutral or cross-sectional candidate evaluated under the same
protocol, and a paper-trading period. See
[STRATEGY_PROMOTION](STRATEGY_PROMOTION.md) for the gates.
