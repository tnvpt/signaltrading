# ETHUSDT M5/M1 study — recovery notice

## Artifact integrity, checked 2026-12-07

The original document and the following historical reports contained NUL bytes:

- `/home/tuan/project/myproject/signalcryto/data/eth-m1-pullback-study-01.json`
- `/home/tuan/project/myproject/signalcryto/data/eth-m1-study-verification.json`

Their original bytes and hashes were preserved under
`/home/tuan/project/myproject/signalcryto/data/recovery-20261207T102813Z`.
They were **not** regenerated in place or assigned new source hashes. This
replacement notice is not a byte-exact restoration or re-certification of the
old document/report.

## What surviving logs say, not newly verified ETH results

`/home/tuan/project/myproject/signalcryto/data/eth-m1-study-run-result.txt` records
a prior fixed May–October 2026 study using ETH, the same break/retest M5/M1
profile and base/2x-cost scenarios. It records one development Short in the
break variant, net **-48.537159719383829700 USDT** in a 10,000-USDT paper account;
validation/check and all retest cells had no fills. Those are historical log
observations, not results independently re-established from the damaged JSONs.
No profitable edge or current ETH entry follows from them.

## Repaired tooling

- `signaltrading/m1_backtest.py` was reconstructed against surviving bytecode;
  deterministic numerical fixtures matched the pre-corruption behavior.
- `tools/run_eth_m1_study.py` supports explicit `prepare`, `run`, `summary` and
  `verify` in the foreground; never starts Telegram or order execution.
- New ETH runs default to
  `/home/tuan/project/myproject/signalcryto/data/eth-m1-pullback-recovered-01.json`.
- `--baseline` remains a strict source/config/cost check. An unreadable old
  baseline or a different source hash blocks the comparison instead of being
  silently accepted.
- Existing archive/dataset manifests must pass their original hashes before
  reuse. A valid source repair cannot repair damaged raw data.

Examples from `/home/tuan/project/myproject/signalcryto`:

```bash
/home/tuan/project/myproject/signalcryto/.venv/bin/python -B /home/tuan/project/myproject/signalcryto/tools/run_eth_m1_study.py --help
/home/tuan/project/myproject/signalcryto/.venv/bin/python -B /home/tuan/project/myproject/signalcryto/tools/run_eth_m1_study.py prepare
```

The second command may use/download public archives; it must stop on invalid
provenance or exchange restrictions. No full new ETH study is claimed by the
recovery task. See [BACKTEST_RECOVERY](BACKTEST_RECOVERY.md) for the completed
SKYAI smoke study and [M1_PULLBACK](M1_PULLBACK.md) for the unchanged model.

OHLC replay cannot verify historical spread/depth, subminute fills, current
account fees, notification latency or mark-based liquidation. Keep
`execution_eligible=false` regardless of an isolated positive paper result.