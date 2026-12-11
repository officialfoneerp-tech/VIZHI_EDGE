# V16.2 — Final Pre-Deployment Acceptance

**Branch:** `fix/v16-stability-correction`
**Audited base:** `f426d95ae2c14ff67bddf8b16306036dc5297204`
**Tested commit (code, tests, evidence):**
`bf77e83224b01ec992515e9f66b5437dbb862522`
**Verdict:** **PASS — READY FOR OWNER-APPROVED STAGING DEPLOYMENT (not deployed)**

No staging/production deployment, no service restart, no live database write,
no C2/collector interruption, no strategy change, no new feature.

---

## 1. Remaining audit gaps — closed

The V16.1 workflow could still PASS on missing evidence. Each path was
reproduced against `f426d95` with the same negative suite before correction:
**26 failed, 8 passed**. After correction: **34 passed**.

| Path | Audited behaviour (false PASS) | V16.2 guard | Negative test |
|---|---|---|---|
| Collector log missing | `read_text` failed silently; only the PID was compared | readable log required | `test_missing_log_fails` |
| Collector log unreadable | same | text read must succeed (a directory is unreadable) | `test_unreadable_log_fails` |
| No scheduled runs | zero runs accepted | `runs >= floor(window / interval)` | `test_empty_log_fails`, `test_too_few_scheduled_runs_fail` |
| Run gap | a gap was not checked | max gap ≤ 1.5 × interval + 300 s | `test_a_gap_between_runs_fails` |
| Failed run | `rc != 0` was collected but only PID decided | any non-zero/unknown rc fails | `test_failed_run_fails` |
| Fingerprint unreadable | exception became `{'error':…}`, then ignored | error fails | `test_unreadable_fingerprint_fails` |
| Fingerprint field missing/None | missing keys skipped | all required numeric fields | `test_missing_required_field_fails`, `test_none_field_fails` |
| Inconsistent counts | not checked | distinct ≤ rows, unresolved ≤ coverage rows | `test_inconsistent_counts_fail` |
| DB integrity | only via a nested check that could be absent | direct `PRAGMA integrity_check`/FK check | `test_none_field_fails` (integrity path) |
| Baseline service missing | empty current identity compared as "no change" | identity present, active, PID and InvocationID non-empty | `test_missing_service_identity_fails` |
| Identity query error | swallowed into `{}` | a failed identity query fails | `test_identity_query_error_fails` |
| Boot id unreadable | `boot=None` meant "no reboot" | unreadable boot id fails | `test_unreadable_boot_identity_fails` |
| C2 state missing/unreadable | empty dict, verdict unaffected | required, parseable object | `test_missing_c2_state_fails`, `test_unreadable_c2_state_fails` |
| C2 cycles backwards | not compared | cycles must not decrease vs baseline | `test_cycles_going_backwards_fail` |
| C2 error field | not read | any `error`/`errors` fails | `test_c2_error_field_fails` |
| Baseline C2 continuity absent | no comparison possible, still PASS | baseline must carry C2 cycles | `test_baseline_without_c2_continuity_fails` |
| Monitoring gap | `gaps` computed but unused | any gap fails | `test_a_monitoring_gap_fails` |
| Account isolation | only via a nested `critical`list | required check must be present and `ok` | `test_account_isolation_not_asserted_fails`, `…false_fails` |
| Funding mark quality | not checked | every book and the ledger must be `exact`/unset | `test_estimated_mark_quality_fails` |
| Checks not asserted | `ok:true` accepted | `checks_asserted` must be true | `test_checks_not_asserted_fails` |
| Verify without detail | `ok:true` accepted | all 9 required checks present and true | `test_runtime_verification_without_checks_fails` |
| Window not ended | a partial future window could pass | `now >= window_end` required | `test_a_window_that_has_not_ended_fails` |
| Baseline without C2 service | validator allowed it | baseline must name `vizhi-c2-paper` | `test_baseline_must_name_the_c2_service` |

### Corrections

* `tools/release_report.py`
  * collector block with readable/expected-runs/gap/rc checks and
    `collector.required` / `collector.interval_s` configuration;
  * fingerprint completeness, type, consistency, error and DB-integrity
    checks; every problem named in `fails` and in the summary;
  * service identity requires active, PID and InvocationID, and refuses a
    failed identity query; a missing baseline unit fails;
  * boot identity, C2 state (missing/unreadable/cycles/error) and baseline C2
    continuity are required;
  * monitoring gaps, required runtime checks, account isolation and funding
    mark quality are gate inputs;
  * the observation window must have ended;
  * `_verify()` now returns the per-check detail the gate needs (a bare
    `ok:true` cannot pass).
* `tools/release_baseline.py`
  * C2 continuity (`cycles`, `equity`, positions) is captured;
  * `vizhi-c2-paper` is a required baseline service.
* `tools/staging_deploy.py`
  * baseline capture passes the C2 snapshot (`--c2-state`) at acceptance.
* `deploy/v16_1_report.json`
  * `collector: {required: true, interval_s: 21600}`, `require_c2: true`,
    `release_checkout: /home/ubuntu/edge`, `verify_checkout_commit: true`.
* `tools/v16_2_timer_drill.py`
  * verifies the prepared timer end to end (see §3).

---

## 2. Regression results

### Full suite — all environment gates enabled

```
STAGING_DATABASE_URL=…/v16_disposable  AUDIT_DEFECT_DB_URL=…:43367/…
AUDIT_NATIVE_DB_URL=…:43368/…          PYTHONPATH=.:tests
.venv/bin/python -m pytest tests -q -rs
```

```
1766 passed, 0 skipped, 0 failed, 31 subtests passed in 426.09s (0:07:06)
```

Disposable MariaDB schemas (`v16_disposable`, `vizhi_defect_test`,
`vizhi_native_test`) and isolated forwarders were created for the run and
dropped afterwards; the UI tests ran on the host Node/Playwright through a
worktree-local `node_modules` link (removed afterwards). No live schema was
opened read-write.

### Environment-gated subset

```
96 passed in 57.54s   (7 files: MariaDB staging, concurrency, V14 MariaDB,
                       independent audit cases, acceptance evidence,
                       Tailwind build, Playwright layout)
```

Zero unexplained skips.

### V16.2 negative suite

```
34 passed in 23.77s
```

### V16.1 + V16.2 (re-checked together)

`63 passed` — the earlier audit-remediation tests still pass with the stricter
gate (their synthetic healthy fixtures now supply the full check detail).

---

## 3. Prepared timer verified against the actual deployment

`tools/v16_2_timer_drill.py` ran against the running deployment, read-only:

| Item | Value |
|---|---|
| Deployment commit (staging checkout HEAD) | `dbea66e7411fe8c6d8a5071aabd09eca91844314` |
| Services captured | engine `1600702` / web `1600933` / C2 `1600928` with InvocationIDs |
| Collector | PID `719666` |
| C2 cycles at baseline | 1399 |
| Financial state | read-only backup copy with the additive migration applied (the live DB has not been migrated yet) |
| Window selected automatically | **2026-12-10T09:05Z → 2026-12-11T09:05Z** (`20261210T0905Z-24h`) |
| Samples | 97/97 slots, duration complete, 0 duplicates |
| Collector continuity | 4/4 expected 6-hour runs, no gap, no failed run |
| Runtime verification | `ok:true`, checks asserted, no problems |
| Fingerprint / integrity | complete, consistent, `integrity_check ok` |
| **Verdict** | **PASS** |

This is the first *completed* 24-hour window under the prepared timer
semantics: `window_id:auto`, `window_hours:24`, anchored at the captured
baseline, no explicit dates. Consecutive runs select consecutive windows
(unit tests: `TestAutomaticWindowSelection`).

---

## 4. Deployment and rollback rehearsal

`tools/deploy_rehearsal.py` on a read-only backup of the live DB and a
disposable worktree:

```
ok: true · 11.5 s
preflight ok · quiesce(writers) none · compile ok · import ok
old-code read ok · restore counts equal · recovery fingerprint equal
db_recovery ok · rollback_drill ok (dirty-cache rollback, foreign change refused)
```

No service was started, stopped or restarted.

---

## 5. Evidence artifacts (committed)

| File | SHA-256 |
|---|---|
| `reproduction_before_fix.log` | `8069fd448b34967f8d0970471be4e62abc2258d76d8ac7eaf9ea8385e81ea4d3` |
| `missing_evidence_tests_after_fix.log` | `467744e5eda5529d7fe953cc9700cbdf06e1d80d4378b2810aee5846844ea8d7` |
| `full_suite_gated.log` | `2054af99232c7a592d2fec4c8237128235d0027fe1a5c2cf3a997942354e02e7` |
| `environment_gated_suite.log` | `2f1f33e976062967fd4211788990b9066cb6d8664132bdd3218c1d886e9ccb8d` |
| `timer_drill.json` | `26830ffd792781edbc301bf1d4e730096d3243d54ef9ca454e0b4f2055f34afb` |
| `deployment_rehearsal.json` | `426abc66e0909a4823a6347adf6f886d3e34729dc4562ca095923b00c9456ea4` |

Reproduce: `tools/v16_2_timer_drill.py`, `tools/deploy_rehearsal.py`,
`pytest tests/test_v16_2_missing_evidence.py`, and the full-suite command in
§2.

---

## 6. Remaining blockers and limitations

1. **The real release baseline does not exist until deployment.** The drill
   baseline is a read-only snapshot of the current deployment written to a
   temporary directory; the configured `…/releases/v16.1/baseline.json` is
   created by the approved deployment (`staging_deploy.py --release-id v16.1`)
   at the moment runtime acceptance passes.
2. **The live staging DB still lacks the additive V16 migration.** The drill
   used a consistent read-only copy with the migration applied; the live
   schema changes only with the approved deployment.
3. **No real 24-hour window has been observed.** The workflow is verified on
   synthetic monitor evidence anchored to the real deployment; the timer stays
   disabled until after deployment.
4. **Collector parsing assumptions.** The continuity check expects the
   established log format (`<ISO-8601> … rc=<n>`). A format change would fail
   closed (readable but zero runs) rather than pass.
5. **C2 continuity is cycle/equity-based.** A state file that keeps cycles
   monotonic while losing a position would not be detected by this check; the
   position count is recorded in the baseline and window snapshots for audit.
6. **The prepared timer is not enabled.** Enabling is an owner decision after
   deployment (`systemctl enable --now vizhi-v16-1-report.timer` with the
   installed units); it is verified as not installed today.

---

## 7. Attestation

* No staging or production deployment was performed.
* No running service was started, stopped or restarted; C2, the staging
  engine/web, the monitor and the seven-day collector kept their PIDs.
* No live database row was inserted, updated or deleted; every database read
  was read-only or on a disposable copy.
* No monitoring clock was reset; the V15 historical `FAIL` report is unchanged.
* No strategy, risk limit, qualification threshold, security-update
  configuration or `config.yaml` value was changed.
* No real-money order was placed.
* All numbers above come from the committed evidence files.
