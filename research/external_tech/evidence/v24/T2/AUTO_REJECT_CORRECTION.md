# V24-T2 auto-reject correction (runner cache-file defect, not a research rejection)

- UTC: 2026-12-21T16:48Z
- What happened: during independent GLM 5.3 Flash pre-registration review, the
  reviewer ran Python against the repo copy in the isolated sandbox, creating
  `__pycache__/*.pyc` files under `core/` and `tools/`. The runner's change
  detector treated those bytecode caches as forbidden source modifications
  and auto-rejected T2 before copying/validating the review file (commit
  `7475fd7` on `research/v24-t2`; ledger note `d3b90e8`). No pre-registration
  commit, data fetch or result existed; the review output was lost with the
  cleaned sandbox.
- Correction: `_hash_tree` and `copy_back_changes` now ignore
  `__pycache__`/`.pytest_cache`/`.mypy_cache`/`.ruff_cache` and `*.pyc`/`*.pyo`;
  regression test added. The erroneous auto-reject is withdrawn and T2 resumes
  at a fresh pre-registration review. No rule, gate, pair set or acceptance
  criterion was changed; no strategy/config/risk/paper-state/service touched.
