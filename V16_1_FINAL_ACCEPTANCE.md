# V16.1 — Final Acceptance

**Branch:** `fix/v16-stability-correction`
**Audited base:** `b40e62864783a04c2e39eabd7cb03f8eb9d5fe99`
**Acceptance date:** 2026-12-11
**Commit under test (all code, tests and docs):**
`36b0ff7a0bdf2777e7e0296f0ca5332b9691547c`
**Evidence-log follow-up (no code change):**
`197c974716c24c8a4dac0a23576b7da0aaa3eaf0`
**Verdict:** **PASS — READY FOR OWNER-APPROVED STAGING DEPLOYMENT (not deployed)**
**Strategy, risk limits, security-update configuration:** unchanged
**Services touched:** none · **Live database writes:** none · **Real orders:** none

---

## 1. Blocker closure

| Audit finding | Reproduction on the audited commit | After correction | Evidence |
|---|---|---|---|
| 1. Funding completeness (HIGH) | 6 regression tests failed | 6/6 pass; settled-without-schedule, off-grid, cadence-change and write-failure all incomplete | `reproduction_before_fix.log`, §3.1 |
| 2. Rollback safety (HIGH) | 5 regression tests failed | 5/5 pass; no start on unverified checkout, writer quiesce required, fingerprint compared | §3.2 |
| 3. Release-specific reporting (HIGH) | hardcoded V15 dates/PIDs/outputs, no baseline | generic engine + verified baseline + unique output + no overwrite; V15 FAIL preserved | §3.3 |
| 4. Git push reliability (MEDIUM) | HEAD read once, rc ignored, filename-only verification | every rc checked, HEAD recalculated after rebase, conflicts aborted, bounded timeouts, remote content verified | §3.4 |

`V16_1_AUDIT_REMEDIATION.md` records the root causes, corrections and
behaviour changes.

---

## 2. Regression results

### Full suite — every environment gate enabled

```
STAGING_DATABASE_URL=mysql+pymysql://v16_test:***@127.0.0.1:3306/v16_disposable
AUDIT_DEFECT_DB_URL=mysql+pymysql://v16_test:***@127.0.0.1:43367/vizhi_defect_test
AUDIT_NATIVE_DB_URL=mysql+pymysql://v16_test:***@127.0.0.1:43368/vizhi_native_test
PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q -rs
```

```
1732 passed, 0 skipped, 0 failed, 31 subtests passed in 438.05s (0:07:18)
```

The three disposable MariaDB schemas were created for this run and dropped
afterwards; ports 43367/43368 were isolated forwarders to the local server, so
no live schema was opened read-write. The UI tests used the host's Node/
Playwright installation through a worktree-local `node_modules` link (removed
after the run).

### Previously skipped tests — all 16 investigated and run

| Skip reason (before) | Where it ran | Result |
|---|---|---|
| `STAGING_DATABASE_URL` — `test_mariadb_staging` (4) | disposable `v16_disposable` | pass |
| `STAGING_DATABASE_URL` — `test_settlement_concurrency` (1) | disposable `v16_disposable` | pass |
| `AUDIT_DEFECT_DB_URL` — `test_v14_mariadb` (4) | disposable `vizhi_defect_test` | pass |
| `AUDIT_DEFECT_DB_URL` — `test_independent_audit_cases` (3) | disposable `vizhi_defect_test` | pass |
| `AUDIT_NATIVE_DB_URL` — `test_acceptance_execution_evidence` (1) | disposable `vizhi_native_test` | pass |
| node/tailwind — `test_canonical_sync` (1) | host Node + Tailwind in the worktree | pass |
| node/playwright — `test_ui_layout` (2) | host Node + Playwright Chromium | pass |

**Zero unexplained skips.** The isolated environment-gated rerun of the seven
files: `96 passed` (`environment_gated_suite.log`).

### V16.1 audit-remediation tests

```
pytest tests/test_v16_1_audit_remediation.py -q
32 passed in 12.95s
```

| Class | Tests | Coverage |
|---|---|---|
| `TestFundingCompleteness` | 6 | settled-without-schedule (Binance and Gate), off-grid, cadence change inside the window, write failure, verified-zero control |
| `TestRollbackSafety` | 5 | failed checkout, live writers, financial change with equal rows, failed restart, successful exact-SHA rollback |
| `TestReleaseReporting` | 14 | no release identity in the engine, unique output, no overwrite, baseline missing/unverifiable/capture refusal, restart, failed sample, duration, missing evidence, collector, financial decrease, prepared timer disabled, self-test |
| `TestPushReliability` | 5 | rejected push recovery + rebased HEAD, conflict aborted, auth bounded, content mismatch, fetch failure |
| `TestSynthetic24HourWorkflow` | 2 | 97-slot window with a failed sample and duplicate slot; historical V15 preservation |

The V16 suites were re-run with the corrected code: `V16 funding 23`,
`monitor 10`, `report automation 11`, `deploy safety 8` — all pass in the final
full-suite run.

---

## 3. Correction evidence

### 3.1 Funding (live, read-only venue queries)

`tools/v16_verify_corrections.py` re-classified the three V15 windows:

| Window | Old verdict | New verdict | Proof |
|---|---|---|---|
| TUT 22:00:55 → 22:12:23 | unresolved | **no_settlement** | venue 4 h cadence; next boundary 00:00 |
| ZK 22:00:55 → 22:12:23 | unresolved | **no_settlement** | same |
| XAU 20:00:07 → 20:12:39 | unresolved | **no_settlement** | same |
| TUT control after 00:00 | — | **settled** | published row |

The stricter completeness rule is additive: a settled window with an
unavailable/inconsistent schedule, an off-grid row, a missing boundary or an
in-window cadence change is now `partial`, not `complete`.

Migration rehearsed on SQLite and on MariaDB: `funding_coverage` gains
`evidence_complete` beside the V16 provenance columns; old code still reads
the table.

### 3.2 Rollback / deployment rehearsal (disposable only)

`tools/deploy_rehearsal.py` on a read-only backup of the staging DB and a
disposable git worktree:

```
ok: true, duration 9.5 s
preflight ok · quiesce(writers) none · compile ok · import ok
rollback-read old code ok · restore counts equal · plan fingerprints equal
db_recovery ok · rollback_drill ok (dirty-cache rollback, foreign change refused)
```

No service was started, stopped or restarted; no live database was written.

### 3.3 Reporting — synthetic 24-hour workflow

`release_report.self_test()` and the 97-slot synthetic test:

```
release: synthetic/v16.1 · window 97 slots · 15-minute cadence
97/97 slots matched · duration complete · 1 failed sample · 1 duplicate record
verdict FAIL · unique output dir · report + summary + raw evidence written
second run refused (no overwrite) · unverifiable baseline refused
```

Raw: `synthetic_24h_selftest.json`. The prepared V16.1 timer/config is present
in `deploy/` and confirmed **not installed** (`systemctl list-unit-files`
returns nothing). The historical `V15_24H_FINAL_REPORT.md` is unchanged and
still says **`FAIL`**; the generic engine contains no reference to it.

### 3.4 Push verification

Tests cover: a rejected push (concurrent remote commit) recovering through
fetch/rebase with the rebased HEAD recorded and pushed; a rebase conflict
aborted with a clean tree and unchanged remote; bounded authentication failure
(2 attempts, < 30 s); remote blob content mismatch detection even when the SHA
and filename match; and a failed `git add` stopping the job before any network
call.

---

## 4. Evidence artifacts (committed)

| File | SHA-256 |
|---|---|
| `reproduction_before_fix.log` | `445548d7d970353268bcfd9fba78dcb1d2a4beeb2e8a1d24c4e110ab3765b7a6` |
| `reproduction_static.txt` | `88dc1b10a3f31acf9cefb10f907c2f0abe4400dfb6d695e9d85be8464257d3c2` |
| `reproduction_push_old.json` | `65bb1b5a2c383898a0d36a8f805254e3a0adcc7577366d2cce9453e819512827` |
| `audit_remediation_tests_after_fix.log` | `7f10debddb9d894e06bee13279feff455584166b54e26b55f3f0da876a5b34da` |
| `environment_gated_suite.log` | `346b137a25d66e562f45d29edc67ef664ca36fb28df2aa1dd1a7cca6addaf920` |
| `full_suite_gated.log` | `c592a16c1078eb6981953e613825d877d598d0c1040a08174642240ddc8275bf` |
| `deployment_rehearsal.json` | `19fe05431fd5f03326c6154b3bdb238c62afc7af7bf3899f10d0f1607fb9a369` |
| `synthetic_24h_selftest.json` | `be23e402d22adc0f5529952e5ad9a1ad9067c3e2bad7c19659d1b6dc84747d38` |

Reproduce: `tools/v16_verify_corrections.py`,
`tools/deploy_rehearsal.py`, `tools/release_report.py --self-test`,
`pytest tests/test_v16_1_audit_remediation.py`, and the full-suite command in
§2.

---

## 5. Remaining limitations

1. **No real 24-hour window yet.** The workflow is verified on synthetic
   evidence. A real window requires an approved deployment and a captured
   baseline; the prepared timer stays disabled until then.
2. **Stricter funding coverage is intentional.** A venue that cannot declare a
   cadence, changes it inside a window, or publishes an off-grid settlement now
   makes coverage `partial`. Old rows keep their historical semantics; the new
   `evidence_complete` column is populated by the next pass after deployment.
3. **Rollback may leave services stopped.** When the exact SHA or writer
   quiesce cannot be verified, the rollback refuses to start an unverified tree
   and alerts — a deliberate choice over running unknown code.
4. **Gate has no interval-change timestamp.** Gate windows rely on observed
   settlements for the cadence cross-check.
5. **The deployment baseline hook is prepared, not exercised.** No deployment
   was performed, so `staging_deploy.py --release-id` ran only through
   `tools/release_baseline.py.capture()` unit coverage; the hook is a small
   call at the point where runtime acceptance is green.
6. **Historical V15 replay is disabled by design.** No baseline was captured
   for that window; its committed report remains the historical `FAIL` record.

---

## 6. Attestation

* No staging or production deployment was performed.
* No service was started, stopped or restarted; C2, the staging engine/web,
  the monitor and the seven-day collector were not interrupted.
* No monitoring clock was reset; the original V15 evidence files were left
  untouched and the historical verdict is preserved.
* No live database row was inserted, updated or deleted. Disposable schemas and
  read-only backups were used and dropped/left untouched.
* No strategy, risk limit, qualification threshold, `config.yaml` value or
  security-update configuration was changed.
* No real-money order was placed.
* Every number in this document comes from the committed evidence files; none
  was fabricated or estimated.
