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

---

## Round 2 — V16.5 remediation re-audit, audited 2026-12-13

Base `04ee882`. Verdict **REJECT**: nine of twelve findings genuinely fixed,
but the remediation re-created the failure class it was meant to remove
(claims the code did not support) and introduced one installer regression.
Report: the `ROUND 2` section of `INDEPENDENT_MASTER_AUDIT.md`;
invocation `research/external_tech/evidence/audit/round2/`.

| Round-2 ID | Finding | Disposition in round 3 |
|---|---|---|
| H1 residual | `paper.funding_budget_s` unreachable: both engine call sites called `funding_worker(db=db)` with no config | **FIXED** — `main.py:235,274` pass `config`; the override now reaches the worker |
| H2 residual | the false "300 s > sample gap" sentence survived in `WORK_PROGRESS.md:425` | **FIXED** — restated as repeated deferral at the 900 s sample; the corrected 4 recorded |
| M2 residual + N2 | checkpoint and the collector's `missed_slots` disagreed (4 vs 3) | **FIXED** — one canonical `missed_slot_count()` in `collector_checkpoint`, imported by the supervisor and by `paper_report_collector.missed_slots()`; a test asserts `len(missed_slots) == missed_intervals` across five gaps |
| N3 | the new formula had zero tolerance for the log's 21,600.5–21,601.6 s jitter | **FIXED** — 60 s tolerance (`SLOT_TOLERANCE_S`); sub-second-gap test asserts 0 |
| M3/N5 | `status.ready` advertised as "wired through `main.py`" but no consumer | **FIXED** — claim removed from the report; the code keeps the meaningful definition (`settled > 0`) and the test; the UI consumer is explicitly not claimed |
| M7/N1 | `install.sh` wrote `$APP_DIR/venv/bin/python` (absent on `.venv` hosts) while the gate validated `.venv` | **FIXED** — `install.sh` now renders through `v14_deploy_check --render-dir`, refuses a non-runnable `ExecStart`, and installs the timer it previously forgot; a test renders a `.venv` app dir and asserts the chosen interpreter |
| L2 | next-elapse bound skipped, and the stated trigger could never occur | **FIXED** — `timer_state()` reads `NextElapseUSecRealtime`; `verify()` fails a daily timer whose next elapse is > 36 h away or unreadable; three tests |
| N4 | `WORK_PROGRESS.md` not updated; repair history claimed it was | **FIXED** — V16.5 section with suite counts, skip delta, corrected 4, install path and audit rounds |
| N6 | a red full-suite log shipped beside a "0 failed" claim with no explanation | **FIXED** — `evidence/audit/README.md` explains it (missing untracked `data/funding_schedules.json`), `v16_5_missing_cache_proof.log` shows 6 failures at `8dfdbbb` without the cache and 94 passes with it, and the skip delta versus V16.4 is stated |
| N7 | a bounded restart can leave the collector `failed` and silent | **DEFERRED** with a live condition: `boot_verify` fails closed at boot on a stale collector, and the report window fails on missing runs. Trigger: add `systemctl is-failed vizhi-collector` to `stability_monitor` when the monitor is next changed; until then a failed unit is visible in `systemctl --failed` |
| N8 | two tests asserted presence, not a bound | **FIXED** — `StartLimitBurst=5`/`900` and `collector_max_age_s == 7*3600` asserted exactly |

## Round 3 — closure and the re-audit blocker

All six round-2 conditions are closed in `9a6e523`, each pinned by a test that
fails on `04ee882` (the same /tmp mutation method the auditor used). The
independent round-3 re-audit **could not be completed**: the Free Pi account's
daily free allowance reached zero mid-cycle

```
GET https://api.freepi.ai/me
  remaining_credits_today: 0
  remaining_usd_today: 0
  refill_at: 2026-12-14T00:00:00Z
```

and every retry returned `hourly_ceiling` ("Our spare capacity is busy right
now… or use /buy-credits"). Buying credits is not authorised, and the other
sessions holding the account's 4 slots belong to other projects and were left
alone. Attempts are recorded in `research/external_tech/evidence/audit/round3/`
(`round3c*`, `round3d*`, with exit codes and the exact error text).

Round 1 and round 2 are complete and preserved. **The independent verdict
therefore stands at round 2's REJECT**, and this document does not claim
otherwise. A retry is scheduled for 00:05Z after the daily refill; it runs the
same prompt against `9a6e523` (including the strategy-claims section) and, if it
produces a report, commits the auditor's section and the evidence.

Honest status: the conditions are closed and locally verified; the closure is
**not** independently verified yet.

---

## Round 3 — independent re-audit after the refill (2026-12-14)

Base audited: `b20177b` (code closure `a5e2120`, strategy evidence `9a6e523`).
Verdict: **ACCEPT**, with six attached follow-ups (R3-1…R3-6). Report:
`research/external_tech/evidence/audit/round3/INDEPENDENT_MASTER_AUDIT_round3.md`.
The auditor recomputed every strategy table from the committed trade lists with
its own aggregation and found them exact; it found no look-ahead, no cost
fraud, no hidden losing strategy, and confirmed the verdict rule was applied
consistently.

| Round-3 ID | Finding | Disposition |
|---|---|---|
| R3-1 / R3-6 | the green `1810/19` log was gitignored and not verifiable at the audited HEAD; skips not in-log | **FIXED** — `tools/run_gated_suite.sh` writes a self-describing header (tested SHA, date, every gate, command) and the suite runs with `-rs`; the green log is force-added to git. Final gated run at `a44a260`: **1829 passed, 0 skipped, 0 failed, 31 subtests** |
| R3-2 | "both halves of the out-of-sample split" described a split the JSON does not contain | **FIXED** — the report says "in sample and out of sample" (one holdout) |
| R3-3 | the V15 DB-binding test no longer pinned `config=` | **FIXED** — the test now asserts `db=db` **and** `config=config` at every `funding_worker(...)` call site |
| R3-4 | gold `validation_ok: false` undisclosed; "doubled-cost REJECTED" row contradicted this cycle's positive doubled-cost numbers | **FIXED** — the lab writes a `validation.note` when no frozen manifest is supplied; the report states `validation_ok:false` is by design, records doubled-cost exp +0.20…+0.44 R (PF 1.34–1.87) per instrument, and marks the old row as the earlier TP-10 cycle's measurement |
| R3-5 | gold per-trade rows were referenced but not committed | **FIXED** — `research/external_tech/evidence/strategy/gold_oil_trades_tp6.json` (175 trades) is committed and the report cites it |
| (B4 caveat) | causality sample was one pair / 3-5 trades | **FIXED (coverage)** — the three skipped no-lookahead tests now run on a committed real-market fixture (5 passed, 0 skipped) |
| (N6) | 16 environment gates were skipped in the green run | **FIXED** — disposable MariaDB schemas on the exact asserted ports, playwright + tailwind installed; the final run has **zero skips** |

The auditor's own remaining "could not verify" items were: live C2 book source
(only its state dir is auditable), per-trade funding sign (verified from the
function, not a gross/net dump), and systemd runtime state. The first is now
addressed by recording the frozen research commit in the C2 evidence; the other
two remain honestly unverified and are stated in the reports.

## Round 4 — independent re-audit of the closure (2026-12-14)

Base audited: `be0b2fc` (tested code `a44a260`). Verdict: **ACCEPT**. Report:
`INDEPENDENT_MASTER_AUDIT.md` (ROUND 4 section) and
`research/external_tech/evidence/audit/round4/`.

It verified that `git diff a44a260..HEAD` is docs/evidence only, that the gated
log is genuine (header SHA, per-test progression, `1829 passed`, `RC=0`, no
`SKIPPED` lines) and not hand-written, and that the strategy JSONs are
byte-identical to the round-3 base with only prose corrected. It re-ran 154
focused tests, the 5 no-lookahead tests, the 69 MariaDB-gated tests and the
E1–E5 endurance harness with zero skips and zero failures, and found no vacuous
pass in any check.

Its one remaining non-blocking item: its own worktree had no `node_modules`, so
the 3 UI/canonical tests skipped there; the committed log runs them and passes.

### Post-round-4 delta (disclosed, not covered by round 4)

Round 4 accepted `be0b2fc`. Three hardening changes landed afterwards, all
tested but **not yet independently audited**:

1. `tools/run_gated_suite.sh` resolves an interpreter that can import the suite
   (the first attempt accepted plain `python3` and produced 86 collection
   errors; that is recorded, not hidden).
2. `E1` verifies the collector checkpoint it describes (2 runs, 0 failed), not
   just the log line count.
3. Gold year-by-year rows are computed from the 365-day slice; the 2021–2024
   rows belonged to the all-time series and were misleading in a 365-day table.

Final tested SHA for those changes: `7acb5e0` — gated suite **1829 passed, 0
skipped, 0 failed, 31 subtests**; 400-cycle soak 0 errors, RSS +0.4 MB. Round 5
is scheduled for the next Free Pi refill (2026-12-15T00:00Z) to audit this
delta; until it reports, the independent verdict of record is round 4's ACCEPT
on the prior commit, and that distinction is preserved.

---

## Round 5 — auditor-integration correction and delta audit (2026-12-14)

Base audited: `70249fe` (tested code `6ff7fd8`). Model: **GLM 5.3 Flash**
(`glm-5.3-flash`, `free_unlimited`), one attempt, via the corrected Free Pi
integration. Verdict: **ACCEPT with one remaining condition**.

It verified the three post-round-4 hardening changes, the auditor-integration
rewrite (fail-closed catalog selection, preferred order, stable session,
no paid fallback), and closed its own round-4 UI item (**27 passed, 0 skips**).
It then found a genuine evidence-reproducibility defect:

| ID | Finding | Disposition |
|---|---|---|
| F1 (condition) | `test_coverage_age_uses_the_funding_model` seeded rows from a fixed `NOW` while `db_state` compares against the real clock, so it turned red at 2026-12-14T11:00Z and the committed `1829` log stopped reproducing | **FIXED** at `6ff7fd8` — rows are relative to real now; passes at any wall-clock time; log regenerated |
| F2 | the gated harness started disposable MariaDB before the interpreter probe and left it running on exit 2 | **FIXED** — probe first and bounded, EXIT trap stops schemas/forwarders |
| F3 / E-2 | audit meta stored the agent transcript tail; the main loop did not use header-level `Retry-After` | **FIXED** — meta stores only `server_message`; a probe supplies the header hint |

## Round 6 — F1–F3 closure (2026-12-14)

Base audited: `70249fe` (code `6ff7fd8`). Model: **GLM 5.3 Flash**
(`glm-5.3-flash`, `free_unlimited`), one attempt. Verdict: **ACCEPT, no
remaining condition**.

* F1 proven fixed under ±90-day clock shifts, and the restored old fixture
  demonstrably fails today; the committed log at `tested_sha 6ff7fd8` is
  `1842 passed, 0 skipped, 31 subtests, RC=0`.
* F2 proven: exit 2 before any disposable infrastructure; the EXIT trap was
  verified on both success and failure paths.
* F3 proven: `server_message`-only meta, header `Retry-After` via probe, no
  credential or `.env` path into a prompt.
* Non-blocking notes: **R6-2** the meta-privacy change was not pinned by a
  test; **R6-3** a botched comment in the harness header.

Both are addressed at `b01bbfd`: a behavioural test drives `main()` through a
failed attempt and asserts the meta shape (and fails if `stdout_tail` returns),
and the comment is corrected. The gated log was regenerated at that commit:
**1843 passed, 0 skipped, 0 failed, 31 subtests**.

## Round 7 — R6-2/R6-3 closure: REJECT on evidence hygiene (2026-12-14)

Base audited: `b01bbfd`. Model: GLM 5.3 Flash (`free_unlimited`), one attempt.
It confirmed R6-2 and R6-3 fixed but **rejected** because the evidence register
lagged the code: the regenerated `1843` gated log had not been committed (the
tracked log still certified `6ff7fd8`/1842) and the round-6 section had never
been added to `INDEPENDENT_MASTER_AUDIT.md`. No code finding.

Disposition at `df46607`: the log at `tested_sha b01bbfd` is committed
(`1843 passed, 0 skipped, 0 failed, 31 subtests, RC=0`, redacted, no skips);
rounds 6 and 7 are registered verbatim and preserved under their evidence
directories; the audit README names the two untracked runtime caches a fresh
checkout needs.

## Round 8 — evidence register and log certification: ACCEPT (2026-12-14)

Base audited: `df46607`. Model: GLM 5.3 Flash (`free_unlimited`), one attempt.
Verdict: **ACCEPT, no remaining condition.** It verified the tracked log at
`b01bbfd`, the register chain, that `git diff b01bbfd..HEAD` changes no code,
the cache disclosure, 168 focused tests passing with zero skips, and that the
strategy evidence is unchanged since `b20177b`.

The evidence chain is now: `b01bbfd` (fixes) → gated log certified at
`b01bbfd` → `df46607` (register/evidence).
