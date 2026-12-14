# Audit evidence index

| File | What it is |
|---|---|
| `round1/round1.meta.json`, `round1.attempt1.log`, `round1/sessions/` | Round-1 auditor invocation, transcript and exit status |
| `round2/round2.meta.json`, `round2.attempt1.log`, `round2/sessions/` | Round-2 (re-audit) invocation and transcript |
| `v16_5_collector_checkpoint.json` | Corrected checkpoint read of the live collector log |
| `v16_5_recovery_gap_correction.json` | Derived correction of the V16.4 missed-interval count (3 → 4) |
| `v16_5_full_suite.log` | Full suite in a **fresh** worktree: 7 failed, 1795 passed, 19 skipped |
| `v16_5_full_suite_cached.log` | Same suite after the host's runtime cache was restored: **1802 passed, 19 skipped, 0 failed** (before the round-3 test additions) |
| `v16_5_final_full_suite.log` | Round-3 run that was killed by host CPU starvation at 73 % (other tenants' Java/preview builds); kept as evidence, not as a result |
| `v16_5_final_full_suite2.log` | Round-3 run: 1 failed (a V15 test asserting the old funding-worker call text), 1809 passed |
| `v16_5_final_full_suite3.log` | 1810 passed, 19 skipped, 0 failed, 31 subtests (before the gated environment existed) |
| `v16_6_full_suite_gated.log` | **Final gated run, every environment gate on: 1829 passed, 0 skipped, 0 failed, 31 subtests.** Header states the tested SHA (`7acb5e0`), date, gates and command, with credentials redacted |
| `v16_6_soak.json` | 40 accounts × 10 rounds = 400 paper cycles: 0 errors, p50 66 ms, p95 131 ms, RSS +0.4 MB |
| `v16_6_endurance_recovery.json` | Integrated endurance/recovery E1–E5, all PASS |
| `load_test_v16_6.json` | 20 accounts × 12 pairs load probe: 0 scan errors, 0 write errors, p95 340 ms |
| `round4/` | Round-4 invocation, transcript and metadata (ACCEPT) |

`INDEPENDENT_MASTER_AUDIT.md` is the consolidated register: round 1 (document
head), round 2, round 3 and round 4 in one file. Each round is also preserved
verbatim in its own evidence directory.
| `v16_5_missing_cache_proof.log` | The seven tests that failed in the fresh worktree, passing with the cache present (and failing without it at `8dfdbbb`) |
| `../strategy/` | Strategy replay, C2, gold/oil and live-book evidence (see `STRATEGY_PERFORMANCE_FINAL_REPORT.md`) |

## Running the gated suite yourself

```
bash tools/run_gated_suite.sh
```

It creates the disposable MariaDB schemas on 127.0.0.1:3306 plus the
43367/43368 forwarders the gated tests assert (`tools/test_env_mariadb.sh`),
requires `node_modules` (playwright + tailwind, installed from `package.json`)
and the committed no-lookahead fixture, and writes a log whose header records
the tested SHA and every gate. Credentials are redacted; the generated MariaDB
password lives in `/tmp/ve-test-db.pass` (0600) and is never written to the
repository.

Two **untracked runtime caches** are required for a full green run and are
never committed (they hold live venue state): `data/funding_schedules.json`
(funding-cadence evidence used by the coverage tests) and
`data/instrument_metadata.json` (instrument metadata). A fresh worktree must
copy them from the deployment or regenerate them through the normal market-data
path, otherwise the seven documented coverage/finance tests fail — the
`v16_5_missing_cache_proof.log` pair shows exactly that difference.

## Why two full-suite logs (round-2 audit N6)

The first full-suite run was executed in a **fresh git worktree**. Seven tests
in `test_chatgpt_audit_v14.py`, `test_chatgpt_audit_v142.py`,
`test_deploy_preflight.py` and `test_funding_ledger.py` failed there because the
worktree lacked `data/funding_schedules.json`, an **untracked runtime cache**
that the V16.4 run happened to have. This is reproducible on the previous
commit: at `8dfdbbb` in a fresh worktree the same class of tests fails.

Proof: copy the host's runtime cache (`data/funding_schedules.json`,
`data/instrument_metadata.json` — untracked, never committed) into the
worktree and rerun the same files → **55 passed** (`v16_5_missing_cache_proof.log`).
The green full-suite log is the run with the cache present.

**Skip delta versus V16.4.** V16.4 reported 3 skips because the disposable
MariaDB schemas and the UI toolchain were enabled for that run. This run had no
`STAGING_DATABASE_URL`, `AUDIT_DEFECT_DB_URL`/`AUDIT_NATIVE_DB_URL`, `node`,
`playwright` or `tailwindcss`, so 16 additional environment-gated tests were
skipped (12 MariaDB, 3 UI, 1 canonical-sync toolchain). The three
`test_engine_no_lookahead.py` data-dependent skips are the same ones V16.4
reported. The two runs are therefore **not** directly comparable by count:
V16.4 = 1800 passed with the gates on; V16.5 = **1810 passed** (1800 − 16 gated
+ 26 new in `tests/test_v16_5_audit_remediation.py`) with the gates off. The
one failure in `v16_5_final_full_suite2.log` was `test_final_security_v15`'s
literal-text assertion `funding_worker(db=db)`, which the round-3 change to
`funding_worker(config=config, db=db)` invalidated; the test now asserts the
original intent (every call site binds the engine's own `db`) instead of the
exact string.
