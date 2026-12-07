# Staging release candidate v7

Base: `73bf9d3` (V6). This branch carries **production-relevant fixes only**.

## Included

| File | Why |
|---|---|
| `core/market_validation.py` | shared venue/symbol guard (unsupported vs temporary) |
| `core/gold_oil.py` | uses the shared guard; no unsupported fetch, no venue fallback |
| `main.py` | guard in the market-data path + per-customer status publication |
| `core/user_status.py` | per-user heartbeat/status and independent start/stop check |
| `database/models.py`, `database/db_handler.py` | funding provenance columns, reconciliation, `updated_at` in settings |
| `tools/funding_reconcile.py` | read-only funding reconciliation |
| `tools/user_status_probe.py` | read-only per-customer status/start-stop probe |
| `tests/test_market_validation.py`, `test_user_status.py`, `test_funding_ledger.py`, `test_gold_oil.py` | coverage for the above |

## Removed from this branch

The research engines and their evidence are not present: 74 paths were deleted
in `3d30ea8` (MTM/bootstrap/regime/meta-label/feature/trial tools, their tests
and `research/external_tech/`). No product module imports them.

## Excluded (research, stays on `research/external-tech`)

`tools/portfolio_mtm.py`, `portfolio_bootstrap.py`, `regime_mc.py`,
`mtm_oracle.py`, `meta_label.py`, `edge_monitor.py`, `c2_paper_audit.py`,
crypto/depth/sentiment feature tools, trial statistics, and all research
evidence/reports. Nothing in this branch imports them.

## Deploy notes

* No schema migration is destructive: new columns are nullable and added by
  the existing `_migrate()` on start.
* Restart required for the running engine to pick up the guard/status code.
  **Not performed here.**
* Rollback: `git revert` the merge or check out `73bf9d3`; no data migration
  to undo.

## V8 additions (final acceptance)

* Market validation keys on (venue, account, instrument type, symbol); a
  failed venue lookup is *indeterminate* (may retry) and a timeout never
  blacklists a symbol.
* Per-customer status distinguishes **evaluated** from **downloaded** markets
  (engine-read symbols vs dataset size) and the dashboard exposes both.
* Funding reconciliation detects MISSING settlements (8h grid inside each
  position's life), account-provenance and signed-amount mismatches, duplicate
  event ids, and passes delayed/restart/conflict tests.
* UI/build tests run in an isolated tooling env (node 24, tailwindcss 3.4,
  playwright chromium); all three previously skipped tests pass.
* Schema migration, mysqldump backup/restore and old-code rollback verified on
  a disposable MariaDB.

## Verification

`PYTHONPATH=.:tests pytest tests/test_market_validation.py
tests/test_user_status.py tests/test_funding_ledger.py tests/test_gold_oil.py
tests/test_runtime_status.py tests/test_exchange_venue_isolation.py -q`
→ **56 passed**. `import main` OK.
