# V16.3 — Post-Deployment Acceptance (Staging)

**Deployed SHA:** `937f4b971440927fa1868052bd280884e4b3da7a`
**Previous:** `1eac8ddda287021e432957a3aacf87abd5ac3b1a` (V16.2)
**Deployment:** 2026-12-12T13:54:10Z → 13:54:27Z, staging only.
**Status:** **DEPLOYED; monitoring and automatic reporting active.**

No production deployment, no real-money trading, no strategy/risk change,
no C2 or seven-day-collector interruption.

---

## 1. Preflight

| Check | Result |
|---|---|
| Approved SHA exists; worktree == tested code | `937f4b9`, 0 code changes since the tested commit |
| Regression evidence | 1785 passed / 0 skipped / 0 failed / 31 subtests (all gates) |
| Settlement deadline + retry evidence on the real window | six boundaries pending at +16 s; retry resolves at 0.65 s; overdue fails (`settlement_deadline_verification.json`) |
| Accounts paper-only | 5 users, `paper_mode=1`, no stored API keys |
| Database | `integrity_check ok`, 0 FK violations |
| Backup + rollback | taken and verified before activation; rehearsal green |

---

## 2. Deployment

| Item | Value |
|---|---|
| Backup | `/home/ubuntu/edge-staging/backups/20261212T135410Z/` |
| `staging.db` SHA-256 | `5a5196dba77c6f3c2168973b9cbe8d3ec57c605ab9088992e57a02f33dd8ac89` |
| Backup verification | `integrity_check ok`, `quick_check ok`, 0 FK violations |
| Checkout | `1eac8dd → 937f4b9`; no foreign changes; runtime caches preserved |
| Migration | no new schema in V16.3; V16.2 provenance columns already present |
| Runtime acceptance | `ok:true`, `critical:[]`, checks asserted; funding financial/observability and dashboard green |
| Rollback needed | **No** |

New staging PIDs: engine `2266394`, web `2266397`. C2 and the collector were
not touched (see §5).

---

## 3. Monitoring window

| Item | Value |
|---|---|
| Window start (first sample) | **2026-12-12T13:54:53.399947Z** |
| Expected end | **2026-12-13T13:54:53Z** (97 samples, 900 s) |
| Evidence | `/home/ubuntu/edge-staging/evidence/v16-3/stability` |
| Monitor | PID `2267218`, active, NRestarts 0, persistent state |
| Sample 1 | **FAIL** — `funding_observability`: one `币安人生/USDT` coverage row was `deferred` (“settlement time budget exhausted”) by the first worker pass after restart |
| Recovery | the row became `complete` at 13:56:46Z; the next worker pass booked it |
| Sample 2 | `2026-12-12T14:09:49Z`, **ok**, gap 894.7 s, 0 missed |
| V16.2 window | untouched at `evidence/v16-2/`; its FAIL report remains |

The first-sample failure is preserved, not deleted or re-timed. Under the
strict zero-failed-sample criterion the 24-hour report for this window will
be **FAIL** unless no further failures occur and the operator accepts the
startup sample as a known limitation. The window is not reset.

---

## 4. Automatic report

| Item | Value |
|---|---|
| Baseline | `/home/ubuntu/edge-staging/evidence/v16-3/baseline.json` — release `v16.3`, commit `937f4b9`, window anchor `13:54:53Z`, C2 cycles 1742 |
| Config | `/home/ubuntu/edge-report-v16-1/deploy/v16_3_report.json` |
| Evidence branch | `ops/release-evidence` @ `43c2e01f121a6ed7784c7cb71344a930a628f63a` |
| Timer | `vizhi-v16-1-report.timer` active, next **2026-12-13 14:06:32 UTC** (window end + ~11 min) |
| Service | oneshot, `--commit --push`, verified service environment |
| Output | `…/evidence/releases/v16.3/<window_id>/` (REPORT.md, summary.json, raw_monitor.jsonl) |

The timer is a one-shot date for the first V16.3 window; after it runs, the
daily `OnCalendar` line is restored for subsequent windows.

---

## 5. Continuity

| Item | Before | After |
|---|---|---|
| C2 `vizhi-c2-paper` | `1600928`, cycles 1742, equity 1013.6787, 4 positions | **same PID**, cycles 1743+, equity 1013.6787, 4 positions, no errors |
| Collector | `719666`, 4+ days | **same PID**, uninterrupted |
| Staging engine/web | `1854672` / `1854675` | `2266394` / `2266397` (deployment restart) |
| Stability monitor | `1854883` | `2267218` (new V16.3 window) |

---

## 6. Strategy evidence (paper trading continues)

Snapshot at `2026-12-12T13:58:50Z`; full detail in
`STRATEGY_EVIDENCE_V16_3.md` / `strategy_evidence.json`.

* adaptive: 6 closed, 3W/3L (50 %), realised **+4.389099153**, fees
  0.2621887822, funding +0.0909309718, equity 104.4800301248, max DD 2.082 %;
* gold/oil books 2 and 3: XAU open, unrealised −0.2529 each, funding
  +0.0010071834, mark-to-market equity 99.7481, max DD 0;
* C2 trend_pullback: 5 closed, 4W/1L (80 %), realised **+9.9911**, fees
  0.4123, funding −0.0348, unrealised +2.1676, equity 1013.6787, max DD
  2.2397 %, 4 open (BTC, BNB, DOGE, XRP);
* signals all-time 14: adaptive 12 (6 accepted, 6 rejected `SAME_SIDE_CAP
  (2)`), gold 2 accepted; last 24 h and the V16.3 window: 0 signals;
* missed-entry diagnostics: 6 rejected signals plus pre-signal refusals
  (`account_cannot_enter` 12/2/1, `pro_required` 1) and adaptive `no_setup`
  500 (8 per variant);
* market data: heartbeat/market update 13:58:50Z, age 26.4 s, 500 eligible
  of 547 scanned pairs.

No trade was forced and no strategy parameter changed. C2 opened DOGE and XRP
during the deployment because its own frozen rule fired on live data.

---

## 7. Evidence

| File | SHA-256 |
|---|---|
| `deployment_execution.json` | `ddf23e2f8cb1ffa5c3bfdc4d5594640c33ed17a876893a1b5afd23e5347bf8dc` |
| `settlement_deadline_verification.json` | `cb111a9c3a12d4623b0f5aca3fecf4f59256250301f94a370d8d566b3c33d808` |
| `strategy_evidence.json` | `5823301dadd4497da99466f157d78ce0c605b1146582356913dabe0a3976e309` |

---

## 8. Remaining limitations

1. The first V16.3 sample failed on a deferred coverage row created by the
   worker's first pass after restart; it recovered within ~2 minutes. The
   window is not reset, so the 24-hour verdict will reflect it.
2. The V16.3 window is new; strategy evidence is a point-in-time snapshot,
   with unrealised P&L marked from public tickers at the stated timestamps.
3. The report timer's first occurrence is a one-shot date aligned to this
   window; the recurring line is restored after it runs.
4. Production is not deployed; live trading remains off.
