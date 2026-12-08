# Seven-day Binance lifecycle account experiment

Run from `/home/tuan/project/myproject/signalcryto`:

```bash
.venv/bin/python -B -m signaltrading.weekly_backtest \
  --end-ms 1796177340000 --output data/weekly-momentum-backtest.json
```

Window: 2026-11-25 02:09 UTC to 2026-12-02 02:09 UTC, exclusive end.
Public USD-M Futures only. No credentials, Telegram or order API calls.
For a user-selected FIGHT case study (no all-market ranking claim):

```bash
.venv/bin/python -B -m signaltrading.weekly_backtest --symbol FIGHTUSDT \
  --output data/fight-weekly-backtest.json
```

Default window ends at the latest completed server minute; use the report's
end_ms with --end-ms to reproduce it. This sample was selected after observing
FIGHT price action; a chronological holdout label does not make it untouched.
Coverage distinguishes zero-volume candles from missing minute boundaries. The
detector invalidates and rewarms on zero volume; its data_gaps counter includes
these invalidations and must not be interpreted as missing candles alone.
Cached HTTP inputs have SHA256 hashes in the finished report.
Uncached data requests run sequentially with a one-second pause. HTTP 429/418
stops the run; do not automatically relaunch or bypass the server's Retry-After.

## Frozen experiment

Each UTC day, use the preceding FULL UTC day's open-to-close percentage gain.
Select the top five with gain>=10%, excluding BTC/ETH, among currently active
USDT coin perpetuals listed before the ranking period. This avoids using the
end-of-week winners to select earlier trades, but still has survivorship bias.
All daily-history fetches must succeed or ranking aborts; no silent partial universe.
Download 1m trade-price candles, 1m mark candles and historical funding for selected
symbols. Do not bypass access restrictions if Binance rejects the request.

Use the existing fixed Lifecycle detector without threshold optimization. At
decision attach the last two complete 5m and 15m candle close directions.
Compare two predeclared models: baseline, and same-direction 5m+15m alignment.
These are NOT three independent execution timeframes: execution remains 1m.
Five days development, final two days holdout, plus descriptive full-window run.
Reject crossing horizons. Each split starts a separate 10m VND account; do not
sum final balances across experiments.

## Capital / execution

- 10,000,000 VND initial equity; constant VND/USDT conversion assumed.
- Each entry: 25% CURRENT realized equity margin, 20x notional, serial one position.
- Entry delayed one extra minute, adverse chase<=0.3%, structural stop 0.3%-<4% away.
- 2R target, 30m hold, require full continuous horizon and mark coverage.
- Base fees 0.05% per side, adverse slippage 0.1% per side; also test doubled costs.
- Historical funding charged on entry notional adjusted by funding mark/entry price.
- Stop wins ambiguous candles. If mark reaches 4% adverse from entry, forced-close
  PROXY wins ambiguity. This is deliberately conservative intrabar ordering, NOT
  Binance's maintenance-margin or liquidation calculation.
- Isolated-collateral loss cap is a simplified assumption, NOT cross margin.
  Liquidation fees, actual tiers, mark/last execution basis, partial fills and exact
  lot/tick sizes remain unmodeled. Gap and funding ledger is not exchange-certified.
- Report drawdown on realized equity; intratrade drawdown can be worse.

"Correct signal" means executed trade net PnL>0 after modeled costs. Report
candidates/rejections/trades separately: filtered signals are not wins. >70% win
rate AND positive net profit is an observed target, not proof or a guaranteed gate.
No repeated holdout optimization to force the target. A failing result remains
failing. Unit-test correctness and strategy profitability are different outcomes.
Small samples and seven days cannot establish a stable >70% win probability.

## Tests

`tests/test_weekly_backtest.py` covers prior-day selection, incomplete higher
timeframe exclusion, mark-proxy/target ambiguity, funding, equity sizing, occupied
account rejection and opposite-context rejection. Existing Lifecycle tests remain
mandatory. Reports and raw cache are ignored by Git.