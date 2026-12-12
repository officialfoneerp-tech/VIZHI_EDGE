# V16.3 — Final Acceptance (Targeted Stability Closure)

**Branch:** `fix/v16.3-stability-closure` (isolated worktree `/home/ubuntu/edge-v16-3`)
**Base:** V16.2 release `1eac8ddda287021e432957a3aacf87abd5ac3b1a` (docs head `3e09cbc`)
**Scope:** the four correction areas in the V16.3 brief.
**Deployed to staging on 2026-12-12T13:54:27Z** — see
`V16_3_POST_DEPLOYMENT_ACCEPTANCE.md`. No production deployment, no live
database writes during the correction work, no monitoring reset, no C2 or
seven-day-collector interruption.

---

## 1. The six boundary failures — root cause

Live evidence (`boundary_evidence.json`, read-only from the deployed window):

| Boundary (UTC) | Sample after boundary | Settlement booked after boundary | Sample |
|---|---|---|---|
| 2026-12-11 12:00 | 16.77 s | 30.37 s / 30.40 s (2 books) | fail |
| 2026-12-11 16:00 | 17.73 s | 31.14 s / 30.73 s | fail |
| 2026-12-11 20:00 | 16.34 s | 30.82 s / 31.37 s | fail |
| 2026-12-12 00:00 | 15.69 s | 30.86 s / 31.06 s | fail |
| 2026-12-12 04:00 | 15.92 s | 30.34 s / 30.84 s | fail |
| 2026-12-12 08:00 | 15.86 s | 31.25 s / 31.07 s | fail |

Every failed sample was green at the next 15-minute sample. All six failures
are the same condition:

1. `paper_funding_reconciliation` generated the expected grid up to `now` and
   treated **any** unbooked boundary as `missing`, with no settlement deadline;
2. the venue publishes and the booking worker commits the settlement
   **30.3–31.4 s** after the nominal boundary;
3. the monitor sampled at **+15.7–17.7 s**, inside that publication/booking
   gap, so it failed a settlement that was not overdue;
4. each query in the audit could see a different committed state (no single
   snapshot), so a booking landing mid-audit could be half-visible;
5. `mark_quality_not_exact` compared the venue's quality **record**
   (`{"quality": "exact", …}`) with the string `"exact"` and mislabelled every
   exact book.

No money was missing: the six settlements were booked with the expected rates
(zero-rate XAU at that time) and the final reconciliation is green.

---

## 2. Corrections

### 2.1 Settlement synchronization (`database/db_handler.py`)

* `paper_funding_reconciliation(..., settlement_deadline_s=120, now_ms=None)`.
* A boundary younger than the **explicit deadline** is reported as
  `pending` with `age_s` and `remaining_s`; it is **not** missing and does not
  fail the financial check.
* After the deadline the same boundary becomes `missing` and fails. A pending
  obligation is never silently healthy.
* `pending_settlements`, `pending_count`, `oldest_pending_age_s`, `last_settlement_ms`
  and per-pair `next_boundary_ms` are returned for evidence.
* One `BEGIN` read transaction gives the whole audit a single SQLite/WAL
  snapshot: ledger, trades and equity describe the same instant.
* Rows recorded against another venue are reported as `venue_mismatches` and
  **no longer satisfy** this venue's settlement obligation.

### 2.2 Bounded verification retries (`tools/staging_verify.py`)

* `verify(..., settlement_deadline_s=120, settlement_retry_s=5,
  settlement_wait_s=150)`.
* When only pending settlements remain, the verifier waits in bounded retries
  (shared 150 s budget), then re-reads a **fresh** snapshot.
* The first observation and every retry are preserved in
  `settle_attempts`, `initial_pending`, `settled_after_s`.
* If the wait budget is exhausted with obligations still pending, the result
  fails closed (`pending_unresolved`); it is never a pass.

### 2.3 Monitoring accuracy (`tools/stability_monitor.py`)

* `mark_quality_not_exact` now reads `record["quality"]`; exact books are no
  longer mislabelled.
* Each sample carries per-book `mark_quality`, `coverage`, `reconciled`,
  `pending`, `pending_count`, `pending_initial`, `settled_after_s`,
  `settle_attempts`, `last_settlement_ms` and `next_boundary_ms`.

### 2.4 Report reliability — verified, not changed

The V16.2 PATH/HOME fix was verified under the actual service environment:
`git ls-remote` rc 0, authenticated no-op push rc 0, packaged self-test rc 0.
The historical V16.2 FAIL report is unchanged:
blob `73219cef54a350ce881105acfff7d453ed83a648`,
SHA-256 `e63a04379e05accc06a5d99306dbf260f660bacb07ecd6f2984047c0ff803450`,
verdict **FAIL** (`report_env_verification.json`).

### 2.5 Storage investigation — no deletion performed

Measured in the deployed window: **76.1 → 85.2 GB (+9.1 GB, 72.5% → 81.2%)**.
Identified in-window writes: `/home/ubuntu` 5.18 GiB, `/tmp` 1.66 GiB,
`/var` 0.29 GiB = 7.13 GiB, plus **2.08 GiB deleted-but-open** files held by
the codex tool. Largest contributors:

| Path | In-window growth | Owner |
|---|---|---|
| `/home/ubuntu/IDB` | 2.92 GiB | another project (verification git packs, handoff tar) |
| `/home/ubuntu/.gradle` | 1.19 GiB | Android/Kotlin build cache |
| `/home/ubuntu/.codex` | 0.57 GiB | agent tooling package/logs |
| `/tmp/fx` | 0.40 GiB | video fixtures (other) |
| `/tmp/fone-staging-pg` + log | 0.29 GiB | other staging |
| `/home/ubuntu/.local` | 0.15 GiB | agent runtime DB |
| `/tmp/.org.chromium.*` | ~0.09 GiB | browser profiles |

**VIZHI-owned growth in the same window: monitor evidence 1.3 MB, backups
20.7 MB, collector 48 KB, journal 139 MB.** VIZHI did not cause the growth.

Safe retention plan (proposed; **nothing deleted**, owner approval required):

1. **VIZHI-owned, low risk:** `/tmp/pytest-of-ubuntu` (0.78 GiB test temp) and
   V16 rehearsal dirs under `/tmp/opencode`; `journalctl --vacuum-size=100M`;
   `apt-get clean` (0.19 GiB). Keep all acceptance windows, the current
   monitor window and all backups.
2. **Tool caches (owner):** `.npm` 2.04 GiB (`npm cache clean`), `.cache`
   3.73 GiB (pip + Playwright prune), `.gradle` 1.56 GiB (rebuilt on demand).
3. **Other projects (owner):** `IDB` 4.87 GiB, `ai` 4.66 GiB, `/tmp/ve`
   3.62 GiB Blender files, `/tmp/opencode` 2.54 GiB, `.codex` 1.28 GiB.
4. **Deleted-open 2.08 GiB:** release by restarting the codex tool (owner
   action; not VIZHI).
5. **Retention policy:** monitor daily files keep the current + all acceptance
   windows (≈0.6 MB/day); backups keep 7 daily + 4 weekly (20 MB today);
   databases are never deleted. Alert at 85%, mandatory review at 90%.

---

## 3. Tests

### Reproduction and corrected behaviour (`tests/test_v16_3_settlement_sync.py`, 20)

* `test_audited_behaviour_without_a_deadline_calls_it_missing` — with a
  zero deadline the +16 s boundary is `missing`: the V16.2 failure reproduced.
* `test_just_passed_boundary_is_pending_not_missing` — pending with age 16 s
  and 104 s remaining; `ok`/`reconciled` true.
* `test_boundary_after_the_deadline_is_missing`, `test_exactly_at_the_deadline_is_missing`.
* `test_waits_for_a_booking_and_records_the_retry_trail` — a booking at +0.6 s
  is waited for; `initial_pending=1`, `settled_after_s>0`, retry trail kept.
* `test_exhausted_wait_budget_fails_closed` — pending with no booking and an
  exhausted budget fails; never a pass.
* Zero-rate, non-zero short/long amounts, duplicate events, concurrent
  customer books, Binance and Gate.io independently, cross-venue refusal.
* One-transaction snapshot test (a booking during a read transaction is not
  half-visible).
* Monitor quality-record tests and per-book timing capture.

### Regression

```
PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q -rs
1785 passed, 0 skipped, 0 failed, 31 subtests passed in 332.74s (0:05:32)
```

Environment-gated subset (disposable MariaDB `v16_disposable`,
`vizhi_defect_test`, `vizhi_native_test`, isolated ports 43367/43368, host
Node/Playwright): **96 passed**. V16.3 suite alone: **20 passed**.

The worktree was provisioned with the host's runtime caches
(`data/funding_schedules.json`, `data/instrument_metadata.json`), which are
untracked by design since V16; the deployed host has the same files.

---

## 4. Evidence (committed)

| File | SHA-256 |
|---|---|
| `boundary_evidence.json` | `6311bce83b2c3d9f54cda4df6010e093d200bcf65efe0a058da9424b3c33ef57` |
| `settlement_sync_tests.log` | `d32bb89aff8daf750ad4a4f02010380d4aa93765ea605d5e281cbd023836cc5d` |
| `full_suite_gated.log` | `36d39c3ec5f04ccabb94e01f6d23a9b3e3b60a8968bd791dff13445ed7969da2` |
| `environment_gated_suite.log` | `15199711cc2cd58975945c0c28b315414ab474124001ff09e60a43eed3408f45` |
| `report_env_verification.json` | `56ffc8100b6ed6d5ee51ea650b1e16ccca4075d21c6b32cc8bb4036f88a2e643` |
| `storage_investigation.json` | `208c237fd30893a51406234e14345ba814f40b81a8fd1bb633df60eb2d3b8a7d` |

---

## 5. Remaining limitations

1. **Deployed to staging; not production.** The V16.3 code is live on staging
   and a new window started at 13:54:53Z. Its first sample failed on a deferred
   coverage row from the worker's first pass; the row recovered at 13:56:46Z
   and the next sample was green. The window is not reset, so the 24-hour
   verdict will reflect that startup sample. The V16.2 report and its FAIL
   verdict are preserved.
2. **Deadline policy.** 120 s is deliberate: observed booking latency is
   ≤31.4 s. A venue/worker genuinely slower than the deadline still fails
   closed. The value is explicit and configurable, not a hidden extension.
3. **Verification time.** A boundary check can wait up to 150 s across books;
   the monitor interval is 900 s. A deployment acceptance loop with a tight
   300 s budget should account for this (the observed resolution is ~15 s).
4. **Snapshot support** is implemented for SQLite/WAL (the staging engine's
   database); other dialects keep their default isolation and are unchanged.
5. **Storage cleanup is a plan, not an action.** The largest growth belongs to
   other projects/tooling; deleting any of it requires owner approval.

---

## 6. Attestation

* No deployment, no service restart, no live database write, no monitoring
  reset; C2 (`1600928`) and the seven-day collector (`719666`) were untouched.
* No strategy, risk limit, qualification threshold or security-update
  configuration changed.
* No real-money trading; no unrelated feature development.
* Every number above comes from the committed evidence files.
