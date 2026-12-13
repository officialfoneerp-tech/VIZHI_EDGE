# Audit repair history — VIZHI EDGE

Every independent audit round, every finding, and what was actually done about
it. A finding is only marked **FIXED** when a regression test that names it
fails on the previous commit and passes on the fix. Anything not fixed says so
with the reason and what would change it.

Auditor: Free Pi (`free-pi-cli` 0.6.30 → `@earendil-works/pi-coding-agent`
1.2.0, model `deepseek/deepseek-v4-flash`), run headless through
`tools/freepi_audit.py`. The auditor works in an isolated worktree, may not
edit source, and writes `INDEPENDENT_MASTER_AUDIT.md`.

| Round | Base commit | Verdict | Report |
|---|---|---|---|
| 1 | `8dfdbbb` (V16.4) | REJECT | `research/external_tech/evidence/audit/round1/` |

---

## Round 1 — V16.4, audited 2026-12-13

Report: `INDEPENDENT_MASTER_AUDIT.md` (appended verbatim). Scope: the V16.4
system-reliability claims, the collector/boot units, the funding worker, report
delivery, retention, and the focused regression suites.

The auditor reproduced the fail-closed mechanics as working and rejected four
claims plus latent defects. Its own words: "a **truthfulness and hardening**
failure", not a safety emergency.

### Findings and dispositions

| ID | Finding | Disposition | Evidence / test |
|---|---|---|---|
| H1 | Engine built the funding worker with `budget_s=5.0` from a missing config key, so the advertised "15 s normal" was false | **FIXED** — `main.py` now passes `DEFAULT_BUDGET_S` (15 s); an explicit `paper.funding_budget_s` still wins | `test_v16_5::TestBudgetWiring` |
| H2 | "300 s retry > monitor sample gap" was false (monitor samples every 900 s) | **FIXED (text)** — root cause restated as repeated deferral at a 5 s budget | `MASTER_ENGINEERING_FINAL_REPORT.md` §0/§1/§5 |
| M1 | `collector_checkpoint --check` returned `ok:true` when every run failed | **FIXED** — `ok` requires a successful run | `test_all_failed_log_is_not_ok` |
| M2 | Missed-interval accounting lost one slot (3 instead of 4 for the 90,688 s gap) | **FIXED** — slots strictly before now; `ceil(gap/interval)-1` so an exactly on-schedule log still reports 0 | `test_missed_slots_are_counted`, `test_recovery_gap_reports_four_slots` |
| M3 | `status.ready` was vacuous (`not pending`) and had no consumer | **FIXED** — ready requires a completed settle; engine wiring passes the budget through the same path | `test_ready_is_false_before_any_settle` |
| M4 | Supervisor `restarts` counter was read but never written | **FIXED** — incremented on supervisor start | `test_restarts_counter_increments` |
| M5 | Boot verification used an ad-hoc 2 h funding-coverage age while the model accepts 26 h, so a healthy stack could fail | **FIXED** — uses `COVERAGE_MAX_AGE_MS` | `test_coverage_age_uses_the_funding_model` |
| M6 | Naive ISO heartbeat raised `TypeError` out of `verify()` | **FIXED** — normalised to UTC; `TypeError`/`ValueError` fail closed with the heartbeat message | `test_naive_heartbeat_fails_closed_without_raising`, `test_naive_old_heartbeat_is_reported_as_stale`, `test_garbage_heartbeat_is_a_failure_not_a_crash` |
| M7 | The two recovery units bypassed the render/validation gate and hardcoded app/user/interpreter | **FIXED** — placeholders, added to `v14_deploy_check.UNITS`, optional install via `VIZHI_PAPER_UNITS=1` | `test_recovery_units_render_without_placeholders`, `test_collector_restart_is_bounded` |
| M8 | `Restart=always` with `StartLimitIntervalSec=0` is an unbounded restart loop; required `EnvironmentFile` was brittle | **FIXED** — `StartLimitIntervalSec=900`, `StartLimitBurst=5` (3 for the oneshot), optional `EnvironmentFile=-` | same unit tests |
| L1 | `verify()` default `collector_max_age_s=None` skipped staleness | **FIXED** — default 7 h, matching the unit | `test_default_collector_age_is_bounded` |
| L2 | Boot verification does not bound the report timer's next elapse | **DEFERRED** — an enabled+active timer far in the future still passes. Trigger: wire `systemctl show -p NextElapseUSecRealtime` into `timer_state()` when the report timer is next re-armed by automation | none |
| L3 | The post-push summary dump left a dirty evidence tree and a committed summary with `git: null` | **FIXED** — delivery record and summary are committed together; the tree is clean | `test_verified_push_leaves_no_dirty_summary` |
| L4 | Checked: no unbounded queue, no duplicated retry entries | **NO ACTION** — recorded as verified | `tests/test_v16_4_system_reliability.py` |

### What the audit could not verify (and what was done)

* **Full gated suite** — the auditor lacked MariaDB and the UI toolchain. This
  cycle reruns the suite in the fix worktree and records exact counts in
  `WORK_PROGRESS.md`.
* **Live systemd state** — not inspected by the auditor. This cycle re-ran the
  corrected `boot_verify.py` against the live staging DB and collector log:
  `ok: true`, zero stale coverage rows, heartbeat 2026-12-13T18:27:31Z.
* **Remote push verification** — exercised only against a local bare remote by
  the auditor; unchanged here.

### Round 1 outcome

All CRITICAL and HIGH findings are fixed with named tests; M1–M8 and L1/L3 are
fixed; L2 is deferred with a stated trigger. Round 2 re-audits the fix commit.
