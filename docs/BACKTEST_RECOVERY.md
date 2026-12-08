# Backtest recovery — 2026-12-07

## What was repaired

Six Python sources contained NUL bytes. Original bytes, SHA256 records and the
generated project bytecode were preserved under
`/home/tuan/project/myproject/signalcryto/data/recovery-20261207T102813Z`.
No credentials, watcher/autostart settings or exchange orders were changed.

- `signaltrading/long_short_research.py` was restored byte-for-byte from Git HEAD.
- The damaged M1 simulator tail, study launchers and two test files were
  reconstructed using intact contracts, documentation and surviving bytecode.
  This is semantic recovery, **not** restoration of the original source hash.
- Invalid import caches were quarantined rather than deleted. `-B` prevents new
  cache writes; it does not stop Python reading an existing broken cache.
- `signaltrading.research_health` detects invalid sources and bytecode without
  importing research modules. Optional cache quarantine never repairs sources.
- `signaltrading.symbol_backtest` provides explicit prepare/offline replay/
  summary/verification commands for one public USDT perpetual instrument.

The recovered simulator matched 160 deterministic path fixtures and a serial
account fixture against the surviving bytecode. All 4 original M1 and 28 original
VWAP tests recovered from bytecode passed. Regression tests are retained as
normal Python source, not a runtime dependency on the recovery bytecode.

Final verification: **226 source unit tests passed**; all **85 Python source
files** compiled, with no remaining source/cache errors reported by the health
check. A second offline SKYAI replay reproduced results, funnels and candidates
exactly. CLI help and the Telegram experimental opt-in rejection gate also passed.
There are non-fatal ResourceWarning messages from existing HTTP-error mocks in
the test suite. Terminal shell integration still sometimes misreports completion;
actual child return codes and logs are saved in `data/recovery-validation/`.

## Historical artifacts are not repaired by changing hashes

The existing M1/ETH report JSONs and two documentation files also contained NULs.
The JSONs remain preserved and must not be called verified reports. New source
hashes cannot validate old artifacts. Use a new report path, never overwrite the
old reports or edit their manifests to pass a verifier.

`tools/run_m1_study.py` now runs in the foreground. `start` is an alias for `run`,
not an implicit background process. `--cache` is explicit; `forward-smoke` is not
started from the recovered launcher. The ETH helper retains preparation and
strict hash/accounting verification; its default new report is
`data/eth-m1-pullback-recovered-01.json`. `--baseline` requires an intact baseline.
The old `tools/check_m1_release.py` still targets the original damaged artifact;
it is not evidence that a new report passed.

## Run on Linux / WSL

From `/home/tuan/project/myproject/signalcryto`:

```bash
/home/tuan/project/myproject/signalcryto/.venv/bin/python -B -m signaltrading.research_health
/home/tuan/project/myproject/signalcryto/.venv/bin/python -B -m unittest discover -s /home/tuan/project/myproject/signalcryto/tests -v

/home/tuan/project/myproject/signalcryto/.venv/bin/python -B -m signaltrading.symbol_backtest prepare --symbol SKYAIUSDT --days 30 --cache /home/tuan/project/myproject/signalcryto/data/skyai-m1-recovery-01
/home/tuan/project/myproject/signalcryto/.venv/bin/python -B -m signaltrading.symbol_backtest summary --cache /home/tuan/project/myproject/signalcryto/data/skyai-m1-recovery-01 --output /home/tuan/project/myproject/signalcryto/data/skyai-m1-recovery-01.json
/home/tuan/project/myproject/signalcryto/.venv/bin/python -B -m signaltrading.symbol_backtest verify --cache /home/tuan/project/myproject/signalcryto/data/skyai-m1-recovery-01 --output /home/tuan/project/myproject/signalcryto/data/skyai-m1-recovery-01.json
```

For a new offline replay, choose a **new** output filename:

```bash
/home/tuan/project/myproject/signalcryto/.venv/bin/python -B -m signaltrading.symbol_backtest replay --cache /home/tuan/project/myproject/signalcryto/data/skyai-m1-recovery-01 --output /home/tuan/project/myproject/signalcryto/data/skyai-m1-recovery-02.json
```

Preparation freezes scope before price download; subsequent runs reuse the
registration and validate immutable inputs. HTTP restrictions/rate limits abort,
with no retry through alternate endpoints. Replay and verify make no network calls.
No Telegram, private account requests, API keys or order APIs are involved.

## Observed SKYAI smoke study

Fixed period: **2026-11-07 00:00 UTC to 2026-12-07 00:00 UTC exclusive**. This
excludes the current day's pump and is not a test of the missing screenshot or
an untouched holdout. 43,200 study minutes plus 1,440 warmup minutes; 13 observed
zero-volume minutes were retained and invalidated/reset affected detector state.

Unchanged M5 structure/M1 candle profile: break and retest, frozen 3R target,
30-minute maximum hold, one full waiting minute before simulated entry, stop-first
OHLC ambiguity, 5bps fee and adverse slippage per side, separate 2x-cost replay,
historical funding. Paper equity is 10,000 USDT per independent scenario, not the
user's account. Default historical sizing is 1% modeled risk with a 2x notional cap.

| Period | Break candidates / fills / net USDT | Retest candidates / fills / net USDT |
|---|---:|---:|
| Development | 7 / 1 / +12.59 | 2 / 0 / 0 |
| Validation | 1 / 0 / 0 | 0 / 0 / 0 |
| Chronological check | 7 / 0 / 0 | 2 / 0 / 0 |

Only one base-cost Short completed, at timeout. All Long candidates were rejected
by execution gates; no Long edge was demonstrated. All 2x-cost scenarios have zero
fills. One winning development trade is **not** a reliable win-rate estimate.
State remains `INSUFFICIENT_EVIDENCE`, `WATCH_ONLY`, `execution_eligible=false`.

The verifier checked hashes, delayed fills, raw-funding cash equations and account
reconciliation across 12 result groups. The two ledger rows checked include the
same trade in a side-only account: **one distinct trade**, not two independent wins.
OHLC does not certify actual quotes/depth, venue lot/margin/liquidation or manual
notification latency. No profitability or live-trading promotion is claimed.

Evidence: `/home/tuan/project/myproject/signalcryto/data/recovery-validation/`
and `/home/tuan/project/myproject/signalcryto/data/skyai-m1-recovery-01.json`.