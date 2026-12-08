# Session VWAP expanded study — preregistration 2026-12-05

Status at registration: not yet run. Offline/paper research only. No original Pine
source has been supplied, so this remains the independent implementation described
in SESSION_VWAP_RESEARCH.md, not a reproduction of the advertised indicator.

## Fixed scope, before observing new PnL

- Same explicit six-symbol case-study universe: BTCUSDT, SOLUSDT, XRPUSDT,
  DOGEUSDT, ADAUSDT, LINKUSDT. No ranking by subsequent performance. Selection
  bias and survivorship bias remain: not a historical all-market universe.
- UTC interval [2026-05-01, 2026-11-01), six completed archive months.
- Development [May 1, September 1); validation [September 1, October 1);
  chronological holdout [October 1, November 1). Existing project research may
  have inspected these months: no claim of genuinely unseen statistical test.
- No parameter fitting, strategy selection or stop widening during this run.
  Reuse Config(), features(), candidates(), simulate() from the frozen baseline.
- Same four hypothesis/exit combinations, two cost scenarios. Fees 0.05%/side,
  adverse slippage 0.1%/side; stress doubles both and independently reruns gates.
  These are assumptions, not verified exchange/account fees or measured spread.
- Risk budget 10 USDT including modeled stop costs, <=1000 USDT notional, fixed
  independent symbol accounts. A sum across accounts is NOT a portfolio return.
- Signal 5m; execute using original 1m candles; one extra minute waiting; 60m
  maximum hold; frozen stop/target; stop first on ambiguous bar; no pyramiding.
- Full execution horizon must remain inside session and evaluation partition.
  Disallow signals during first 100 minutes of validation/holdout (20*5m feature
  lookback embargo); prior bars can warm features but not carry a position/setup.
- Historical ticks use the existing explicit assumptions, not verified metadata.
  No leverage, real execution, Telegram, bot changes, API keys or auto-start.

## Data

Official public monthly Binance USD-M archives, 1m klines and their published
SHA256 checksums. Cache ZIPs and checksums; never overwrite silently. A download
is written via a temporary file and renamed after completion. Respect HTTP
418/429/451 and access restrictions: abort, no proxy/region/source substitution.
Missing archives, checksum mismatch, gaps, duplicates, malformed OHLCV or zero
volume abort the affected full experiment; no favorable-day omission.

Funding: public /fapi/v1/fundingRate, paginated with inclusive bounds and strictly
advancing times. Preserve raw mark price for signed funding charges; missing
required fields fail. Include the same conservative exit-candle debit policy.
Empty funding responses fail; detect gaps >12h as insufficient coverage rather
than assume absent funding means zero. This check is conservative, not proof of
complete exchange funding provenance or unchanged historical settlement rules.

Record input SHA256/size, settings, code hashes, coverage and timestamps. Verify
input/code integrity again after replay. No historical BBO/depth claim: fixed
slippage approximates friction, not real fills. Funding not reserved in sizing;
lot steps/min-notional/margin/liquidation and marked-equity drawdown unmodeled.

## Reporting, frozen before first run

- Each variant: development, validation, holdout and all-period trade counts,
  net PnL, mean net R, win rate, profit factor, costs, exits and closed-PnL drawdown.
- Side, symbol and month breakdown, candidates and rejection reasons. Keep all
  variants, including negative/zero results. Never add PnL across variants.
- Day-cluster bootstrap 95% intervals for mean net PnL/trade, resampling UTC
  days including zero-trade days (2000 draws, fixed seed); <20 active trade days
  gives INSUFFICIENT_BLOCKS and no interval. Day independence is an approximation,
  and multiple-variant comparisons are NOT multiplicity-corrected.
- Operational status always RESEARCH_ONLY. Positive point PnL != established edge.
  Need independent unseen/forward paper, cost realism, capacity, portfolio/marked
  risk, uncertain expectancy and the existing validation gates before promotion.

## Validation before/after run

Retain baseline unit suite; add archive checksum/header/order validation, funding
pagination/gap handling, strict partition and embargo tests, rejection accounting,
day-cluster uncertainty and aggregate-ledger reconciliation. Verify real-data
prefix invariance and independently calculate VWAP/sigma at sampled timestamps.
Record actual results below only after a completed backtest.