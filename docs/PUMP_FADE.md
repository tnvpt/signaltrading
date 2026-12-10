# Pump-fade rejection short v1 — exploratory, not live

Short the first red rejection at a **strong pump high**, before the move has
time to turn into a full breakdown-and-retest. This is a deliberately different
hypothesis from the failed-rebound/breakdown watchers
([POST_PUMP_SHORT](POST_PUMP_SHORT.md), `pump-reversal-short-1`): the edge, if
any, is in fading the exhaustion itself, so the hold is short and the stop is
tight.

No orders, Telegram or network are used by the module. It only replays exact
cached `symbol_backtest` datasets.

## Frozen definition (all causal on closed 1m bars)

1. **Strong pump.** The close is at least **8% above the trailing 60m low** on
   at least **1.5× the previous 60m volume**.
2. **Still near the high.** The close is within **2%** of the trailing 5m high,
   so the setup has not already become a deep pullback.
3. **Rejection bar.** The bar is red, its body is at least 60% of its range,
   it closes in the bottom 25% of that range and under the previous low.
4. **Entry.** Short the next 1m open (never the already-closed signal close).
5. **Stop.** Above `max(pump high, rejection high) + tick`; reject the entry if
   the stop is more than **2%** away.
6. **Target / time.** Fixed **−1%** target, **30 minute** time stop, **30 minute**
   cooldown after an exit, one position at a time.
7. **Costs.** 5 bps fee and 5 bps slippage per side, stop-first intrabar
   assumption, funding applied per settlement, no liquidation model.

An optional reference cache applies a market filter: skip entries while the
reference (BTC) 60m return at the signal close is above **+0.3%**. It is off
unless `--regime-cache` is supplied.

## Run

```bash
.venv/bin/python -B tools/backtest_reversal_short.py \
  data/roi60-BTCUSDT data/roi60-ETHUSDT data/roi60-SOLUSDT data/roi60-DOGEUSDT \
  data/roi60-BNBUSDT data/roi60-XRPUSDT data/roi60-EDENUSDT data/roi60-ZETAUSDT \
  data/skyai-m1-recovery-01 data/tsll-study-01 data/iotx-double-top-10d \
  data/zeta-m1-10d-20261208 data/btc-m1-10d-20261208 \
  --output /tmp/pump-fade.json
```

`--config '{"target_pct":"0.008","hold":15}'` overrides the frozen defaults.
The output records every dataset, each chronological phase and the aggregate.

## Observed result (in-sample)

13 cached datasets, 25 filled trades, 18 wins (72%).

| Cache | Symbol | Candidates | Trades | Wins | Net VND |
| --- | --- | ---: | ---: | ---: | ---: |
| `roi60-BTCUSDT` | BTCUSDT | 3 | 1 | 1 | 212,744 |
| `roi60-ETHUSDT` | ETHUSDT | 0 | 0 | 0 | 0 |
| `roi60-SOLUSDT` | SOLUSDT | 2 | 1 | 1 | 212,744 |
| `roi60-DOGEUSDT` | DOGEUSDT | 5 | 2 | 2 | 434,540 |
| `roi60-BNBUSDT` | BNBUSDT | 1 | 1 | 1 | 212,744 |
| `roi60-XRPUSDT` | XRPUSDT | 5 | 2 | 1 | −264,210 |
| `roi60-EDENUSDT` | EDENUSDT | 6 | 4 | 2 | −287,492 |
| `roi60-ZETAUSDT` | ZETAUSDT | 2 | 2 | 1 | −210,427 |
| `skyai-m1-recovery-01` | SKYAIUSDT | 8 | 6 | 4 | −35,854 |
| `tsll-study-01` | TSLLUSDT | 10 | 3 | 3 | 665,773 |
| `iotx-double-top-10d` | IOTXUSDT | 0 | 0 | 0 | 0 |
| `zeta-m1-10d-20261208` | ZETAUSDT | 2 | 2 | 1 | −210,427 |
| `btc-m1-10d-20261208` | BTCUSDT | 3 | 1 | 1 | 212,744 |

Aggregate by chronological phase (each phase restarts at the same capital):

| Phase | Trades | Wins | Win rate | Net VND |
| --- | ---: | ---: | ---: | ---: |
| development (60%) | 5 | 4 | 80.0% | +410,728 |
| validation (next 20%) | 4 | 3 | 75.0% | +232,331 |
| chronological check (last 20%) | 16 | 11 | 68.8% | +327,186 |
| single full-curve replay | 25 | 18 | 72.0% | +942,879 |

## Limits — read before trusting the number

- **In-sample selection.** The 8% pump, 1% target, 30m hold and 2% stop were
  chosen after inspecting these datasets. The phase splits are chronological,
  not a genuinely untouched holdout.
- **Small sample.** 25 trades is not statistical evidence. Per-symbol results
  are mixed (EDEN, XRP and ZETA lose; TSLL and DOGE carry most of the profit).
- **Thin edge.** Average net is roughly +0.15% per trade on 5× notional. A small
  drop in win rate or a cost increase erases it.
- **Threshold sensitivity.** Lowering the pump to 6% turned the same run
  negative; raising it to 10% left too few trades. The 8% definition is part of
  the hypothesis, not a free parameter.
- **Regime filter matters only for the slower variant.** The faster 8%/30m rules
  are weaker with the BTC filter on (12 trades); the filter improves the slower
  5%/60m variant instead. Do not mix the two result sets.
- Not a live signal. Nothing here changes the watcher, autostart or Telegram.
