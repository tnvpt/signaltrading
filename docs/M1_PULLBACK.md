# M5 structure / M1 candle pullback — experiment registration

Registered 2026-12-05 before this profile's first historical run. Research and
paper/watch alerts only. No order execution, no promised positive PnL. This
profile does not replace existing watchers, risk policies or autostart services.

## Frozen baseline

- Consume completed, consecutive positive-volume 1m candles; aggregate complete
  UTC 5m bars. A gap/conflict invalidates the setup and resets warmup.
- Warmup: 50 completed 5m bars. Strict 2-left/2-right swings are usable only when
  the second right bar closes. Last four alternating pivots, no older than 24
  completed 5m bars: higher highs/lows => long, lower highs/lows => short.
  Otherwise no trade. Ties/outside ambiguity => no trend.
- Location: a reversal candle must touch within 0.30 ATR14(5m) of one of the
  latest four confirmed M5 pivot prices. It must close back on the trend side
  of that level, within a 0.05 ATR buffer. ATR uses Wilder smoothing.
- Trigger candle: bullish/bearish body engulfing of the preceding opposite
  candle, or directional pin bar with rejection wick >=2 bodies, body >=10%
  of range and close in the trend-side 35% of its range. No future labels.
- Freeze stop beyond the five-minute rolling 1m pullback extreme by
  max(2 ticks, 0.05 ATR5). Stop distance: 0.30..2.0 ATR5.
- Two variants ONLY: `break` waits for a LATER M1 close beyond the trigger
  candle's high/low plus buffer; `retest` additionally waits for a LATER M1
  retest and directional close. Signal candle cannot confirm its own break.
- Setup TTL 5 minutes; retest TTL 3 minutes; cooldown 10 minutes. Regime change,
  structural stop touch, data failure or expiry wins over confirmation.
- Freeze target at 3R from candidate close; reject if an already confirmed M5
  pivot obstacle lies before target. No moving target to repair worse fills.
- Risk model: default 1% paper equity including explicit costs; gross notional
  cap 2x equity; one portfolio position across all symbols; 3x paper leverage.
  Size is calculated before leverage. Decimal, lot rounding DOWN; never increase
  size to satisfy minimum notional. Liquidation/venue margin check UNKNOWN.
- OHLC replay: fill no earlier than one complete minute AFTER decision (one
  skipped bar), adverse entry/exit slippage 5bps each, taker fee 5bps each;
  2x cost stress also reported. Costs are assumptions, not account fee claims.
  Gap through stop fills at adverse open; both barriers in one bar => stop
  first. 30m timeout. Missing path is DATA_INCOMPLETE, never a free skipped loss.
  Actual historical funding charged by side; no future funding rate used in size.
  Reserve explicit 10bps adverse funding allowance for sizing; excess reported.
  OHLC cannot validate subminute fills, spread/depth, mark liquidation or manual
  notification latency. No live eligibility is claimed from candle backtests.

## Fixed study / no profit chasing

Fixed universe: BTC, SOL, XRP, DOGE, ADA, LINK USDT. Existing verified monthly
archives May–October 2026 are REUSED, previously explored data, not an untouched
test. Development May–August, validation September, chronological check October.
Embargo 60 minutes at each split, purge max-hold+entry-delay at its end. Detector
starts fresh per split, warmup allowed only from earlier prices; no active setup
crosses split boundary. Baseline and retest are both reported, including losers,
each side and symbol, plus 2x cost stress. No symbol dropping or hidden sweep.
No re-tuning based on October results. A new independent forward sample is needed.
No automatic promotion to live trading, even with positive PnL.

Historical qualification requires positive validation and chronological-check
net PnL, >=100 completed trades in each, PF>=1.2, nonnegative 2x-cost PnL,
and <=5% marked drawdown. These are governance gates, not guarantees. They do
not erase reused-data, OHLC or missing liquidation/depth limitations. If no
variant qualifies, report REJECTED_NO_EDGE / INSUFFICIENT_EVIDENCE and keep
actionable trading alerts disabled. Experimental WATCH_ONLY can be explicitly
enabled separately; it is not an instruction to enter a position.

## Alerts

Separate CLI, no modification to existing service. Current active USDT coin
perpetual metadata, tick/lot/min-notional filters; selected symbols or volume
ranked liquid universe. REST warmup never sends catch-up alerts. Completed M1
bars only; stale/gapped data blocks signals, disconnect resets setup. Current
book ticker checks spread/drift, but not full depth or liquidation. Default
stdout/JSONL; Telegram opt-in, allowlisted existing configuration, durable dedup,
expiry, no blind resend after uncertain delivery. WATCH_ONLY, absolute UTC
decision/expiry, fixed entry reference/SL/TP, paper sizing and skip reasons.

## Evidence

Test synthetic long/short, pivot knowledge time, ties, later-bar trigger/retest,
expiry equality, duplicate/gap, future-prefix invariance, round-down sizing,
fee-aware R, min size rejection, funding sign, gap stops, stop-first, portfolio
exposure, delayed fills, alert expiry and dedup. Report actual commands/results.

## First run result — 2026-12-05

Verified 36 archive/checksum pairs: 264,960 one-minute bars per symbol,
1,589,760 bars total. Existing funding history validated; archive and source-code
hashes retained in `/home/tuan/project/myproject/signalcryto/data/m1-pullback-study-01.json`.
Paper starting equity 10,000 USDT per independent variant/period/cost run; these
are NOT the user's realized dollars. One serial shared portfolio across symbols.

| Period | Break trades / net USDT | Retest trades / net USDT |
|---|---:|---:|
| May–August development | 4 / -168.30 | 2 / +118.78 |
| September validation | 0 / 0 | 0 / 0 |
| October reused chronological check | 0 / 0 | 0 / 0 |

With 2x modeled fee/slippage, no trades survived. Zero trades is NOT proof of
profitability or successful validation. Retest's two development wins are far
too few and selected in a reused period; do not promote it as a profitable system.
No parameters were changed after viewing the results.

Break candidate funnel: 279 / 88 / 116 candidates by period, versus 41 / 12 / 19
for retest. Many candidates fail the one-minute delayed-entry drift cap or
transaction-cost gate. The blocker is not simply a lack of candle patterns:
the proposed tight M1 entry plus manual delay/cost requirements rarely coexist.
Do not remove these gates just to make a positive backtest. Full rejection counts
and both sides/symbol ledgers are in the artifact. A shorter-delay tick/quote
study is a separate registered experiment requiring suitable data, not a claim
that next-bar fills prove subminute feasibility.

Outcome: `REJECTED_OR_INSUFFICIENT`, `execution_eligible=false` for both variants.
Actionable/live trading alerts remain disabled. Experimental watch delivery is
available only by explicit opt-in; no Telegram token is read by default, no
exchange account/private API or order code is included. The scanner is standalone;
it does not monitor an existing manual position or reserve that position's risk.

## Commands (Linux/WSL)

Run from `/home/tuan/project/myproject/signalcryto`:

```bash
/home/tuan/project/myproject/signalcryto/.venv/bin/python -m unittest discover -s /home/tuan/project/myproject/signalcryto/tests -v
/home/tuan/project/myproject/signalcryto/.venv/bin/python /home/tuan/project/myproject/signalcryto/tools/run_m1_study.py summary
/home/tuan/project/myproject/signalcryto/.venv/bin/python /home/tuan/project/myproject/signalcryto/tools/verify_m1_study.py
/home/tuan/project/myproject/signalcryto/.venv/bin/python -m signaltrading.m1_watch --top 12 --duration 120 --output /home/tuan/project/myproject/signalcryto/data/m1-watch
```

At startup the scanner fixes up to 12 active coin USDT perpetuals ranked by
current quote volume >=10m USDT; selection is refreshed only on restart. It does
not claim to scan every Binance pair. `--symbols` chooses an explicit list.
Warmup downloads 350 closed M1 candles and never sends old candidates. Status,
sessions, observations and send outcomes are persisted. Polling is once per
minute after the boundary, not tick-speed, with no phone/manual latency guarantee.
Absolute expiry is 30s for WATCH_ONLY, whereas the conservative historical fill
model waits an additional full minute: they are deliberately NOT equivalent
execution models and the study does not validate the alert TTL or fills.

Explicit experimental Telegram command (only if user accepts unproven watches):

```bash
/home/tuan/project/myproject/signalcryto/.venv/bin/python -m signaltrading.m1_watch --top 12 --duration 0 --telegram --experimental-watch --env-file /home/tuan/project/myproject/signalcryto/.env --output /home/tuan/project/myproject/signalcryto/data/m1-watch-telegram
```

Do not use desired leverage to size positions. Paper reference is isolated 3x,
1% modeled loss including fees/slippage/funding allowance, 2x notional/equity cap.
Current filters round quantity down or reject. Full depth and liquidation remain
UNKNOWN; protective stops and risk budgets are not loss guarantees. Default
paper equity is 128 USDT, NOT account synchronization. No autostart changed.

Primary data reference: Binance Public Data
(`https://github.com/binance/binance-public-data`), futures UM monthly klines.
The public REST smoke loaded 350 closed bars each for BTCUSDT, ETHUSDT, SOLUSDT
and exited 0 without sending or placing orders. This is not a 24h soak test.

A subsequent 12-symbol multi-cycle public smoke also exercised warmup and setup
creation. Several overlapping REST candle tails differed across requests and
were rejected as DATA_INVALID, resetting warmup rather than sending. This is a
remaining data-quality/availability blocker, not a successful continuous-feed
qualification. The scanner now records previous/incoming conflicting closed
tail candles in status for diagnosis. It must not silently rewrite past signals
or ignore revisions to improve signal availability. No real Telegram send was
attempted; API acceptance/phone delivery remain unverified for this profile.

Final technical verification: 209 unittest tests passed (183 pre-existing +26
new), compile passed, independent report arithmetic/source/data hashes passed.
An attempted Telegram run without explicit experimental opt-in was rejected
before network access with exit code 2. Reliable subprocess exit statuses and
logs: `/home/tuan/project/myproject/signalcryto/data/m1-release-check-result.txt`.
These technical passes do not change the failed/inconclusive strategy outcome.