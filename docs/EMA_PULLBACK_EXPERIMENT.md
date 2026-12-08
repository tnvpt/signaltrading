# EMA pullback experiment 01 — exploratory, not approved trading

Alternative to the reviewed structure prototype; does NOT rewrite G0 or solution.
Registered before first run: 15m EMA20>EMA50 and EMA20 above its value three
completed bars ago for UP (opposite DOWN); last CLOSED 15m price must agree.
5m touches EMA20 and closes on trend side, bullish/bearish body, location >=.6
Long / <=.4 Short. Stop beyond last three complete 5m extremes with
max(2 assumed ticks,.1 ATR5m) buffer. Later 1m closes beyond confirmation candle
extreme+buffer within strict 10m deadline. Stop touch invalidates first.
30m cooldown after candidate; no mandatory second retest. EMA/ATR formulas use
existing project helpers. Prefix-only closed data, no LLM signal generation.

Execution hypotheses also differ from structure baseline and must be logged:
adverse drift<=max(.5 ATR,.3% trigger); stop distance .25-4 ATR;
modeled costs<=50% stop distance and net target RR>=1. Other OHLC assumptions
unchanged: extra 1m delay, 2R target, 60m complete horizon, stop-first, fee .05%
and adverse slippage .1% per side, cost stress doubles both. These looser gates
are explicitly NOT accepted G0 criteria, never execution_eligible.
Risk .25% equity modeled, notional cap 2x; independent symbol accounts, no lot/
book/margin/daily marked latch validation. Funding included in cash, not sizing
reserve or Net R. Net R metric is not review-compliant. No private APIs/alerts.

Run 01 had a code mistake: current 1m price was used in final trend condition.
Run 02 fixes it to last closed 15m price. Retain both artifacts; run 01 invalid
for intended regime semantics. Do not describe the bugfix as strategy optimization.

## Five-symbol development observations, run 02

Same previously seen 7-day windows ending 2026-12-03 13:32 UTC, not independent
holdout. Each account starts 10m VND, fixed FX normalized PnL assumptions.

| Symbol | Base trades | Net-positive trades | Net VND |
|---|---:|---:|---:|
| SOL | 9 | 3 | +13,786 |
| XRP | 12 | 4 | -48,689 |
| DOGE | 13 | 5 | -39,191 |
| ADA | 20 | 7 | -137,869 |
| LINK | 17 | 3 | -186,732 |
| BTC (benchmark extension) | 9 | 2 | -42,198 |

71 fills, 22 net-positive. This is descriptive pooled counts across independent
accounts, NOT one portfolio return. Four of five accounts lose. Do not select
SOL after observing results and call it validated. Stress changes accepted
trades, so higher stress PnL can reflect selection, not improved execution.

Lessons: zero fills was not unavoidable, but more fills does not imply edge;
transaction costs consume short-horizon payoff; strong losses on LINK/ADA argue
against promotion. No continuous tuning on these windows. Next distinct study
should preregister longer holding/timeframe/cost assumptions, obtain adequate
pre-window warmup and a new calendar holdout; no guarantee of a winning model.
BTC extension uses the identical hypothesis/window, not a separately optimized
setup. Record its outcome even if unfavorable.
BTC produced 40 candidates, 9 base fills, 2 winners and -42,198 VND. Double-cost
scenario accepted only one trade (+6,938 VND), not evidence of robustness.
Across six independent accounts: 80 fills, 24 winners (30%); no pooled portfolio
profitability claim. The extension does not rescue the hypothesis.

Artifacts: data/ema-pullback-01.json, data/ema-pullback-02.json,
data/ema-tests-result.txt. Local tick assumptions in data/trend-tick-assumptions.json.
All results remain development OHLC feasibility only, not G1/G2/G3 signoff.