# 1-2-3 continuation experiment 01

Development only, not approved solution/profile, no live orders or alerts.
Frozen before run: 1h EMA20/EMA50 alignment and EMA20 slope over three bars,
close above/below EMA20. Update trend ONLY on completed 1h bars. 15m strict
2-left/2-right pivots (known only at second right close), last three alternating
L-H-L with higher last low for Long, H-L-H with lower last high for Short.
Points must have strictly increasing timestamps and lie within 8h. Point 2 must
be beyond point 3 in trade direction. Already-broken pattern at confirmation is
rejected, never entered retroactively. Each pivot triple used at most once.

Buffer=max(2 assumed ticks,.1 ATR14 15m); stop beyond point 3. TTL 60m from
pattern known time, strict expiry. Later closed 5m break of point 2 triggers
variant A; variant B waits a later 5m retest in +/-buffer, close back beyond
buffer and trend-colored body, strict 15m retest TTL. Stop invalidation/regime
change wins confirmation. Cooldown 60m after candidate. No intrabar entry.

OHLC approximation: one EXTRA 1m entry delay, 2R target, max hold 240m (changed
from 60m EMA study, so cannot attribute results solely to entry rule).
Complete horizon required; stop-first same-bar ambiguity and gap-aware stop.
Reuse exploratory execution gates, fixed .05% fee/.1% adverse slip per side,
double-cost stress. Same sizing .25% modeled risk and <=2x notional. Fees and
funding included in cash PnL; funding not in sizing reserve/Net R. No L2, lot
constraints, daily marked latch, verified margin/liquidation or portfolio model.
Everything stays execution_eligible=false. Tick sizes explicit local assumptions.

Six previously inspected sources BTC/SOL/XRP/DOGE/ADA/LINK, window ending
2026-12-03 13:32 UTC. No fresh holdout, only ~7 days, initial ~50h warmup within
window. No parameter sweep. Both modes reported, not pick best per symbol.

## Observations at base costs

| Symbol | Break trades | Winners | Net VND | Retest trades | Retest net VND |
|---|---:|---:|---:|---:|---:|
| SOL | 2 | 1 | +12,695 | 0 | 0 |
| XRP | 3 | 0 | -26,646 | 1 | -8,072 |
| DOGE | 3 | 0 | -58,697 | 0 | 0 |
| ADA | 1 | 0 | -24,964 | 0 | 0 |
| LINK | 2 | 0 | -26,214 | 0 | 0 |
| BTC | 5 | 2 | +19,708 | 0 | 0 |

Independent 10m VND accounts, NOT one portfolio. Break count 16, wins 3; retest
count 1, wins 0. Stress changes accept/reject, no paired-trade cost comparison.
The small BTC/SOL gains do not establish edge; no side/strategy promoted.
Retest rules are sparse even before realistic bar-finalization latency.

Reproduce from `/home/tuan/project/myproject/signalcryto`:
`.venv/bin/python -B tools/run_pattern123.py` (offline cached inputs required).
Artifacts: data/123-break-01.json, data/123-retest-01.json and corresponding
*-result.txt. Tests: tests/test_pattern123.py plus existing execution tests.

Next lessons: extend warmup before window and obtain preregistered longer data;
analyze fee/timeouts/false-break contributions and side performance, do not add
chart patterns until there is evidence. No iterative holdout tuning until profit.

## Ledger diagnostics round — no signal/exit thresholds changed

Added explicit rounded stop, raw entry/exit, per-unit fees, modeled slippage
drag and normalized exposure to the simulator ledger. Reran both variants on
the identical cached input. Cash reconciliation:
gross_after_slippage - actual modeled fees + funding = net PnL, within 1e-6 VND.
Slippage drag is separately descriptive for the SAME filled path, not the PnL
of a different zero-cost strategy (whose selection/targets would differ).

Base breakout, descriptive pooled accounts:
- 16 fills, 3 wins, net -104,118.67 VND, PF .5190.
- Stops: 6, net -149,662.41; targets: 3, net +112,345.72.
- Timeouts: 7, all net negative, net -66,801.99.
- Long: 6 fills, zero wins, -96,522.33; Short: 10 fills, 3 wins, -7,596.34.
- Fees 31,257.41; slippage drag 62,514.80; funding credit 509.02 VND.
- Gross after slippage already -73,370.28, so fees alone do not explain failure.

No portfolio claim: PnL sums separate symbol accounts with independent capital.
Mean Net R currently excludes funding and is labeled accordingly. No inference
that every stopped trade was a false breakout or intentional stop hunting.
Stress Short positive PnL uses only 2 fills, not robust evidence.

Next preregistered research proposal (NOT yet run): use >=300 days if available,
warmup >=60h BEFORE entry window, 60/20/20 calendar split with 60-day untouched
test and embargo/exit tails. Preserve baseline and compare at most one separately
registered timeout rule on development, with exit chosen before opening test.
Do not disable Long, select BTC/SOL or optimize cost assumptions based on this
week's outcomes. Need independent quote/slippage evidence and execution-grade
forward paper before G2/G3 promotion. Historical funding, lot and metadata gaps
remain blockers, not numeric zeros. Unknown outcome retained as coverage failure.

Reproduce diagnostics from project root:
`.venv/bin/python -B -m signaltrading.research_diagnostics --input data/123-break-01.json data/123-retest-01.json --output data/pattern123-diagnostics.json`

Tests added for exact component reconciliation, missing component handling and
side/exit grouping. Full suite: 125 tests passed at this round. Strategy remains
not qualified; no real orders or live alerts enabled.