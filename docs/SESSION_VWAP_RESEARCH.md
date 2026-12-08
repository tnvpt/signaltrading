# Session VWAP exploratory baseline — recovered documentation

**Recovery notice, 2026-12-07:** the original document contained only NUL bytes.
It is preserved under
`/home/tuan/project/myproject/signalcryto/data/recovery-20261207T102813Z`.
This replacement summarizes the intact implementation and its limitations; it
does not reproduce the lost source document byte-for-byte or certify old reports.

## Implemented rules

Module: `signaltrading.session_vwap_research`, offline standard-library research,
not exact parity with an unavailable original Pine script. No orders or Telegram.

- Input is continuous positive-volume closed 1m candles, aggregated to complete
  UTC-aligned 5m bars. Gaps/duplicates or zero volume fail closed.
- Anchor is 00:00 UTC; a partially observed first session is ineligible.
- Price proxy is `(H+L+C)/3`, weighted by candle base volume, not trade VWAP.
- Weighted Welford variance supplies sigma bands. Sigma is descriptive, not a
  calibrated probability of reversal or a normal-return guarantee.
- ATR14 uses Wilder smoothing. Volume is compared with the previous 20 bars,
  excluding the signal bar; the initial required ratio is strictly above 1.2.
- Efficiency over 12 bars and VWAP slope over 6 bars provide mechanical regime
  proxies: range at ER<=.30 and absolute slope<=.20 ATR; directional setup at
  ER>=.40, matching slope and close side. Other cases are UNKNOWN.

### Range reversion

The previous close lies outside its previously known 2-sigma band; the new
directional bar reenters that frozen band but remains short of VWAP. Stop is
outside the two-bar extreme and prior 3-sigma boundary with a .1 ATR buffer.
Long and Short are mirrored. Three separately reported targets: decision-time
VWAP, opposite 2-sigma band, or fixed 2R.

### Trend continuation

The previous close is on the trend side of previous VWAP. The new bar retests
the previous VWAP in the specified ATR band, then closes directionally back
above/below it. Stop uses the two-bar extreme with .2 ATR buffer. Only fixed 2R
is used for this hypothesis. Cooldown is ten setup bars (50 minutes), not ten
minutes. These are frozen exploratory thresholds, not optimized constants.

## Execution assumptions

- One extra full M1 waiting bar before entry; no fictional second-level fills.
- Base fee .05% and adverse slippage .1% per side, also separate 2x-cost runs.
- Stop/target tick rounding is adverse; target is frozen before future fill.
- Stop or target touched during the wait cancels the candidate.
- Reject chase >.3%, modeled costs >25% of stop distance or net R:R<1.5.
- Fixed modeled cash risk 10 USDT and notional cap 1000 USDT per independent
  symbol/variant scenario. Funding is included in PnL but not reserved in sizing.
- Full 60-minute horizon must exist inside the session/split even when an early
  target/stop is already visible. Both barriers same bar => stop first. Gap stop
  uses the worse available open, not a guaranteed stop-price fill.
- Unknown exit-candle funding is debited when adverse, never optimistically
  credited. MAE/MFE are full-bar envelopes, not exact pre-exit paths.
- No historical book depth, lot/min-notional, portfolio capital, daily marked
  latch, funding reserve or verified liquidation/margin simulation.

## Correctness and evidence

The recovered original 28 VWAP tests passed against the intact module, including
prefix invariance, independent weighted variance, delayed fills, frozen targets,
cost/funding arithmetic, offline cache reads and same-bar ambiguity. Replacement
source tests retain these contracts and add recovery regressions.

Passing tests establish neither profitability nor realistic exchange fills.
Inspect the complete report/manifest before interpreting historical observations;
do not substitute logs or an isolated winning trade for evidence. Combined sums
of independent symbol accounts are not capital-constrained portfolio returns.

For the expanded study see [SESSION_VWAP_EXPANDED](SESSION_VWAP_EXPANDED.md) and
[SESSION_VWAP_EXPANDED_RESULTS](SESSION_VWAP_EXPANDED_RESULTS.md). Their conclusions
are not automatically revalidated by this source recovery. For recovery paths,
commands and immutable-artifact policy see [BACKTEST_RECOVERY](BACKTEST_RECOVERY.md).