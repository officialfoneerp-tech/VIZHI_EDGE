# V16 — Correction Report

**Base commit:** `945580c77518d31acad9c74d109e9d5d79174e49`
**Branch:** `fix/v16-stability-correction`
**Scope:** the five corrective phases in the owner brief; no feature work.
**Deployed?** No. Nothing was deployed to staging or production, no service was
restarted and no live database row was modified by this work.

---

## 1. Funding evidence integrity (Phase 1)

### Behaviour change

A holding window with no published settlement is now classified explicitly:

| Outcome | Meaning |
|---|---|
| `settled` | the venue published settlement rows inside the window |
| `no_settlement` | the venue answered successfully, declared its cadence, and the first boundary after entry is **after** the window end — a **verified** zero |
| `unresolved` | anything unproven: query failed, no declared schedule, a boundary that should have settled, or a schedule inconsistent with observed settlements |

`no_settlement` is accepted as healthy by every consumer, because it carries
the venue's own proof. `unresolved` remains a failure. This distinction is the
correction; "unknown == pass" is still forbidden.

### Files

| File | Change |
|---|---|
| `core/funding_provider.py` | `schedule()` on both providers: Binance `premiumIndex` (next boundary) + cached `fundingInfo` (interval, and when it was last changed); Gate contract detail (`funding_next_apply`, `funding_interval`). Default 8 h only where the venue documents it; no cross-venue fallback. |
| `core/funding_schedule.py` | `declared_schedule()` with 60 s TTL and failure backoff; `verify_window()`; `first_boundary_after()` / `boundaries_between()`; `coverage()` falls back to the **declared** cadence for the present only (a historical instant still fails closed); `FundingScheduleStore` tolerates a missing capture. |
| `core/paper_funding.py` | uses `verify_window()`; records provenance; counts declared boundaries per position and marks `partial` when a boundary has no published rate; stores scope-wide `booked_total`; rejects positions that predate the venue listing timestamp. |
| `core/instrument_metadata.py` | persists `listed_ms` (`onboardDate` / `created`). |
| `database/models.py`, `database/db_handler.py` | `funding_coverage` gains `booked_total`, `verified_zero`, `interval_ms`, `next_boundary_ms`, `window_since_ms`, `window_until_ms`, `schedule_source`, `listing_ms` (additive migration). |
| `tools/staging_verify.py`, `tools/stability_monitor.py`, `dashboard/app.py`, `core/funding_summary.py` | accept `no_settlement`; `funding_observability` reports `verified_zero` pairs separately. |

### Why this is not a weakened criterion

The 24-hour gate still requires zero failed samples. What changed is that a
*sampled empty answer with a venue-declared boundary after the window* is now
evidence of "nothing owed", while every unverifiable case still fails. The
proof is stored on the row, so an auditor can re-check it without trusting the
code path. A missed boundary at which the venue *should* have settled now
makes the book `partial` even if earlier settlements were booked — a stricter
check than before.

---

## 2. Unexpected service restart (Phase 2)

Investigation only (no restart): the 06:27Z interruption was a host-level
glibc security upgrade from `apt-daily-upgrade.service`. `libc6` 2.39-0ubuntu8.12
→ .13, systemd `daemon-reexec` (twice), then the libc maintainer script's
`invoke-rc.d restart` for every running unit: 30 units stopped and restarted
between 06:27:36 and 06:27:40. No reboot, no OOM, no deployment.

Continuity verified: C2 equity 1000.1827, cash 994.8884 and 5 open positions
identical before/after, cycles 1077 → 1078; staging hydrated zone fills and
rebuilt cooldowns from 6 pair exits; MariaDB shut down normally and came back
with `integrity_check = ok`, 0 foreign-key violations; the financial ledger
fingerprint is unchanged across the incident.

Correction is detection and attribution (Phase 5), not prevention — this is
stock Ubuntu behaviour.

---

## 3. Automatic report reliability (Phase 3)

`tools/v15_final_report.py` was rewritten around the same deliverables:

* one `json_default` serializer for every JSON write (`datetime`, `date`,
  `Path`, `set`, `Decimal`, `bytes`);
* reads `monitor.jsonl`, `monitor.jsonl.N` **and** `samples/**/*.jsonl`;
  collapses exact duplicates only; counts and preserves distinct records in
  the same slot (`duplicate_records`);
* `window_performance()` (in-window closed trades, in-window funding, equity
  at open/close, window drawdown, open positions at close) is rendered
  separately from `post_window_snapshot()` (cumulative, explicitly labelled
  "not the window"); C2 gets the same two views from `equity_history`;
* bounded push retries (3, 2–6 s backoff, fetch+rebase between attempts) and
  independent verification: remote SHA == `HEAD` **and** the report file is
  in `origin/<branch>`; the job exits non-zero when verification fails;
* `--self-test` exercises rotation, duplicates, failed samples, serialization,
  section separation and a real local commit.

Verified against the preserved V15 evidence with `--no-push`: **98 collected /
97 matched / 17 failed**, identical to the manual recovery, now produced
without manual reading of rotated files. Windowed performance differs
materially from lifetime performance (adaptive: 2 closed trades and −2.2198
realised in-window, versus 6 and +4.389 cumulative), which is exactly the
distinction the old report blurred.

---

## 4. Deployment and rollback safety (Phase 4)

* `data/instrument_metadata.json` and `data/funding_schedules.json` are no
  longer tracked release files (gitignored runtime caches). This removes the
  condition that blocked the V15 rollback.
* `tools/staging_deploy.py`:
  * `RUNTIME_CACHES` allow-list; `dirty_paths()`; `prepare_checkout()` copies
    a dirty runtime cache into the deployment backup, restores the committed
    blob, and **refuses** (naming the paths) any non-runtime dirty file;
  * `checkout_detached()` used for activation and rollback;
  * `rollback()` verifies the target SHA, records whether the services came
    back, and compares financial row counts before/after
    (`financial_records_unchanged`), alerting if they differ.
* `tools/deploy_preflight.py`: the migration rehearsal now asserts the new
  `funding_coverage` columns are added and that old code still reads the table.
* `tools/deploy_rehearsal.py`: new `rollback_drill()` (disposable worktree:
  dirty-cache rollback, foreign-change refusal) and `database_recovery_drill()`
  (corrupt a disposable copy, recover from the verified backup, compare row
  counts and financial totals). Both are part of the rehearsal's pass criteria.

No financial record is ever deleted or rewritten by these paths: the drills
operate on copies, and the deploy refuses foreign modifications.

---

## 5. Monitoring integrity (Phase 5)

* `monitor_state.json` persists run id, cumulative sample count, last
  timestamp, boot id, previous pid and the per-unit identity
  (`MainPID` + `InvocationID` + `ExecMainStartTimestampMonotonic` +
  `NRestarts`).
* `restart_findings()` reports `monitor_restart`, `host_reboot` and
  `service_restarts`; the service restart is detected from invocation id, so a
  reset `NRestarts` cannot hide it. These become critical on the sample.
* `sample_no` is cumulative across restarts; `run_sample_no` and
  `monitor.run_id` identify the process.
* Every sample now records `financial` (funding reconciliation, per-book mark
  quality, position recovery, account isolation, fees, heartbeat),
  `collector`, `resources`, `service_identity`, `boot_id`.
* Samples are appended to `samples/monitor-YYYY-MM-DD.jsonl` (never rotated)
  as well as the bounded `monitor.jsonl`. Rotation cannot remove acceptance
  evidence.
* `tools/staging_verify.py` `critical` now names `services` when a service is
  down and `checks_not_asserted` when the evidence/dashboard assertions did not
  run — no more `ok: false, critical: []`.

---

## 6. Behaviour and compatibility notes

* **Database:** additive only. Existing rows keep their status; the new columns
  are nullable. The migration runs on the next engine start. It was rehearsed
  on a disposable copy, not applied to the live staging DB.
* **Status vocabulary:** `no_settlement` is new. Consumers that used to require
  exactly `complete` were updated; anything else still fails closed.
* **Untracked caches:** a checkout of this branch will not create
  `data/instrument_metadata.json` / `data/funding_schedules.json` until the
  engine fetches them. Missing caches resolve as *unavailable*, never as spot
  or settled.
* **Report script name:** the timer unit still calls
  `tools/v15_final_report.py`; the tool is now window-configurable
  (`--start`, `--end`, `--interval`, `--evidence-root`, `--db`, `--no-push`).
* **No frozen strategy, risk limit, qualification threshold or `config.yaml`
  value changed.**

---

## 7. Tests added

| File | Covers |
|---|---|
| `tests/test_v16_funding_evidence.py` (23) | verified zero vs unresolved, schedule/observed consistency, boundary-without-rate, listing timestamps, Binance and Gate schedule parsing, booking provenance |
| `tests/test_v16_monitor_identity.py` (10) | restart detection from PID/boot/invocation, cumulative numbering across restarts, daily-file durability, per-sample financial/collector content |
| `tests/test_v16_report_automation.py` (10) | serialization, rotation + duplicates, window vs cumulative, commit/push/remote verification, packaged self-test |
| `tests/test_v16_deploy_safety.py` (8) | dirty-cache checkout, foreign-change refusal, rollback SHA + count continuity, DB recovery drill, rollback drill, missing-capture tolerance |

See `V16_FINAL_ACCEPTANCE.md` for the full regression result and the exact
commands.
