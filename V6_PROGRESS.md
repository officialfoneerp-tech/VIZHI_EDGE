# V6 PROGRESS

Date: 2026-12-06 · Branch `recovery/production-v2`

| Milestone | Status | Evidence |
|---|---|---|
| Recovery/baseline audit | DONE | branch clean; 78543da; paper runner alive |
| Process-local rate limiter replaced | DONE | `rate_limit_counters` atomic DB counters; 5 tests |
| MariaDB rate-limit parity | DONE | MariaDB syntax bug found/fixed; staging test 3 passed |
| Disposable audit schema | DONE | 40/40 independent cases pass on port 43367 |
| Public exchange qualification | DONE | `exchange_qualification_v6.json`; independent hashes |
| V6 performance | DONE | 100/250 accounts; 28.18 s at 250; 0 errors |
| Backup/restore recheck | DONE | 11 staging/restore tests |
| Security scans | DONE | bandit 0 HIGH; pip check clean; pip-audit 0 |
| Branch review v4/research | DONE | documented unmerged fixes/blockers |
| Final regression | DONE | 1392 passed / 0 skipped / 0 failed / 31 subtests |
| External testnet/pen-test/deploy | BLOCKED | no keys/host/authorization |
