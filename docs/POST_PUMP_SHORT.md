# Post-pump structure Short v1 — exploratory, not live

New module `signaltrading.post_pump_short`, separate from the watcher and prior
Lifecycle baseline. No orders, Telegram or network permitted in the runner;
only exact HTTP cache entries from previous weekly reports are replayed.

Frozen experiment: current close / open 60 prior minutes >=1.08 arms tracking.
Track event high for at most 180 minutes. A new high clears old support. A strict
2-left/2-right swing low AFTER the peak becomes support only at the second right
bar close. A LATER close below support minus 0.1% confirms breakdown. Freeze that
support. A LATER bar within ten minutes must touch [support-b,support+b], close
below support-b, be red and close in bottom 35% of its nonzero range. Closing above
support+b or exceeding peak invalidates first. Candidate stop=retest high+b;
this is local structural invalidation, not a guarantee against another pump.
One candidate per event, 30m cooldown after candidate. Data errors reset warmup.
Thresholds are hypotheses, not optimized or certified profitable.

Account execution is unchanged: 10m VND, 25% equity margin, 20x isolated proxy,
1 extra minute delay, 0.3% chase cap, 2R, 30m holding horizon, adverse costs and
funding. All limitations in WEEKLY_BACKTEST.md still apply. Each symbol/scenario
starts independently; balances across scenarios must not be summed.

Run from `/home/tuan/project/myproject/signalcryto`:

```bash
.venv/bin/python -B -m signaltrading.post_pump_short \
 --source data/river-weekly-backtest.json data/agt-weekly-backtest.json \
 data/fight-weekly-backtest.json --output data/post-pump-short-experiment.json
```

## Observations, not validation

Rules were designed after inspecting RIVER. FIGHT/AGT were already inspected too.
Neither development nor the last-two-days slice is genuinely untouched evidence.

| Symbol | Candidates | Filled base | Wins | Base net VND | Double-cost net VND |
|---|---:|---:|---:|---:|---:|
| RIVER | 4 | 4 | 0 | -1,865,184 | -2,371,527 |
| AGT | 1 | 0 | — | 0 | 0 |
| FIGHT | 6 | 3 | 1 | +1,205,603 | +1,831,630 |

Stress changes accepted entries, so higher stress PnL is selection, not better
execution. FIGHT stress has only two fills. RIVER 03 Dec local UTC+7 breakdowns
09:34/10:37 expired at 09:45/10:48 without qualifying retest. No-retst means skip,
not an assumption of a profitable peak entry. Overall evidence does not support
promotion. Do not loosen retest retrospectively to fit the drawn rectangle.