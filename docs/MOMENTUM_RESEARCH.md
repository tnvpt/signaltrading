# Momentum lifecycle research v1 — offline only

Module: `signaltrading.momentum_research`. This is a NEW experimental profile,
not the normative 30s ref-1 strategy, nor a replacement for the live watcher.
No networking, Telegram, exchange order calls or new dependencies are introduced.

## Frozen baseline (before historical replay)

- Source: continuous, positive-volume, closed 1m Binance candles.
- At least 105 prior minutes and 20 complete, UTC-aligned 5m candles.
- R: highest high of the last 20 complete 5m candles BEFORE the detection minute.
- L: lowest low of the last three such 5m candles. Require L<R.
- Buffer b=0.1% of R. This is a price buffer, NOT actual tick rounding.
- Detection: current close>R+b, 15-minute open-to-close gain>=3%, and mean
  close*base-volume over the last 15 minutes (including detection) >=2 times
  the mean of the preceding 60 minutes (excluding all 15 event minutes).
- Freeze R,L,b. Track event high. Both hypotheses share event identity but use
  independent research accounts. A Long candidate does not authorize a Short.

### Long: hold then continuation

Exactly three subsequent 1m candles must each have low>=R-b. Freeze their high
and low. A LATER candle closes above frozen high+b, no later than eight minutes
after detection. Low below frozen low-b invalidates before continuation is checked.
Stop=frozen hold low-b. No same-bar range construction and continuation.

### Short: failure, breakdown, later retest

Within three subsequent minutes close<R-b. On a LATER candle within five minutes
of failure close<L-b. Freeze the highest high from detection through breakdown.
On a LATER candle within three minutes of breakdown:

    L-b <= high <= L+b
    close < L-b and close < open
    high > low and (close-low)/(high-low) <= 0.35

Stop=frozen event high+b. After failure, close>R+b invalidates. After breakdown,
high>frozen event high+b OR close>L+b invalidates before checking confirmation.
An oversized retest wick alone does not qualify; it may wait for another candle.

Deadlines count closed bars: the Nth subsequent bar is allowed, N+1 expires.
No step chains through multiple Short states in one candle. Terminal states never
revive; at most one candidate per side/event. New detection waits five minutes
after BOTH hypotheses become terminal.

## Data and timing contract

One engine per symbol. Identical latest candle is idempotent. Conflicts,
out-of-order candles, missing minutes or zero volume invalidate active hypotheses
and clear history. An offline runner may warm again from the first clean candle.
Candles cannot be consumed before their exclusive close boundary.

The log importer reconstructs historical candles from `kline_history` and
`closed_analysis`. It DOES NOT recreate original live arrival eligibility.
Duplicates must match exactly. Default: stop on conflicts. Explicit
`--quarantine-conflicts`: remove ALL versions of each conflicting key; gaps reset
warmup. Counts are recorded. Do not select the first/last favorable version.
The input files may be live-appended: use completed files/snapshots for strict
reproduction. Input paths alone are not an immutable dataset manifest.

## Paper execution approximation

- Entry: next bar plus ONE extra 1m waiting bar; reject if stop touched while waiting.
- 0.05% fee per side, 0.1% adverse slippage per side; stress doubles both.
- Reject adverse chase>0.3% of trigger, stop distance outside 0.3%-8% of entry.
- Fixed price-risk budget 1 USDT, capped at 100 USDT notional. Costs are additional
  to price risk; gap losses can exceed it. No leverage/liquidation simulation.
- Fixed target 2R from modeled entry, max holding 30 candles. No trailing/tuning.
- Stop wins a candle containing both stop and target; gap-through stop uses worse
  open. Funding, spread, tick/lot sizes, partial fills and quote latency not modeled.
- Complete 30-minute horizon required even if a visible early exit exists, to avoid
  preferentially including quick exits. Gaps/cross-split horizons are rejected.
- MAE/MFE are full-bar envelopes including the exit candle, not exact pre-exit paths.
- One occupied position per symbol/side/cost scenario. Symbol accounts are independent:
  aggregate PnL/drawdown is NOT a capital-constrained portfolio return.

## Research rounds

1. Unit contracts: positive/negative Long and Short paths, threshold equality,
   deadlines, frozen range, duplicate/conflict/gap/future handling, prefix invariance,
   conservative fills and exact fee accounting.
2. Smoke on local candles: parser, coverage/quarantine counts, lifecycle audit.
3. Wider local replay: chronological 60/20/20 development/validation/test by time;
   event detection and full holding horizon must stay inside a split. Fixed baseline,
   two cost scenarios, report Long/Short separately. Not a new untouched test if the
   same data has already informed research or manual trading.
4. NOT IMPLEMENTED: broad as-of market ranking, immutable data capture, quotes and
   funding, statistical uncertainty, genuinely untouched data and forward paper.

Every report currently says INSUFFICIENT_EVIDENCE, even with positive PnL. A zero
trade report does not prove profitability OR unprofitability. Do not loosen rules
after looking at held-out results without recording a new version/experiment.

## Commands (from /home/tuan/project/myproject/signalcryto)

Recorded real-candle verification (no network, orders or Telegram):

```bash
.venv/bin/python -B -m signaltrading.verify_research \
  --input data/candle-watch/2026-11-*.jsonl data/candle-watch/2026-12-01.jsonl \
  --output data/verified-real-candles.json
```

Checks sequential/batched parity, three historical prefixes, and an independent
5m aggregation implementation on each continuous segment. All versions of
conflicting candles are quarantined. Source size/mtime must remain unchanged
through loading and SHA256 calculation, otherwise the run is invalid. This is
NOT live/replay arrival parity, exchange REST 5m comparison, bid/ask fill checking,
or a demonstration of profitable real trading. It also includes the fixed-rule
historical paper study, with its original execution limitations.

```bash
.venv/bin/python -B -m unittest discover -s tests -v
.venv/bin/python -B -m signaltrading.momentum_research \
  --input data/candle-watch/2026-12-01.jsonl data/candle-watch/2026-12-02.jsonl \
  --quarantine-conflicts --output data/momentum-lifecycle-two-days.json
```

The watcher's selected symbols cause selection bias. This study does NOT yet test
the claim that early all-market ranking detects pumps profitably, and does not
infer developer/exchange manipulation from price action.

## First local replay observations

Seven daily files labelled 2026-11-26 through 2026-12-02 were read. These are
watcher file labels, not a claim of seven complete days of every symbol.
110 symbols, 92,140 initially unique keys, 219 conflicting keys removed entirely,
1,733,271 duplicate records, 5,538 later records for quarantined keys.
123 detected events; 24 Long candidates; zero Short candidates. Of 31 failures,
21 expired before breakdown and 10 reclaimed resistance. Do NOT loosen Short
rules merely to create trades; a different support definition/deadline is a new
research version, not a correction inferred from these outcomes.

| Scenario | Development Long | Validation Long | Test Long |
|---|---|---|---|
| Base costs | 7 trades, -1.1331 USDT | 5 trades, +5.6115 USDT | 0 trades |
| Double costs | 5 trades, -2.4238 USDT | 5 trades, +4.9746 USDT | 0 trades |

All Short cells contain zero trades. Stress can change accepted trades because
entry slippage affects chase and stop-distance gates; these are independent
execution scenarios, not a paired same-trade cost comparison. Figures are modeled
research-account PnL, not observed exchange profit. This is far too little evidence
to estimate durable profitability. Status remains INSUFFICIENT_EVIDENCE.