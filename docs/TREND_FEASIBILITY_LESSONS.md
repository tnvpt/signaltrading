# Trend pullback — implementation experiment log

Status: **G0 NEEDS_REVISION; OHLC feasibility prototype only**. Not official
detector, not live paper execution, not approved profitable strategy.
Read SOLUTION_TREND_PULLBACK.md section 15/16 before interpreting results.

## Decisions registered before run 01

- Preserve proposed strict four-pivot 15m regime, 200-bar warmup, 12-bar 5m
  breakout, exactly three pullback bars, frozen structure stop and later 1m retest.
- Use last five-symbol batch's seven-day cached windows, development/debug ONLY.
- No network, no Telegram, no private API; cache miss fails rather than download.
- Tick assumptions (not historical exchange proof): SOL .01, XRP .0001,
  DOGE .00001, ADA .0001, LINK .001. Explicit JSON input required.
- OHLC extremes approximate LAST invalidation, finalization delay zero. This
  cannot validate review B1 arrival/timer requirements. Trade execution uses next
  minute plus one extra minute, not a fictional 3s fill from 1m candles.
- Fees .05%/side, adverse slippage .1%/side, also double both. Fees assumed.
- 2R target, 60m complete horizon, stop-first ambiguous candle, gap-aware stops.
- 0.25% equity modeled price/cost risk, gross notional cap 2x. Independent serial
  symbol accounts, no portfolio certification, no liquidation proxy.
- Missing L2/metadata/tier/daily marked equity means execution_eligible=false.
  Funding actual rows included in cash PnL but not reserved in q: risk compliance
  cannot PASS. Prototype Net R is explicitly incomplete (excludes funding).

This is a deliberate subset allowed for fixture/simulation by G0 review, NOT
implementation of all T01–T20. No claim that tests certify unimplemented gates.

## Run 01 — all five seven-day windows previously seen

Window: 2026-11-26 13:32 UTC to 2026-12-03 13:32 UTC; 120m loader warmup plus
in-window 200×15m detector warmup consumes approximately 50h before eligibility.
No historical execution-grade data or genuinely untouched test exists here.

| Symbol | Impulses | Pullback frozen | Candidate | Filled |
|---|---:|---:|---:|---:|
| SOL | 2 | 0 | 0 | 0 |
| XRP | 6 | 0 | 0 | 0 |
| DOGE | 6 | 1 | 0 | 0 |
| ADA | 3 | 1 | 0 | 0 |
| LINK | 6 | 0 | 0 | 0 |

23 impulses: 14 structural invalidations, 6 noncompact, 1 regime change, 2
pullbacks frozen then break timeout. Both cost scenarios have zero trades and
zero modeled cash PnL. This is **not** safety, positive expectancy or proof of
unprofitability; no payoff sample. It exposes feasibility/sparsity constraints.
UNKNOWN/RANGE regimes account for most eligible evaluation times; counters in
the JSON separate warmup, regime occupancy, impulse filters and terminal reasons.
Regime counters include warmup; use eligible occupancy for any statistical claim.

## Lessons and round 02

1. The strict four-alternating-pivot window and breakout/hold/retest combination
   is sparse even without positive finalization delay. Live latency may reduce
   opportunities further. Do not solve by claiming bar-open fills after signal.
2. Improve evidence before parameter selection: complete 50h warmup PRIOR to
   research start, positive-lateness fixtures, independent arrival replay,
   tick/metadata versions, execution book and marked portfolio ledger.
3. Round 02 adds full reducer-path and simulator accounting/deadline fixtures,
   then reruns identical frozen config to assert deterministic JSON parity.
   It is a **correctness rerun**, NOT another independent profit validation.
4. No thresholds loosened after run 01. Potential changes (regime definition or
   5m pullback anchor) require owner-approved 0.2 spec and new experiment ID,
   plus new unseen data for evaluation; do not tune to these five windows.
5. G0 remains NEEDS_REVISION. Risk/quote/latency/manual alert rules are not closed.
   Owner approval of research does not fabricate missing market data.

## Reproduce from /home/tuan/project/myproject/signalcryto

```bash
.venv/bin/python -B -m unittest discover -s tests -v
.venv/bin/python -B -m signaltrading.trend_feasibility \
 --source data/solusdt-batch-weekly.json data/xrpusdt-batch-weekly.json \
 data/dogeusdt-batch-weekly.json data/adausdt-batch-weekly.json \
 data/linkusdt-batch-weekly.json --ticks data/trend-tick-assumptions.json \
 --output data/trend-feasibility-01.json
```

Tick JSON is local experiment input (data directory ignored). Create it with
the explicit assumptions above if reproducing in a clean checkout. Prototype
modules use Decimal and existing Candle validation; no new dependencies.

Artifacts: data/trend-feasibility-01.json (first run),
data/trend-feasibility-02.json (same-config rerun), data/trend-tests-result.txt.
The solution remains user-reviewed source of truth; this document does not
rewrite it or claim research gates passed. No execution/live alert promotion.