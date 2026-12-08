# Fixed altcoin exploratory batch

Runner: `/home/tuan/project/myproject/signalcryto/tools/run_altcoin_batch.py`.
Run from project root with `.venv/bin/python -B -u tools/run_altcoin_batch.py`.

Universe fixed BEFORE examining results: SOLUSDT, XRPUSDT, DOGEUSDT, ADAUSDT,
LINKUSDT. This is an illustrative universe, not a claim of all-market coverage,
point-in-time liquidity ranking or a set selected for profitable performance.
All runs use the same server-minute end, seven days plus two-hour warmup.
Each symbol uses an independent 10m VND paper account, 25% equity margin and 20x
proxy; do not sum balances as one capital-constrained portfolio. Models remain
unchanged: original Lifecycle, 5m/15m aligned variant, post-pump Short; base and
double costs. Weekly and post-pump documentation limitations apply in full.

Download each symbol sequentially and stop the entire batch at the first failed
subprocess (including rate limiting). Log and summary identify the failed symbol;
never present missing symbols as zero-trade successes. JSON summary is updated
after each completed symbol. No order, credential or Telegram APIs are used.
The runner performs public data HTTP requests; respect Binance limits and do not
automatically relaunch after 429/418. Raw responses are cached by existing code.

The last two-day slices are chronological, not guaranteed untouched research.
Repeated strategy selection on their results would contaminate them. Seven days
and few trades cannot establish a reliable profit or 70% win rate. Report zero
signals, rejected entries and net losses equally. No automatic promotion to live.