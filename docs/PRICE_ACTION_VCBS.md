# Price action (VCBS article) — rules, backtest, PnL

> **Verdict (2026-12-04): do NOT trade this method, live or with leverage.**
> None of the coded rules has a positive edge after fees, slippage and funding:
> 1h/4h/1d over 2–6 years and 46 variants on 5m (top-volume and top-gainer coins,
> fixed / partial / trailing exits, 1h trend filter) all end with net R <= 0.
> The best 5m rows only break even; trend pin bar / engulfing loses significantly;
> x20 fixed margin wipes out most variants and x50 liquidates all of them.
> Do not re-tune thresholds on these windows to find a winner: that is overfitting.
> Reopen only with a new hypothesis tested on an untouched period, starting in paper.

Status: research only, no execution. Source article:
<https://www.vcbs.com.vn/chi-tiet-kien-thuc-co-ban/phuong-phap-price-action>
(content read from `/api/v1/basic-knowledges/phuong-phap-price-action`).
Code: `signaltrading/price_action.py`, tests: `tests/test_price_action.py`.

## 1. What the article says (three components, three strategies)

Components: (1) market structure — uptrend HH/HL, downtrend LH/LL, sideways;
(2) value zones — support/resistance where price reacted before; (3) confirmation —
candle patterns (pin bar, engulfing) and chart patterns (neckline breaks).
Checklist example given by the article: a pin bar counts only if wick >= 2x body.
Remedies for false breaks it lists: wait for the close, the retest, volume.

| Strategy | Condition | Signal | Entry / stop |
|---|---|---|---|
| 4.1 Trend | Uptrend, pullback to old high just broken or to rising trendline | Bullish pin bar / engulfing | At confirmation close; stop below signal candle low (mirror for shorts) |
| 4.2 Reversal | Long-term support, double bottom / inverse H&S | Neckline break or bullish engulfing at 2nd bottom | On the break or after a successful retest |
| 4.3 Breakout | Sideways range or ascending triangle | Long-body close above resistance + volume spike | On the breakout close or on the retest of the broken level |

## 2. Coded rules (pre-registered, not tuned)

- Pivots: fractal k=3, known only 3 closed bars later. Structure from the last two
  confirmed highs and lows. ATR = Wilder 14.
- Pin bar: wick >= 2x body and >= 60% of range. Engulfing: opposite-colour body engulfed.
- Trend: zone = previous swing high (long) or trendline through the last two lows;
  wick within [level - 1 ATR, level + 0.25 ATR], close back on the trend side.
  Stop = signal extreme -/+ 0.1 ATR. Target 2R, timeout 40 bars.
- Reversal: double bottom/top, bottoms within 0.5 ATR, >= 5 bars apart, prior move
  >= 1 ATR beyond the neckline; first close through the neckline. Stop beyond the
  extreme + 0.1 ATR; target = measured move (neckline +/- pattern height); timeout 60.
  Inverse/regular H&S not coded (needs a boundary algorithm, see TECHNICAL_ANALYSIS_APPLICATION).
- Breakout: 20-bar range <= 3 ATR; breakout candle range >= 1 ATR, body >= 60% of
  range, volume >= 1.5x range average. Stop = range midpoint; target 2R; timeout 40.
  `retest`: limit at the broken level for 10 bars instead of a market entry.
- Execution: market entry at the next open; intrabar stop/target tie = stop; gaps fill
  at the open; taker fee 0.05%/side, slippage 0.02% per market fill, real funding.
  One position per symbol and strategy.
- Account: 10,000 USDT, 0.5% risk per trade, notional capped at 5x equity.

## 3. Results (BTC, ETH, SOL, BNB, XRP USDT-M perpetuals)

Two years, 2024-12-01 to 2026-12-01 (`data/price-action-backtest.json`):

| TF | Strategy | Trades | Win % | Avg net R | t | Net R | Equity 10k -> | Max DD |
|---|---|---|---|---|---|---|---|---|
| 4h | trend | 547 | 32.5 | -0.126 | -2.1 | -69.2 | 6,959 | 31.2% |
| 4h | reversal | 213 | 56.8 | -0.122 | -2.2 | -26.1 | 8,756 | 16.1% |
| 4h | breakout | 88 | 40.9 | +0.043 | +0.3 | +3.8 | 10,171 | 5.6% |
| 4h | retest | 60 | 31.7 | -0.115 | -0.6 | -6.9 | 9,645 | 7.8% |
| 1h | trend | 2322 | 32.6 | -0.231 | -7.9 | -535.5 | 634 | 93.9% |
| 1h | reversal | 909 | 61.1 | -0.085 | -3.3 | -77.1 | 6,737 | 37.5% |
| 1h | breakout | 388 | 40.2 | +0.012 | +0.2 | +4.6 | 10,102 | 10.5% |
| 1h | retest | 272 | 33.8 | -0.147 | -1.7 | -40.1 | 8,112 | 27.2% |

Six years, 2020-12-01 to 2026-12-01 (`data/price-action-backtest-6y.json`):

| TF | Strategy | Trades | Win % | Avg net R | t | Net R | Equity 10k -> | Max DD |
|---|---|---|---|---|---|---|---|---|
| 1d | trend | 306 | 32.4 | -0.074 | -0.9 | -22.8 | 8,844 | 16.7% |
| 1d | reversal | 107 | 52.3 | -0.143 | -1.8 | -15.4 | 9,250 | 12.4% |
| 1d | breakout | 35 | 45.7 | +0.241 | +1.0 | +8.4 | 10,421 | 2.0% |
| 1d | retest | 26 | 38.5 | +0.127 | +0.4 | +3.3 | 10,158 | 3.5% |
| 4h | trend | 1697 | 32.1 | -0.132 | -3.9 | -224.1 | 3,092 | 70.9% |
| 4h | reversal | 664 | 60.1 | -0.061 | -2.0 | -40.5 | 8,120 | 22.0% |
| 4h | breakout | 227 | 33.5 | -0.124 | -1.4 | -28.1 | 8,643 | 20.4% |
| 4h | retest | 170 | 29.4 | -0.179 | -1.7 | -30.4 | 8,550 | 21.0% |

## 4. Findings

- No coded variant shows an edge after costs. Trend pin/engulfing is negative even
  gross and significantly negative after costs on 1h/4h (t -7.9 and -3.9).
- Costs scale with 1/stop distance: 1h trend stops are ~0.7% so fees+slippage take
  ~0.18R per trade; on 1d they take ~0.03R. Lower timeframes are structurally worse.
- Reversal: win rate 52–61% but the measured-move target is only ~0.7R of the
  stop, so it loses. A high win rate alone is not evidence of profit.
- Breakout: the only non-negative family; 1d +0.24R/trade on 35 trades, t = 1.0,
  negative in-sample and positive out-of-sample, and the 4h 2-year gain turns
  negative over six years. Treat as noise until more independent data says otherwise.
- Leverage: with 0.5% risk, implied notional was 0.05–0.7x equity. Leverage is an
  output of risk/stop, not an input; e.g. x20 with a 1.5% stop risks 30% per loss.

## 4b. 5m on as-of daily universes (`signaltrading/price_action_5m.py`)

2026-06-01 to 2026-12-01, split 2026-09-01, 2,504 symbol-days on 303 symbols.
Each UTC day: top 10 by previous-day quote volume, and top 5 previous-day gainers
with >= 50M USDT volume. Exits: fixed 2R, partial (50% at 1R, stop to breakeven,
rest 3R), trail (1.5 ATR once 1R is reached). Cost gate = RISK_POLICY 25% rule.
Report: `data/price-action-5m.json`, log: `data/price-action-5m-run.log`.

- All 46 variants have negative net R. Without the cost gate, 5m stops are a median
  0.34% on top-volume coins and costs take 0.39R per trade (trend: -7,670R, t -42.8).
- Best rows are retest + partial: -2.7R (top volume, 615 trades) and -0.6R (top
  gainers, 725 trades), t ~ 0, i.e. break-even before any edge; gross +52R / +45R
  is fully consumed by fees.
- 1h structure filter cuts trade count by ~2/3 and reduces losses, but stays negative.
- Fixed-margin profiles (10% margin per trade): x50 liquidates every variant
  (hundreds of liquidations); x20 ends in -50% to -100% for most rows. The single
  positive x20 row (gainers retest partial, 10k -> 22k with 58% drawdown) has net
  R ~ 0 and is a stop-width weighting artefact selected from 46 variants; it is not
  evidence of an edge.
- Risk-based sizing at 0.5% risk gives median notional 0.15–0.7x equity: leverage
  above ~x3 on 5m only increases the cash lost per stop, it does not add edge.

## 5. Not tested / limitations

H&S, triangles, trendline breaks drawn by eye, discretionary zone selection, volume
profile, partial exits. Five large-cap symbols only; float math; drawdown sampled at
entries. Changing thresholds after reading these numbers and re-running on the same
window would be overfitting: any new variant needs a new, untouched period.

Run: `.venv/bin/python -m signaltrading.price_action [--intervals 1d 4h --start 2020-12-01]`.
