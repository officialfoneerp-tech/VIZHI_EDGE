# Audit evidence index

| File | What it is |
|---|---|
| `round1/round1.meta.json`, `round1.attempt1.log`, `round1/sessions/` | Round-1 auditor invocation, transcript and exit status |
| `round2/round2.meta.json`, `round2.attempt1.log`, `round2/sessions/` | Round-2 (re-audit) invocation and transcript |
| `v16_5_collector_checkpoint.json` | Corrected checkpoint read of the live collector log |
| `v16_5_recovery_gap_correction.json` | Derived correction of the V16.4 missed-interval count (3 → 4) |
| `v16_5_full_suite.log` | Full suite in a **fresh** worktree: 7 failed, 1795 passed, 19 skipped |
| `v16_5_full_suite_cached.log` | Same suite after the host's runtime cache was restored: **1802 passed, 19 skipped, 0 failed** |
| `v16_5_missing_cache_proof.log` | The seven tests that failed in the fresh worktree, passing with the cache present (and failing without it at `8dfdbbb`) |
| `../strategy/` | Strategy replay, C2, gold/oil and live-book evidence (see `STRATEGY_PERFORMANCE_FINAL_REPORT.md`) |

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
V16.4 = 1800 passed with the gates on; V16.5 = 1802 passed (1800 − 16 gated +
18 new) with the gates off.
