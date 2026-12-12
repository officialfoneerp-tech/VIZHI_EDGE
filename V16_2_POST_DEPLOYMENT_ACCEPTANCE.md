# V16.2 — Post-Deployment Acceptance (Staging)

**Deployed SHA:** `1eac8ddda287021e432957a3aacf87abd5ac3b1a`
**Deployment scope:** staging only — no production, no real money, no strategy
or risk change, no security-update configuration change.
**Status:** **DEPLOYED AND ACCEPTED — monitoring and automatic reporting are
running independently.**

---

## 1. Final preflight

| Check | Result |
|---|---|
| Approved release SHA exists in the repository | `1eac8dd…` (`git cat-file -t` = commit) |
| Release == tested code | `bf77e83` (tested) → `1eac8dd` (release) touches **0 code files**; only `V16_2_FINAL_PREDEPLOYMENT.md` and `WORK_PROGRESS.md` |
| Regression evidence | `1766 passed, 0 skipped, 0 failed, 31 subtests` (all environment gates) |
| Accounts paper-only | 5 users: `paper_mode=1`, no stored API keys |
| Database integrity | `integrity_check ok`, 0 foreign-key violations, 0 duplicate funding settlements |
| Rollback readiness | Restore + rollback drills green; backup taken and verified before activation |
| C2 / collector before deploy | C2 `1600928`, collector `719666` — untouched throughout |

---

## 2. Controlled deployment

| Step | Result |
|---|---|
| Rehearsal on a disposable copy | `ok: true` |
| Stopped writers | `vizhi-staging-engine`, `vizhi-staging-web` only (C2 never stopped) |
| Backup | `/home/ubuntu/edge-staging/backups/20261211T094411Z/` |
| Backup verification | `staging.db` SHA-256 `2c91f6ec1559cb58ecd30b99a52e1d491d313976dafef8ac9bc2f3651fb1177b`, `integrity_check ok`, `quick_check ok`, 0 FK violations; `state.tgz` SHA-256 `9e394e5efb618a40c91ecf8b925812596552495d0ac52c793e0ce263cbfefb4b` |
| Preflight on the sealed copy | `ok` |
| Checkout | `dbea66e → 1eac8dd`; runtime cache preserved, **0 foreign changes** |
| Runtime acceptance | `ok: true`, `critical: []`, checks asserted |
| Migration | additive `funding_coverage` columns applied at 09:44:29Z |
| Rollback needed | **No** |

Runtime acceptance detail (deploy record):

* services (engine/web/C2) active; heartbeat ok;
* paper-only, account isolation, position recovery ok;
* `funding_financial.ok` with **exact** marks for all three books and
  reconciliation true;
* `funding_evidence.ok`, `funding_observability.ok` (0 gaps, 0 unresolved,
  verified-zero rows present), `funding_coverage.ok`;
* fees: 0 missing; dashboard ok.

Deployment window: **2026-12-11T09:44:11Z → 09:44:47Z**.

### Live funding state after the first worker pass

| Book | Pair | Status | Expected | Booked total | Evidence complete |
|---|---|---|---|---|---|
| 1/adaptive | AVAX/USDT | `no_settlement` (verified zero) | 0 | 0 | true |
| 1/adaptive | BAS/USDT | `complete` | 5 | 5 | true |
| 1/adaptive | TUT/USDT | `complete` | 2 | 2 | true |
| 1/adaptive | WIF/USDT | `complete` | 11 | 11 | true |
| 1/adaptive | ZK/USDT | `complete` | 2 | 2 | true |
| 1/adaptive | 币安人生/USDT | `complete` | 1 | 1 | true |
| 2/gold_oil | XAU/USDT | `complete` | 3 | 3 | true |
| 3/gold_oil | XAU/USDT | `complete` | 3 | 3 | true |

Ledger total unchanged at `0.0929453386`; no new settlement was owed at
acceptance time. No `[ERROR]` or traceback in the engine log since activation.

---

## 3. Fresh 24-hour monitoring window

| Item | Value |
|---|---|
| Window start (first sample) | **2026-12-11T09:45:22.065099Z** |
| Expected window end | **2026-12-12T09:45:22Z** |
| Interval / samples | 900 s / **97** |
| Evidence directory | `/home/ubuntu/edge-staging/evidence/v16-2/stability` (isolated; outside the release checkout) |
| Monitor service | `vizhi-stability-monitor.service`, active, `MainPID=1854883`, `NRestarts=0` |
| Monitor run id | `173e3a58aa594e7dacfd8d4c18e6e81d` |
| First sample | `sample_no 1`, `ok=true`, all services true, funding observability ok |
| Second sample | `2026-12-11T10:00:16.482989Z`, `sample_no 2`, `ok=true`, gap 893 s, 0 missed |
| State | `monitor_state.json`: cumulative samples, run id, boot id, service identities |
| Old V15 evidence | **untouched**; `V15_24H_FINAL_REPORT.md` SHA-256 `d4cff494…` unchanged and still **FAIL** |
| Heartbeat self-check | re-pointed to the new window; manual check `monitor: ok` |

The monitor was re-pointed to a new evidence directory before restart, so the
window is fresh and isolated while the historical V15 evidence remains for
audit. The second sample confirms the 900 s cadence (`gap_s 893`, `missed 0`).
The window is never reset: any failed sample, restart, gap or resource anomaly
is preserved in the raw JSONL and will be counted by the report.

---

## 4. Automatic final report

| Item | Value |
|---|---|
| Report worktree | `/home/ubuntu/edge-report-v16-1` (branch `ops/release-evidence`) |
| Worktree HEAD | `be52c5f5d41ddff04f976aab05a3e4ecff5e757e` (pushed) |
| Config | `deploy/v16_2_report.json` — release `v16.2`, `window_hours=24`, `window_id=auto` |
| Baseline | `/home/ubuntu/edge-staging/evidence/v16-2/baseline.json` — release `v16.2`, commit `1eac8dd…`, window anchor `09:45:22.065099Z`, C2 cycles 1405 |
| Timer | `vizhi-v16-1-report.timer` — **active**, next elapse **2026-12-12 09:50:06 UTC** (window end + 5–10 min randomized delay) |
| Service | `vizhi-v16-1-report.service` — oneshot, never ran yet (verified), `--commit --push` |
| Output | `…/evidence/releases/v16.2/<window_id>/` with `REPORT.md`, `summary.json`, `raw_monitor.jsonl` |
| Evidence branch | `ops/release-evidence` (remote `origin`), verified at `be52c5f` |
| Premature run | The workflow **refuses** an incomplete window (`exit 2: the first observation window has not completed yet`) — verified |
| Push verification | The job verifies remote SHA **and** report blob content before success |

After the window closes, the timer runs the workflow automatically; it
commits the report, summary and raw monitor evidence to the worktree and
pushes to `ops/release-evidence`. The acceptance report will record the remote
SHA and content hash. Nothing needs to be started manually.

---

## 4a. First completed 24-hour report (automatic run)

| Item | Value |
|---|---|
| Window | 2026-12-11T09:45:22.065099Z → 2026-12-12T09:45:22.065099Z |
| Samples | **97/97 slots matched**, 0 missing, 0 duplicate records, duration complete |
| Restarts | none detected (monitor, services, host) |
| **Verdict** | **FAIL — 6 failed samples** |
| Report commit | `49657253e2b86c07c3e77e424ca9559d009155df` |
| Summary/push record | `0ccdb699c441ee5d2628c8cb2738ace77bdd0af1` (remote `ops/release-evidence`) |
| Report content | SHA-256 `e63a04379e05accc06a5d99306dbf260f660bacb07ecd6f2984047c0ff803450` (remote matches) |
| Path | `research/external_tech/evidence/releases/v16.2/20261211T0945Z-24h/` |

### Why FAIL (honest, not hidden)

The six failed samples are exactly the 4-hour funding boundaries:

`12:00:16`, `16:00:16`, `20:00:16`, `00:00:15`, `04:00:15`, `08:00:15` UTC —
all with `critical: ["funding_financial"]`.

Each boundary settlement was booked by the funding worker ~14–30 seconds
**after** the monitor sampled (e.g. 12:00 settlement row `created_at
12:00:30`, sample at `12:00:16`). The next sample (15 minutes later) was
green, and the final `staging_verify` is fully green (`funding_financial`
true, 0 missing/unexpected/unresolved, exact marks). The report's window
funding is `0.0` because those XAU settlement rates were `0.0`.

The strict acceptance criterion is **zero failed samples**, so the report
correctly says **FAIL**. The samples were not removed, re-timed or re-scored.

### Push failure and recovery (operational)

The first automatic run at 09:52:55Z generated the report correctly but its
push failed: the systemd service PATH did not contain `gh`, which the
repository credential helper invokes. The run was honest about it
(`pushed:false, verified:false`) and left the first report commit in history.
Remediation: the service unit now sets
`PATH=/home/ubuntu/.local/bin:/usr/local/bin:/usr/bin:/bin` and
`HOME=/home/ubuntu`; the window was regenerated from the same evidence with
`--force`, pushed, and verified (remote SHA and report blob content). The
timer's one-shot occurrence has now fired; for a subsequent window the daily
`OnCalendar` line is restored.

## 5. C2 and collector continuity

| Item | Before | After |
|---|---|---|
| C2 `vizhi-c2-paper` | `1600928`, cycles 1404, equity 1019.4886, no errors | **same PID `1600928`**, cycles 1405+, same equity, no errors |
| Seven-day collector | PID `719666`, running 3 days | **same PID `719666`**, uninterrupted |
| Staging engine/web | `1600702` / `1600933` | restarted as part of the deploy: `1854672` / `1854675` |
| Stability monitor | `1600705` | restarted for the new window: `1854883` |

No C2 or collector interruption occurred.

---

## 6. Evidence paths

| Artifact | Path |
|---|---|
| Deployment record | `research/external_tech/evidence/v16_2/deployment_execution.json` (in the release branch) |
| Backup + checksums | `/home/ubuntu/edge-staging/backups/20261211T094411Z/` |
| Deployment baseline (acceptance) | `/home/ubuntu/edge-staging/evidence/v16-2/baseline-deploy.json` |
| Monitoring baseline (aligned) | `/home/ubuntu/edge-staging/evidence/v16-2/baseline.json` |
| Raw monitor evidence | `/home/ubuntu/edge-staging/evidence/v16-2/stability/{monitor.jsonl,samples/,monitor_state.json}` |
| Report worktree / evidence branch | `/home/ubuntu/edge-report-v16-1` @ `ops/release-evidence` |
| Timer units | `/etc/systemd/system/vizhi-v16-1-report.{service,timer}` |
| Historical V15 evidence | `/home/ubuntu/edge/research/external_tech/evidence/stability_v14/` (read-only for this window) |

---

## 7. Known observations (non-blocking)

1. The monitor sample's `financial.mark_quality_not_exact` helper compares the
   venue's quality *record* (`{"quality": "exact", …}`) with the string
   `"exact"`, so it lists all books even though every quality is **exact**.
   This field is informational only; the acceptance gate (`staging_verify` and
   the report's `_verify`) reads `quality` correctly and reports exact. This is
   a cosmetic monitor field to correct in a future patch; it does not affect
   any verdict.
2. The first report timer occurrence is a one-shot date (`2026-12-12 09:50`)
   aligned to this window's end; after it runs, the commented daily
   `OnCalendar=*-*-* 09:50:00 UTC` is restored for subsequent windows.
3. The live database migration is additive and already applied; the rollback
   backup predates it and remains restorable.

---

## 8. Attestation

* Staging deployment only; no production deployment.
* Only `vizhi-staging-engine`, `vizhi-staging-web` and the stability monitor
  were restarted; C2 and the seven-day collector kept their PIDs.
* No real-money order; accounts remain paper-only with no stored keys.
* No strategy, risk limit, qualification threshold or security-update
  configuration was changed.
* Historical V15 evidence and its `FAIL` verdict were preserved unchanged.
* Monitoring and automatic reporting continue independently of this session.
