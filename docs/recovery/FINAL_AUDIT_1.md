# FINAL AUDIT 1 — release / software integrity

Auditor: independent release audit pass (not the strategy audit)
Date: 2026-12-04 · Branch `recovery/production-v2` · packaged commit (`git log -1`)
Production services, DB and credentials were not touched.

## Scope
Does the repository that is about to be packaged actually build, test, contain
no secrets, and differ from the base only in reviewed ways? Strategy edge is
out of scope here and is audited separately in `FINAL_AUDIT_2.md`.

## Checks and results
| # | Check | Command | Result |
|---|---|---|---|
| 1 | Branch / clean tree | `git branch --show-current`, `git status --short` | `recovery/production-v2`; only untracked release `dist/` |
| 2 | Unintended changes | `git diff --stat 2f95934..HEAD` | Every file is recovery work (code, tests, tools, docs, screenshots, JSON); `git diff --stat` (working tree) empty |
| 3 | Complete regression suite | `PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q -p no:cacheprovider -rs` | **1086 passed, 0 skipped, 0 failed, 31 subtests** (155 s; initial baseline, current count below) |
| 4 | Skips investigated | skipped-test inventory | Only 2 MariaDB staging tests, skipped **by condition** when `STAGING_DATABASE_URL` is unset. With a real MariaDB 10.11 staging URL they pass (2/2). No unconditional skip remains. |
| 5 | Compile | `python -m compileall -q . -x '(.venv\|node_modules\|dist\|.git)'` | clean |
| 6 | Static undefined names | `pyflakes main.py core tests tools database dashboard` | no undefined names; test-harness duplicate key and unused import found and removed |
| 7 | Security static analysis | `bandit -q -r core main.py dashboard database tools` | **0 HIGH**; 19 MEDIUM reviewed: 13 B608 are constant SQL fragments with bound values in `db_handler`, 5 B108 are temp dirs in dev tools, 1 B113 is a false positive (the Telegram GET does pass a timeout) |
| 8 | Tracked secrets | `git ls-files` + key/token literal grep | No tracked `.env`, `.pem`, `.key` or real credential literal; `.env` and `*.key` are git-ignored |
| 9 | Release archive | `git archive HEAD`, SHA-256, `tar tzf` scan | `dist/vizhi-edge-recovery-<commit>.tar.gz`, 7.3 MB; no `.env`, key, database, venv or node_modules inside; only `.env.example` placeholder |
| 10 | Nginx/deploy tests | `pytest tests/test_server_workflow.py` | 25 passed; non-root simulation uses passwordless sudo or skips with a named reason, never binds production :80 |
| 11 | UI/browser tests | `pytest tests/test_ui_layout.py tests/test_canonical_sync.py` | 27 passed; Node resolves the repo's own `node_modules` |
| 12 | MariaDB staging | `STAGING_DATABASE_URL=... pytest tests/test_mariadb_staging.py` | 2 passed, real `mysqldump`/restore round trip |

## Findings
- **Blocking software defects: none.**
- Every previously skipped test is either now executed or skipped only for a
  named missing external resource.
- The 8 authenticated exchange checks and a real VPS install remain
  **BLOCKED** by absent testnet credentials/SSH; they are not claimed as pass.
- Pixel-level visual review remains **BLOCKED** by the vision API 403; DOM and
  image-statistics checks found no blank/clipped screenshot.

## Verdict
**Software release candidate: PASS.** The repository is buildable, the suite is
green, the archive is clean, and the diff is reviewed. This audit does not
approve live trading; see `FINAL_AUDIT_2.md`.

`UNINTENDED CHANGES = 0` (working-tree diff empty; base→HEAD diff is recovery
work only).

## Addendum — second pass, 2026-12-04 (release-candidate re-audit)
Re-ran the full suite after the lifecycle/runtime/portfolio work:
**1132 passed / 0 skipped / 0 failed / 31 subtests** with
`STAGING_DATABASE_URL`. Code review of the new surfaces found and fixed:
- `main.py` heartbeat block read `uid` outside the per-account loop → moved
  inside; regression covered by the engine-loop tests.
- `tools/holdout_eval.py` crashed when a holdout consumed every trade → fixed
  and covered by `tests/test_holdout_eval.py`.
- A runtime-status test promoted the shared lifecycle registry and left user
  settings changed → tests now restore both in `finally`.
- No production action, no secrets, no live order. Verdict unchanged:
  **software release PASS with documented PARTIAL/BLOCKED; live strategy NOT
  approved.**
