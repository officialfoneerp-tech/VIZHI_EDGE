# Staging deployment procedure — final candidate

Status: **READY, awaiting owner approval.** Nothing below has been executed
against the running services.

## 1. Exact release identity

| Item | Value |
|---|---|
| Branch | `release/v7-staging-candidate` |
| **Code commit to deploy** | **`6823df09e30cabf1cf0b6ef6464526c9e3e01c1a`** (immutable; verified) |
| Research evidence tip | `eeff660` + docs commit (see `FINAL_V7_ACCEPTANCE.md`) |
| Rollback target | the commit **currently running**, captured at deploy time (§3) — not a guessed hash |
| Runtime | Python source checkout, no build step. `node_modules` is test-only |

Verify before touching anything:

```bash
cd /home/ubuntu/edge-release-v7
git fetch origin && git checkout --detach 6823df0
test "$(git rev-parse HEAD)" = "6823df09e30cabf1cf0b6ef6464526c9e3e01c1a"
git status --porcelain                            # must be empty
```

## 2. Preflight

1. `systemctl is-active vizhi-staging-engine vizhi-staging-web vizhi-c2-paper`
   — all active. **The C2 paper service is never restarted by this procedure.**
2. Free disk ≥ 2 GB; free memory ≥ 1 GB.
3. The test suite passes on the release tree:
   ```bash
   PYTHONPATH=.:tests /home/ubuntu/edge/.venv/bin/python -m pytest \
     tests/test_eval_counter_v8.py tests/test_funding_ledger.py \
     tests/test_market_validation.py tests/test_user_status.py \
     tests/test_gold_oil.py tests/test_runtime_status.py \
     tests/test_exchange_venue_isolation.py tests/test_paper_book_isolation.py -q
   ```
4. Record the running commit and the state of both services:
   ```bash
   RUNNING=$(git -C /home/ubuntu/edge rev-parse HEAD); echo "$RUNNING" > /tmp/vizhi-predeploy-running
   systemctl show -p ActiveEnterTimestamp vizhi-staging-engine vizhi-staging-web
   ```

## 3. Backup (consistent DB + state + exact rollback target)

```bash
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BK=/home/ubuntu/edge-staging/backups/$STAMP
mkdir -p "$BK"
# 1. SQLite database, WAL-safe consistent copy
/home/ubuntu/edge/.venv/bin/python - <<'PY'
import sqlite3
src = sqlite3.connect('file:/home/ubuntu/edge-staging/data/staging.db?mode=ro', uri=True)
dst = sqlite3.connect(f'/home/ubuntu/edge-staging/backups/{__import__("os").environ["STAMP"]}/staging.db')
src.backup(dst); dst.close(); src.close()
PY
# 2. engine state dir + env file (not world-readable)
tar -C /home/ubuntu/edge-staging -czf "$BK/state.tgz" data staging.env
chmod 600 "$BK"/*
# 3. verify the backup before trusting it
sqlite3 "$BK/staging.db" 'PRAGMA integrity_check; select count(*) from users; select count(*) from trades;'
# 4. MariaDB, if STAGING_DATABASE_URL is set (verified procedure)
[ -n "$STAGING_DATABASE_URL" ] && mysqldump ... > "$BK/db.sql"
# 5. immutable rollback target
git -C /home/ubuntu/edge rev-parse HEAD > "$BK/running-commit.txt"
sha256sum "$BK"/staging.db "$BK"/state.tgz > "$BK/SHA256SUMS"
```
Do not proceed unless `integrity_check` returns `ok` and the row counts match
the live values.

## 4. Migration safety (additive, verified)

The only schema change is three nullable columns on `paper_funding`
(`venue`, `venue_account`, `exchange_event_id`) and `user_settings.updated_at`
— all added by the existing idempotent `_migrate()` at engine start. Verified on
a disposable MariaDB that old code (`73bf9d3`) reads the migrated schema and
that backup/restore round-trips (`research/external_tech/evidence/
db_migration_backup_restore_v8.json`). No destructive statement is run.

Optional dry run against the backup copy (never the live file):

```bash
cp "$BK/staging.db" /tmp/vizhi-migrate-check.db
DATABASE_URL=sqlite:////tmp/vizhi-migrate-check.db \
  /home/ubuntu/edge/.venv/bin/python -c "from database.db_handler import DBHandler; DBHandler('sqlite:////tmp/vizhi-migrate-check.db')"
sqlite3 /tmp/vizhi-migrate-check.db 'PRAGMA table_info(paper_funding);'
```

## 5. Activate both code paths

The engine and the dashboard are **separate processes** and both load changed
code (`main.py`, `core/*` for the engine; `dashboard/app.py` for the web app).

```bash
# point the shared checkout at the exact verified commit
cd /home/ubuntu/edge && git fetch origin && git checkout --detach 6823df0
cd /home/ubuntu/edge-staging
sudo systemctl restart vizhi-staging-engine.service
sudo systemctl restart vizhi-staging-web.service
# C2 is independent: DO NOT touch vizhi-c2-paper.service
```

## 6. Authenticated health verification (within 5 minutes)

```bash
systemctl is-active vizhi-staging-engine.service vizhi-staging-web.service
# 1. engine heartbeat is fresh and the unsupported-symbol guard is live
/home/ubuntu/edge/.venv/bin/python - <<'PY'
from database.db_handler import DBHandler
db = DBHandler('sqlite:////home/ubuntu/edge-staging/data/staging.db')
print('heartbeat:', db.get_meta('last_heartbeat'))
print('market_validation:', db.get_meta('market_validation'))
print('status:', [k for k in ['user_status:%d' % i for i in (1,2,3)]
                  if db.get_meta(k)])
PY
# 2. no new unsupported-symbol errors after the start timestamp
START=$(systemctl show -p ActiveEnterTimestamp --value vizhi-staging-engine.service)
grep "CL/USDT: BadSymbol" /home/ubuntu/edge-staging/logs/bot.log | tail -1
# 3. read-only per-customer probe
/home/ubuntu/edge/.venv/bin/python tools/user_status_probe.py \
  --db sqlite:////home/ubuntu/edge-staging/data/staging.db --json /tmp/status.json
/home/ubuntu/edge/.venv/bin/python tools/funding_reconcile.py \
  --db sqlite:////home/ubuntu/edge-staging/data/staging.db --json /tmp/funding.json
# 4. dashboard requires an authenticated session; log in with the operator
#    account and call the API (no secret is printed):
curl -s -c /tmp/cj -X POST https://$PUBLIC_URL/login -d "email=$ADMIN_EMAIL&password=$DASHBOARD_PASSWORD" >/dev/null
curl -s -b /tmp/cj https://$PUBLIC_URL/api/runtime_status | \
  /home/ubuntu/edge/.venv/bin/python -c "import json,sys; d=json.load(sys.stdin); print(d['state'], d.get('customer',{}).get('status_age_s'))"
```
Pass criteria: engine + web active; heartbeat age < 180 s; `market_validation`
present with `skipped_requests` > 0 and no new CL/USDT error; `user_status:<uid>`
for every enabled account with fresh age; funding reconcile `ok: true` (or only
a known first-settlement gap); dashboard shows the customer block.

## 7. Automatic rollback criteria (any one)

1. Engine or web fails to start / restart-loops within 5 minutes.
2. Engine heartbeat older than 180 s on two consecutive checks.
3. A traceback or order/settlement error appears that was absent before.
4. `market_validation` missing or new unsupported-symbol requests after start.
5. `user_status` missing for an enabled account after two full cycles.
6. Funding reconciliation reports any ownership/duplicate/sign/missing violation
   (other than a known first-settlement gap).
7. Dashboard `/api/runtime_status` returns 5xx or omits the customer block.

## 8. Executable rollback (target < 5 minutes)

```bash
RUNNING=$(cat /home/ubuntu/edge-staging/backups/$STAMP/running-commit.txt)
cd /home/ubuntu/edge && git fetch origin && git checkout --detach "$RUNNING"
sudo systemctl restart vizhi-staging-engine.service
sudo systemctl restart vizhi-staging-web.service
# DO NOT restart vizhi-c2-paper.service
```
Restore the database **only** if the additive migration itself must be undone
(it is not required for code rollback; old code reads the new schema):

```bash
cp /home/ubuntu/edge-staging/backups/$STAMP/staging.db \
   /home/ubuntu/edge-staging/data/staging.db
```
Post-rollback verification: both services active, one full engine cycle without
a new error, user/trade/funding row counts equal to the pre-deploy snapshot,
and the engine heartbeat fresh.

## 9. Owner approval

Deployment requires explicit approval for:
* deploying `6823df0`,
* restarting **two** services (`vizhi-staging-engine`, `vizhi-staging-web`),
* the additive schema migration applied on first start,
* leaving `vizhi-c2-paper` untouched.
