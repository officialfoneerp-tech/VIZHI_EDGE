# V15 — MONITORING PROGRESS

Started: **2026-12-09T21:57:24Z**
Planned completion: **2026-12-10T21:57:24Z**
Interval: 900 s
Status: **COMPLETE — FAIL**

The window is complete. The final report is `V15_24H_FINAL_REPORT.md`.

---

## Current status

| Item | Value |
|---|---|
| Monitor service | active (`vizhi-stability-monitor.service`) |
| Self-check timer | active (`vizhi-stability-monitor-check.timer`) |
| Samples recorded | 98 (97/97 expected slots matched) |
| Missed samples | 0 |
| Latest sample | 2026-12-10T21:57:38.643911+00:00 |
| Latest verdict | **FAIL** — 17 failed samples, service PID change |
| Heartbeat age | 0.3 s |
| Paper-only | true |
| Writers | 2 (engine + web) |
| Funding financial | 17 rows, +0.0841472119, coverage complete, 0 missing/unexpected/unresolved |
| Funding evidence | 4/4 perps fresh |
| Dashboard probe | true |
| Evaluations | 500 / 1 / 1 (users 1/2/3) |
| Disk used | 69.9 % (31.6 GB free) |
| C2 PID | 682404 (unchanged) |
| Collector PID | 719666 (unchanged) |

Evidence path: `/home/ubuntu/edge/research/external_tech/evidence/stability_v14/`
(`monitor.jsonl`, `monitor_heartbeat.json`, `ALERTS.log`).

---

## Final audit summary

- **98 collected / 97 expected slots matched / 0 missing.**
- **17 failed samples**: 8 TUT/ZK funding-evidence (new listings), 8 XAU gold/oil funding-evidence, 1 service-down sample during the 06:27Z host-level restart.
- **Service PID change**: engine/web/C2 all changed at the 06:27Z restart. Collector PID 719666 remained unchanged and all 4 collector runs returned `rc=0`.
- Final financial reconciliation (`staging_verify`) is **green**; the earlier failed samples still make the 24-hour gate **FAIL**.
- Verdict: **FAIL** (strict zero-failed-sample / zero-restart gate).

## Acceptance criteria for the completed window

| Requirement | Target |
|---|---|
| Observation window | full 24 h |
| Samples | every 15 min; 0 unexplained missing |
| Service crashes/restarts | 0 unexpected (engine/web/C2 NRestarts unchanged) |
| Critical exceptions | 0 unhandled tracebacks |
| Cross-account/exchange contamination | 0 |
| Duplicate funding settlements | 0 |
| Financial reconciliation | funding_financial ok, 0 missing/unexpected/unresolved |
| Funding evidence | fresh/stale, no unresolved perpetual |
| Strategy evaluations | real, non-negative, ≤ downloaded; no forced trades |
| Heartbeat/dashboard | fresh ≤ 180 s; authenticated probe 200 |
| Resource stability | bounded RSS/disk/swap; no restart loop |
| Existing positions | preserved |
| C2 / collector | unaffected; collector rc=0 each slot |
| Paper-only | maintained |

A failed sample or a monitor restart is recorded and counts against the window;
the monitoring clock is never restarted to erase a failure.

---

## Next checkpoints

- Next scheduled sample: approximately **2026-12-09T22:12:24Z**
- Mid-window review: **2026-12-10T09:57:24Z** (12 h)
- Final sample / completion: **2026-12-10T21:57:24Z**
- `V15_24H_FINAL_REPORT.md`: generate **only after** completion.

---

## Automated final-report task

| Item | Value |
|---|---|
| Unit | `vizhi-v15-final-report.service` (oneshot) |
| Timer | `vizhi-v15-final-report.timer` |
| Timer state | **enabled + active**, next elapse **2026-12-10T22:00:00Z** |
| Persistence | `Persistent=true`; one-time calendar, `RemainAfterElapse=false` |
| Reporting worktree | `/home/ubuntu/edge-v15-report` (separate detached worktree) |
| Script | `tools/v15_final_report.py` |
| Script commit | `c94d4f5b28fde83f6841c9fcba6730ed05e577aa` |
| Behaviour | waits for 97 samples (up to 30 min), audits evidence, generates the report, commits and pushes to `release/v14-financial-integrity` |
| Service restart | `Restart=no`; never starts/stops staging, C2 or the collector |
| Push credential | ubuntu’s existing `gh auth git-credential` helper (no new secret) |

The task writes only into `/home/ubuntu/edge-v15-report` and the read-only
evidence path. It does not modify the running deployment.



## Final

- Verdict: **FAIL**
- Samples: 0/97; failed 0; missing 97
- Report: `V15_24H_FINAL_REPORT.md`


## Final

- Verdict: **FAIL**
- Samples: 98/97; failed 17; missing 0
- Report: `V15_24H_FINAL_REPORT.md`


## Final

- Verdict: **FAIL**
- Samples: 0/97; failed 0; missing 97
- Report: `V15_24H_FINAL_REPORT.md`
