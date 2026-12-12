# Trend regime long/short (research)

Status: **rejected by the promotion gates on 2026-12-12.** This is a research
model, not a live strategy. It lost money in absolute terms after realistic
costs and failed every profit-related gate. Do not lower the gates to accommodate
it.

## 1. Hypothesis

Crypto trends persist for days to weeks. A causal hourly model should make money
by:

- going long when price is above its EMA and BTC regime is bullish;
- going short when price is below its EMA and BTC regime is bearish;
- sizing from risk (0,5% of equity at the stop), not from the exchange leverage;
- stopping at `2–3 × ATR`, targeting `3R`, and exiting on time after `24–72h`.

The strategy is deliberately simple and is evaluated against a passive
equal-weight buy-and-hold benchmark. Relative outperformance in a bear market is
not enough; the absolute net return and the bootstrap lower bound must also pass.

## 2. Rules and implementation

Module: `signaltrading/trend_regime.py`

| Item | Rule |
| --- | --- |
| Data | 1h OHLC + historical funding |
| Entry | next hourly open after a completed signal bar |
| Long filter | close > EMA(`ema_hours`) and BTC regime = +1 |
| Short filter | close < EMA(`ema_hours`) and BTC regime = −1 |
| Momentum filter | 24h return agrees with direction |
| Stop | `stop_atr × ATR(24h)` |
| Target | `target_r × stop distance` |
| Time exit | `hold_hours` |
| Sizing | risk 0,5% of marked equity at the stop |
| Caps | max 2 positions, gross ≤ 1,0× equity, min notional 5 USDT |
| Costs | 0,05% taker + 0,05% slippage per side, historical funding |
| Tie-break | if a bar hits stop and target, the stop fills first |

The BTC regime uses EMA(200h) and its 24h slope. Signals are computed only from
closed bars; the test window is never used for parameter selection.

## 3. Data

Downloaded with `tools/download_trend_regime.py` from Binance USDⓈ-M futures:

| Item | Value |
| --- | ---: |
| Symbols | BTCUSDT, ETHUSDT, SOLUSDT |
| Window | 2023-12-01 → 2026-12-12 UTC |
| Hourly bars per symbol | 26.568 |
| Funding records per symbol | 3.321 |
| Missing hourly bars | 0 |

Cache files are under `data/trend-regime-1h/` and are gitignored.

## 4. Walk-forward protocol

Runner: `tools/walk_forward_trend_regime.py`

| Item | Value |
| --- | ---: |
| Train | 90 days |
| Test | 30 days |
| Step | 30 days |
| Embargo | 72 hours |
| Folds | 32 |
| Candidates per fold | 18 |
| Grid | EMA 168/336/720h × hold 24/48/72h × stop 2,0/3,0 ATR |
| Target | fixed 3R |
| Selection | highest train `return − 0,5 × max_drawdown` |
| Test trades | 1.517 long/short; 753 long-only |
| Test days | 992 |

The benchmark is equal-weight buy-and-hold of the same three symbols over each
test window. The always-short control is the same static exposure with direction
−1.

## 5. Results

### Long/short

| Metric | Result |
| --- | ---: |
| Compound return | **−26,77%** |
| Max drawdown | **42,79%** |
| Positive folds | 43,8% |
| Bootstrap lower daily | **−0,097%/ngày** |
| 2x cost return | −61,56% |
| Benchmark | −47,28% |
| Benchmark excess | +20,51 pp |
| Bootstrap lower excess | −0,177%/ngày |
| Promotion eligible | **NO** |

Failed gates: compound return, max drawdown, positive folds, bootstrap lower,
2x cost, top-fold share (undefined because total PnL is negative), benchmark
excess bootstrap.

### Long-only fallback (spot-like, gross ≤ 1x)

| Metric | Result |
| --- | ---: |
| Compound return | **−11,59%** |
| Max drawdown | **24,51%** |
| Positive folds | 37,5% |
| Bootstrap lower daily | **−0,052%/ngày** |
| 2x cost return | −38,41% |
| Benchmark | −47,28% |
| Benchmark excess | +35,69 pp |
| Bootstrap lower excess | −0,121%/ngày |
| Promotion eligible | **NO** |

The long-only fallback lost less than the benchmark but still lost money. It
failed the same profit, drawdown, consistency and bootstrap gates. The fallback
is spot-like because gross exposure is capped at 1x, but it still charges
perpetual funding; a true spot long would avoid the −15.78 USDT funding drag and
would still be negative (−40.30 + 15.78 ≈ −24.52 USDT) before any staking yield.

## 6. Why it failed: costs, not just direction

Aggregated over all out-of-sample test trades:

| Item | Long/short | Long-only |
| --- | ---: | ---: |
| Trades | 1.517 | 753 |
| Win rate | 34,7% | 35,1% |
| Gross PnL | +47,37 USDT | +47,96 USDT |
| Funding PnL | −7,66 USDT | −15,78 USDT |
| Fees + slippage | **−136,34 USDT** | **−72,48 USDT** |
| Net PnL | **−96,64 USDT** | **−40,30 USDT** |

The signal had a small positive gross edge, but it traded too often for a
380 USDT account. Round-trip cost is about 0,2% of notional; with roughly 1.500
trades and average notional near 90 USDT, costs consumed more than the gross
edge. This is the same problem that makes high-turnover strategies unsuitable for
small capital, and it is visible only because the harness reports gross, funding
and fees separately.

## 7. Interpretation rules

- **Do not promote this model.** It is not “almost live”.
- Relative outperformance versus a −47% benchmark is not a reason to trade.
- Do not re-tune the same 18-candidate grid on the same test windows; that would
  increase selection bias without new evidence.
- The next hypothesis must reduce turnover or increase gross edge per trade, and
  must be pre-registered before looking at new test results.

## 8. Next research directions

In priority order:

1. **Lower-turnover regime trend** — daily or 4h signals, hold 1–4 weeks, enter
   only on regime flips, and model maker/limit fills. This directly targets the
   cost problem found above.
2. **Funding carry when capital grows** — market-neutral spot long + perp short;
   not viable at 380 USDT after fees and minimum notionals.
3. **Cross-sectional long-short** — needs a larger universe and more capital;
   rebalance costs are too high for 10M VND.
4. **Wait for more data or paper-only observation** — no live order until a
   candidate passes all research gates and then 30–90 days of paper trading.

## 9. Reproduction

```bash
.venv/bin/python tools/download_trend_regime.py \
  --symbols BTCUSDT ETHUSDT SOLUSDT \
  --start 2023-12-01 --end 2026-12-12 \
  --output data/trend-regime-1h

.venv/bin/python tools/walk_forward_trend_regime.py \
  data/trend-regime-1h/BTCUSDT.json \
  data/trend-regime-1h/ETHUSDT.json \
  data/trend-regime-1h/SOLUSDT.json \
  --output data/walk-forward-trend-regime.json

.venv/bin/python tools/walk_forward_trend_regime.py \
  data/trend-regime-1h/BTCUSDT.json \
  data/trend-regime-1h/ETHUSDT.json \
  data/trend-regime-1h/SOLUSDT.json \
  --direction-mode long_only \
  --output data/walk-forward-trend-regime-long-only.json
```

Reports are research artifacts and are not investment advice.
