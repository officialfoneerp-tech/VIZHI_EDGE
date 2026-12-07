# Staging deployment procedure — V8

Status: **READY, awaiting owner approval.** Nothing here has been executed
against the running staging services.

## 1. Release identity

| Item | Value |
|---|---|
| Branch | `release/v7-staging-candidate` |
| Code commit | `TBD_RELEASE_CODE` |
| Research-branch mirror | `TBD_RESEARCH_TIP` |
| Base (rollback) | `73bf9d3` (V6, verified readable with the new schema) |
| Artefact | source checkout; no build step for Python. UI tests need `node_modules` only on the test host, not at runtime |

## 2. Preflight (on the deployment host, staging worktree)

```bash
cd /home/ubuntu/edge-release-v7
git fetch origin && git checkout release/v7-staging-candidate
git rev-parse HEAD                      # must equal the code commit above
PYTHONPATH=.:tests /home/ubuntu/edge/.venv/bin/python -m pytest \
  tests/test_market_validation.py tests/test_user_status.py \
  tests/test_funding_ledger.py tests/test_gold_oil.py \
  tests/test_runtime_status.py tests/test_exchange_venue_isolation.py \
  tests/test_paper_book_isolation.py -q          # expect all passed
/usr/bin/time -v true                   # host sanity only
```
Additional preflight:
1. `systemctl is-active vizhi-c2-paper vizhi-staging-engine vizhi-staging-web`
   (all must be active before touching anything).
2. Free disk ≥ 2 GB and memory ≥ 1 GB for the backup + engine restart.
3. Backup the staging DB **and** the engine state dir (see §3).
4. Confirm `config.yaml` is unchanged from the running version
   (`git diff <running-commit> -- config.yaml` empty).

## 3. Backup (mandatory, do this first)

```bash
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
# SQLite staging DB (safe copy with WAL)
/home/ubuntu/edge/.venv/bin/python - <<'PY'
import sqlite3, os
src = sqlite3.connect('file:/home/ubuntu/edge-staging/data/staging.db?mode=ro', uri=True)
dst = sqlite3.connect(f'/home/ubuntu/edge-staging/backups/staging-{os.environ.get("STAMP","manual")}.db')
src.backup(dst); dst.close(); src.close()
PY
cp -a /home/ubuntu/edge-staging/data /home/ubuntu/edge-staging/backups/data-$STAMP
mysqldump ...   # only if STAGING_DATABASE_URL is MariaDB (verified procedure in
                # research/external_tech/evidence/db_migration_backup_restore_v8.json)
```
Keep the backup until the post-deploy health window (30 min) has passed.

## 4. Deploy

```bash
sudo systemctl stop vizhi-staging-engine.service
# point the staging worktree at the release commit (working tree only)
cd /home/ubuntu/edge && git fetch origin && git checkout release/v7-staging-candidate
sudo systemctl start vizhi-staging-engine.service
```
Notes:
* The engine runs `main.py` from `/home/ubuntu/edge` with cwd
  `/home/ubuntu/edge-staging`; it must be started from that directory.
* First start applies nullable schema columns (`paper_funding.venue`,
  `venue_account`, `exchange_event_id`) and `user_settings.updated_at` — all
  additive; the old binary still reads the schema (verified).
* Do **not** restart `vizhi-c2-paper` or the web service for this change; the
  dashboard reads the new `user_status:*` keys from the same DB and works with
  either engine version.

## 5. Health verification (within 5 minutes of start)

```bash
systemctl is-active vizhi-staging-engine.service
journalctl -u vizhi-staging-engine --since "-5 min" | grep -E "ERROR|Traceback"
grep -c "CL/USDT: BadSymbol" /home/ubuntu/edge-staging/logs/bot.log   # must not grow
/home/ubuntu/edge/.venv/bin/python tools/user_status_probe.py \
  --db sqlite:////home/ubuntu/edge-staging/data/staging.db --json /tmp/status.json
/home/ubuntu/edge/.venv/bin/python tools/funding_reconcile.py \
  --db sqlite:////home/ubuntu/edge-staging/data/staging.db --json /tmp/funding.json
```
Acceptance for the deploy:
* engine active, one heartbeat per minute, `last_heartbeat` age < 180 s;
* `bot_state.market_validation` exists and its `unsupported` list contains the
  venue-prefixed CL/USDT entry, `skipped_requests` grows instead of errors;
* `user_status:<uid>` exists for every enabled account, with
  `evaluated_markets` ≤ `downloaded_markets` and non-null heartbeat;
* no new `CL/USDT: BadSymbol` line appears after the start timestamp;
* `funding_reconcile` reports `ok: true` (or lists only a known open-position
  gap with its first settlement timestamp);
* dashboard `/api/runtime_status` for a customer includes a `customer` block
  with a fresh `status_age_s`.

## 6. Automatic rollback criteria (any one triggers rollback)

1. Engine fails to start or exits within 5 minutes (systemd restart loop).
2. Heartbeat absent or older than 180 s for two consecutive checks (2 min).
3. Any trade/order state error in the log (`Traceback`, `settlement`,
   `create_order` failure) not present before the deploy.
4. `market_validation` missing or still requesting an unsupported symbol
   (CL/USDT errors continue after start).
5. `user_status` missing for an enabled account after two full cycles (≈2 min).
6. Funding reconciliation reports an ownership/duplicate/sign mismatch.
7. Dashboard reports a customer as running while its status document is stale
   or missing.

## 7. Rollback (target < 3 minutes)

```bash
sudo systemctl stop vizhi-staging-engine.service
cd /home/ubuntu/edge && git checkout 73bf9d3        # verified rollback target
# only if the schema/data rollback is needed (it is not for this additive change):
cp /home/ubuntu/edge-staging/backups/staging-$STAMP.db data/staging.db
sudo systemctl start vizhi-staging-engine.service
```
Post-rollback checks: engine active, heartbeat fresh, one full cycle without a
new error, and the pre-deploy trade/funding row counts are unchanged.

## 8. Owner approval gate

Deployment requires explicit owner approval for:
* the release commit above,
* stopping/starting `vizhi-staging-engine` (single brief restart),
* accepting that the running process will publish per-customer status and
  skip unsupported venue symbols from then on.

Until approval: the running engine keeps its pre-V8 behaviour; the fixes are
verified only in the test environment.
