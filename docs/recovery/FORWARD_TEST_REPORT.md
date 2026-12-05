# PERSISTENT PAPER FORWARD TEST

Date: 2026-12-04 · `tools/paper_forward.py` · no private client, no orders

## 1. Setup
- Book: throwaway SQLite `/tmp/ve-forward/forward.db`, separate strategy scope.
- Feeds: real public Binance USDT-M / Gate.io candles, 8 pairs, 1h cycle.
- Strategies: **S&D V1** and **Adaptive** (added 2026-12-04).
- Engine functions: real `manage_paper` + `run_paper`; `is_paper=True`.
- Persists across restarts; duplicate/stale signals skipped by the strategy's
  `_last_bar` and cooldowns.

## 2. Actual elapsed
- Longest check-point before the heartbeat-field restart: **463 cycles**,
  elapsed **28,424.6 s (~7 h 54 m)**, scan ~1.98 s
  (2026-12-04T13:58:13Z).
- Open positions: **0**. Equity: **100.0** (S&D) and **100.0** (Adaptive).
- Opened: **0**. Closed: **0** across the whole run.
- Adaptive was filtered by BTC 4h ADX **32.9 < 35** for the observed window.
- Restarted at 2026-12-04T13:59:19Z to load the explicit `heartbeat_at`
  field; the SQLite book persisted. Latest status: **heartbeat_at == updated**
  and cycle timestamps advance every ~60 s.
- No signal had reached the execution gates, so there is no rejected-signal
  record to report yet; the gate telemetry is already written by
  `run_paper` when a signal exists.

## 3. What this does not prove
- Four hours and zero trades is **not** a forward record. It cannot validate
  expectancy, drawdown or PF.
- No funding was charged because no position was held.
- No real fills, partial fills, outages or latency were exercised.
- The replay figures in `STRATEGY_MATRIX.md` are historical simulation, **not**
  forward returns.

## 4. Verdict
**Forward infrastructure: PASS** (starts, persists, cycles, records state).
**Forward performance evidence: NONE YET.** Keep Adaptive paper-only. Do not
promote from this run.

## V3.1 parity verification (2026-12-04)

The long-running paper book was started before the parity fixes, so its history
is **pre-fix evidence**. The post-fix behaviour was verified two ways:

1. **Real isolated cycle** (`--pairs 3 --max-cycles 1 --state /tmp/ve-forward-parity`):

   | Book | Risk | Equity | Pending | Leverage | Venue rules | Brakes |
   |---|---:|---:|---:|---:|---:|---|
   | supply_demand (production) | 3.0 % | 100.00 | 0 | 10x | 3/3 pairs | none fired |
   | adaptive_baseline_v1 | 2.0 % | 100.00 | 0 | 10x | 3/3 pairs | none fired |
   | adaptive_conservative_v1 | 0.5 % | 100.00 | 0 | 10x | 3/3 pairs | none fired |

   Zero entries in one cycle is an honest result (no setup), not evidence for
   or against the strategies.

2. **Tests**: `test_paper_risk.py`, `test_paper_book_isolation.py`,
   `test_paper_parity.py`, `test_paper_execution_rules.py` cover independent
   daily-loss/drawdown limits, per-book equity/pending/position isolation,
   leverage and venue step/minimum enforcement, and fail-closed behaviour.

Not claimed: a long post-fix forward run. The existing Telegram/report series
still refers to the pre-fix process; a new multi-day run is the next step once
the owner restarts the paper forward.

## Post-parity run (2026-12-05)
The currently running process was restarted after the parity fixes and has been
observed continuously since:

| Measure | Value |
|---|---|
| Cycles | **1,145** |
| Elapsed | **70,324 s ≈ 19 h 31 m** |
| Books | supply_demand (3 %/5), adaptive_baseline_v1 (2 %/5), adaptive_conservative_v1 (0.5 %/3) |
| Open positions | 0 in every book |
| Opened / closed | 0 / 0 |
| Equity | 100.00 in every book |
| Funding | valid, no settlement charged because no position was held |
| Brakes | none fired |

Attribution is per book: each has its own `strategy` scope, equity, pending and
open count. No result from one profile is summed into another. `status.json`
carries `heartbeat_at`, profile risk, max slots, total-stop-risk cap, equity,
open/pending counts, risk-state flags and funding status.

**Verdict unchanged:** the forward infrastructure is working, but 19.5 hours
with zero entries is **not** a forward performance record. No trade was
manufactured and no strategy is promoted.
