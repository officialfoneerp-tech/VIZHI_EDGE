---
name: vizhi-release-verification
description: Verify a VIZHI EDGE release candidate end to end: full tests, migrations, UI audit, load test, security and dependency scans, package hash and unintended-change proof. Use before any release, merge or deploy decision.
---

# VIZHI release verification

Read `docs/recovery/RELEASE_CHECKLIST.md`, `FINAL_REPORT.md` and
`SECURITY_AUDIT.md`. Preserve `/home/ubuntu/edge` unless the task says deploy.

## Required checks
1. `git status --short` — no uncommitted surprise files; keep `.env`, `dist/`
   and raw data out of commits.
2. Full suite with the isolated staging URL supplied by the owner/session:
   `STAGING_DATABASE_URL=... PYTHONPATH=.:tests .venv/bin/python -m pytest -q`.
   Count passed/skipped/failed. A skip without a named reason fails the release.
3. `python -m compileall -q main.py core database dashboard tools`.
4. `bandit -r core database dashboard main.py -ll` — no HIGH. Review MEDIUM.
5. `osv-scanner scan --lockfile requirements.lock` (or project OSV command) —
   0 advisories for pinned packages.
6. `tools/ui_audit.py` — all pages, 0 layout problems. The pixel-level pass is
   still human/vision-BLOCKED if no vision API is available; do not fake it.
7. `tools/load_test.py` — measured account ceiling, 0 errors and 0 failed
   writes; do not extrapolate beyond measured capacity.
8. `tests/test_mariadb_staging.py` only against the isolated staging DB.
9. Backup/restore drill: dump, restore, verify row counts and hashes.
10. Package: `tar` excluding `.env`, keys, DBs, `.venv`, `node_modules`,
    `dist/`; record SHA-256. Prove `git diff --stat` contains only reviewed
    files, then state `UNINTENDED CHANGES = 0` or `FAIL`.

## Stop rules
Never force-push, merge to `main`, deploy to production, rotate production
credentials, or enable live trading without explicit owner approval. If a
credential appears in docs, redact it and rotate the live credential
separately. Report BLOCKED items plainly instead of claiming a pass.
