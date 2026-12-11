# V16.1 — Independent Audit Remediation

**Audited commit:** `b40e62864783a04c2e39eabd7cb03f8eb9d5fe99`
**Branch:** `fix/v16-stability-correction`
**Scope:** the four release blockers in the independent source-code audit. No
new features, no deployment, no service restart, no live database write, no
strategy/risk/config change.

Every finding was reproduced against `b40e628` before it was corrected. The
raw reproduction output is committed at
`research/external_tech/evidence/v16_1/reproduction_before_fix.log` and
`reproduction_static.txt`.

---

## Reproduction summary

| Finding | Reproduced on `b40e628` | Evidence |
|---|---|---|
| 1. Funding completeness | 6 regression tests failed | `reproduction_before_fix.log` |
| 2. Rollback safety | 5 regression tests failed | same |
| 3. Release-specific reporting | `START/END/DB/REPO/REPORT_NAME/PID` constants and V15 dates in the reusable workflow | `reproduction_static.txt` |
| 4. Git push reliability | `HEAD` read once before the loop; `fetch`/`rebase` return codes discarded; remote verified by filename only | `reproduction_static.txt`, `reproduction_push_old.json` |

The 11 regression tests are in `tests/test_v16_1_audit_remediation.py`; after
the corrections all 32 tests in that file pass (including the 24-hour synthetic
window and the prepared-timer checks added below).

A dynamic reproduction of finding 4 was also captured: the audited
`git_commit_and_push` was loaded from `b40e628` and run against a rejected
push. The push succeeded, the remote ended at `7f23196…`, the function reported
the pre-rebase `head` (`47fb10c…`), `head_matches_remote: false` and
`verified: false`, while `report_on_remote` was `true` merely because the
filename existed. See `reproduction_push_old.json`.

---

## 1. Funding completeness (HIGH)

### Root causes

1. **A settled list was treated as a completeness proof.** `verify_window()`
   returned `status: settled` and only recorded `schedule_error` when the
   venue's cadence endpoint failed. `paper_funding` then had no grid to
   compare against and reported `complete`. Settlement rows prove *what was
   charged*, not that *nothing was missed*.
2. **Completeness was counted, not matched.** The per-trade check only counted
   declared boundaries and published rows; an off-boundary settlement (a venue
   stamp that is not on the declared grid) or a duplicate/contradictory row
   was never classified.
3. **A cadence change inside the window was applied backwards.** Only a change
   *after* the window was rejected; a change between entry and the sample used
   today's interval across the whole window.
4. **A past instant borrowed today's boundary.** `first_boundary_after()`
   returned the declared *next* boundary whenever it was later than the queried
   time, so a boundary that should have settled inside a past window was
   invisible. This was a latent V16.1 defect found while writing the fix.
5. **Coverage writes could fail silently.** `upsert_funding_coverage()` returns
   a boolean; `paper_funding` ignored it and could report `complete` while the
   persisted ledger row was missing or stale.
6. **The evidence window ran to the wall clock, not the exposure.** A closed
   position's book was expected to settle boundaries after it had exited,
   making complete books look partial.

### Corrections

`core/funding_schedule.py`:

* `first_boundary_after()` now walks the declared grid in both directions
  (`steps = (at - next) // interval + 1`), so past windows resolve to the first
  grid point after them.
* `_grid_check()` proves the declared cadence explains the window:
  * a cadence change at or after `since_ms` fails closed (inside or after the
    window);
  * the declared phase must agree with observed history;
  * every declared boundary up to `until_ms` must have exactly one settlement
    within the venue tolerance;
  * every settlement must match a boundary, except a settlement within
    tolerance of the entry edge (venue stamping ambiguity, still booked);
  * off-boundary settlements and missing boundaries are named and incomplete.
* `verify_window()` now returns `status` **and** an independent `complete`
  flag, plus the boundary/off-grid/missing lists. Settled + unproven is
  `partial`, never complete. A zero is still a verified `no_settlement` only
  with a proven grid.
* `coverage()` only uses the declared cadence when the venue has actually
  answered a settlement query within `max_age_s`; schedule freshness is not
  settlement freshness. If nothing has been loaded it refreshes once
  (bounded) instead of guessing.

`core/paper_funding.py`:

* the evidence window ends at the book's last exposure (`max(exit, now)`) plus
  the venue tolerance, not at the wall clock;
* `settled` + incomplete marks the scope `partial` (rows still booked);
* every coverage write's return value is checked; a failed write forces
  `coverage=partial` and is reported in `coverage_write_failures`;
* the coverage row gains `evidence_complete` (additive migration) beside
  `verified_zero`.

### Tests

`tests/test_v16_1_audit_remediation.py::TestFundingCompleteness` (6) and the
extended `tests/test_v16_funding_evidence.py` (23):

* settled without a schedule is `partial`, not complete (Binance and Gate);
* an off-grid settlement is detected and named;
* a cadence change inside the window fails closed; a pre-window change verifies;
* a failed coverage write is never complete;
* a verified zero-settlement window is still complete;
* the past-instant boundary arithmetic resolves backwards.

---

## 2. Automatic rollback safety (HIGH)

### Root causes

* `rollback()` started both services **even when the checkout had not reached
  the running commit**, and only added an alert.
* It recorded the stop result but never refused to proceed when units were
  still active or the database still had live writers.
* Financial integrity was reduced to row counts: a funding amount could change
  while the count stayed identical and the rollback would call it unchanged.

### Corrections (`tools/staging_deploy.py`, `tools/deploy_preflight.py`)

* `rollback()` is now ordered and fail-closed:
  1. stop the writers, then require the units inactive **and**
     `live_writers()` empty; otherwise no checkout and no restart
     (`services_started: false`, services left stopped);
  2. check out the recorded running commit with runtime caches preserved and
     foreign changes refused;
  3. require the exact SHA before any service is started;
  4. start, then confirm active; a non-active result is an alert;
  5. compare the full financial fingerprint (`deploy_preflight.
     financial_fingerprint`: rows, funding total, realised P&L, fees, distinct
     settlements, coverage state) against the pre-deploy baseline, not counts
     alone.
* If verification fails before step 3, the services stay stopped: an
  unverified tree is never started and never reported as a rollback.

### Tests

`TestRollbackSafety` (5) covers failed checkout (no start), live writers (no
checkout, no start), financial change with equal counts, failed restart, and a
successful rollback reaching the exact SHA with equal fingerprints.

---

## 3. Release-specific reporting (HIGH)

### Root causes (`b40e628` `tools/v15_final_report.py`)

* `START`, `END`, `DB`, `C2_STATE`, `EVIDENCE_ROOT`, `REPO`, `BRANCH`,
  `REPORT_NAME` and the baseline PIDs (`1465649`, `1465652`, `682404`,
  `719666`) were module constants of the *reusable* workflow.
* There was no deployment-specific baseline: restarts were compared with PIDs
  compiled into the script.
* Output paths were fixed, so a second run could overwrite historical
  evidence, and the report file lived at the repository root.

### Corrections

* **`tools/release_report.py`** — the reusable workflow. It contains no
  release identity, PID, date or output filename. A JSON config supplies
  `release_id`, evidence/database paths and the baseline; the window is either
  explicit or derived from the baseline anchor (`window_hours`, unique
  `window_id`) so consecutive timer runs cover consecutive, non-overlapping
  windows.
* **`tools/release_baseline.py`** — capture and validation. `capture()` refuses
  unless the deployed commit is a full SHA that exists in the checkout, the
  required services are active with a known `MainPID`/`InvocationID`, the
  collector is running, the database `integrity_check` is `ok`, and the
  financial fingerprint and counts are readable. A historical baseline is
  immutable.
* **Output isolation** — every report goes to
  `<output_root>/<release_id>/<window_id>/` and refuses to overwrite a
  non-empty window directory. `output_root` may not be the repository root.
  Historical V13/V15 evidence is never a target.
* **Verification** — baseline integrity; full observation duration (first
  sample within one interval of the start, last within one interval of the
  end, all slots matched); missing evidence; failed samples; duplicate-slot
  records (reported, not dropped); monitor restarts; service restart against
  the baseline identity (not `NRestarts`); host reboot; collector PID and run
  codes; final runtime verification; financial fingerprint decreases and
  unresolved coverage; C2 continuity via the windowed equity series.
* **Deployment integration** — `tools/staging_deploy.py --release-id <id>`
  captures the baseline at the moment runtime acceptance passes (before any
  later restart could change the identity). If capture fails, the deployment
  is not reported fully accepted (exit 4) and an alert is recorded; the
  already-healthy services are left running rather than rolled back for a
  reporting artifact.
* **`tools/v15_final_report.py`** is now a compatibility shim: it contains no
  workflow, refuses to regenerate the historical V15 report (no baseline was
  ever captured for that window), and delegates `--self-test` to the current
  workflow. `V15_24H_FINAL_REPORT.md` is untouched and still says
  **`FAIL`**.
* **Prepared V16.1 timer/config (not enabled)** — `deploy/v16_1_report.json`,
  `deploy/vizhi-v16-1-report.service`, `deploy/vizhi-v16-1-report.timer`.
  They are marked `PREPARED ONLY`, are not installed (verified with
  `systemctl list-unit-files`) and the report fails closed until an approved
  deployment captures the baseline.

### Tests

`TestReleaseReporting` (14) + `TestSynthetic24HourWorkflow` (2):

* the reusable engine contains none of the historical identities;
* unique release/window output; no overwrite; missing/unverifiable baseline
  fails closed; baseline capture refuses inactive services, a bad SHA and a
  dead collector;
* service restart vs baseline, failed sample, incomplete duration, missing
  evidence, collector break and financial decrease each force `FAIL`;
* a full **97-slot synthetic 24-hour window** with one failed sample and a
  duplicate slot is audited end to end and produces a unique report, raw
  evidence, and an honest `FAIL`;
* the historical V15 report is still `FAIL` and is not referenced by the
  reusable workflow.

---

## 4. Git push reliability (MEDIUM)

### Root causes

`git_commit_and_push()` read `HEAD` once, before the retry loop; discarded the
return codes of `git add`, `fetch` and `rebase`; could push after a failed
rebase; used no per-command network timeout; and verified only the report
*filename* on the remote (a stale commit naming the file passed).

### Corrections (`tools/release_git.py`)

* every git command is wrapped: exit code, timeout, stdout/stderr recorded;
* `HEAD` is recalculated after every successful rebase and that value is what
  gets pushed and verified;
* a failed rebase is aborted (`rebase --abort`) and nothing is pushed; the
  local tree is left clean and on the original commit;
* bounded retries (default 3) with bounded timeouts (`network_timeout`), and a
  failed `fetch` skips the rebase rather than rebasing onto nothing;
* verification requires remote SHA == local `HEAD` **and** the remote blob to
  be byte-identical to the report file that was written (SHA-256);
* an `add` failure stops the job before any commit or network call.

### Tests

`TestPushReliability` (5) + a V16 regression (1):

* rejected push due to a concurrent remote commit recovers via
  fetch/rebase, and the recorded SHA is the rebased one;
* a rebase conflict is aborted, the local tree is clean, nothing is pushed and
  the remote is unchanged;
* authentication/transport failure is bounded (2 attempts, < 30 s) and
  reported;
* remote content mismatch is detected even when the file name and SHA match;
* a failed `git add` is reported and nothing is pushed.

---

## Behaviour changes and compatibility

1. **Stricter funding coverage.** A settled window is now `partial` unless the
   venue's cadence proves completeness. Books whose venue does not publish a
   schedule, whose cadence changed inside the window, or whose settlement list
   has an off-grid/missing boundary will fail the observability gate. This is
   the audit's requirement; the previous `complete` was unproven.
2. **New `funding_coverage.evidence_complete` column** (additive, nullable).
   Historical rows keep their old meaning; the next funding pass after
   deployment populates it.
3. **Coverage freshness.** A declared schedule alone no longer makes evidence
   fresh; the venue must have answered a settlement query within `max_age_s`.
4. **Report output moved** to
   `research/external_tech/evidence/releases/<release>/<window>/`. The
   historical V15 report is not regenerated.
5. **Rollback can leave services stopped.** By design, when the checkout or
   writer quiesce cannot be verified, the rollback refuses to start an
   unverified tree and alerts for an operator.

## Remaining limitations

1. The 24-hour window is verified on **synthetic** evidence; a real window must
   follow an approved deployment (the baseline does not exist until then).
2. Historical cadence reconstruction is deliberately fail-closed: a cadence
   change inside a window cannot be proven from today's interval, even when
   the venue did publish all settlements. This is a conservative rejection,
   not a missing feature.
3. Gate publishes no interval-change timestamp; Gate windows rely on observed
   settlements for the cadence cross-check.
4. The prepared timer is not enabled; enabling it is an owner decision after
   deployment.
5. Node/Playwright UI checks depend on host tooling; they ran in this audit on
   disposable infrastructure and are documented in the acceptance report.
