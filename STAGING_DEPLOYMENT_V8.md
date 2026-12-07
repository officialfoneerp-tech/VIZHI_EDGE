# Staging deployment runbook — V10 (quiesced, WAL-safe, rollback rehearsed)

Status: **READY, awaiting owner approval.** Nothing here has been run against
the live staging services.

## 0. Identity and scope

| Item | Value |
|---|---|
| Branch | `release/v7-staging-candidate` |
| **Engine/dashboard code commit** | `3f9c9c1` (verified full hash recorded in evidence) |
| **Exact commit to deploy** | this commit — the one whose `git rev-parse HEAD` is recorded in `research/external_tech/evidence/deploy_v10.json`; it differs from `3f9c9c1` only by this identity update and adds no code |
| Rollback target | the commit **actually running**, captured at deploy time (`running-commit.txt`) |
| Services restarted | `vizhi-staging-engine`, `vizhi-staging-web` |
| **Never touched** | `vizhi-c2-paper` (independent paper engine) |
| Schema change | additive only (`paper_funding.venue`, `venue_account`, `exchange_event_id`; `user_settings.updated_at`) |

Both the engine and the dashboard load changed code, so **both** are restarted.
Stopping both is also what makes the backup consistent: they are the only
writers to the staging SQLite database.

## 1. Preflight (no service change)

```bash
cd /home/ubuntu/edge-release-v7
git fetch origin
git checkout --detach 3f9c9c1
test "$(git rev-parse HEAD)" = "3f9c9c1" && echo "commit verified"
git status --porcelain        # must be empty (node_modules is test-only)
```

Rehearse backup, migration and restore on copies, and validate this runbook's
required steps:

```bash
export STAMP=$(date -u +%Y%m%dT%H%M%SZ)
export BK=/home/ubuntu/edge-staging/backups/$STAMP
export STAGING_DB=/home/ubuntu/edge-staging/data/staging.db
mkdir -p "$BK"
git rev-parse HEAD > "$BK/release-commit.txt"     # immutable deploy identity
/home/ubuntu/edge/.venv/bin/python tools/deploy_preflight.py \
  --staging-db "$STAGING_DB" \
  --running-checkout /home/ubuntu/edge \
  --workdir /tmp/vizhi-preflight-$STAMP \
  --release-commit "$(git rev-parse HEAD)" \
  --runbook STAGING_DEPLOYMENT_V8.md \
  --old-code /home/ubuntu/edge \
  --out "$BK/preflight.json"
```
`ok: true` is required. It proves: backup integrity + quick_check + per-table
counts, additive migration on a backup copy, restore into a scratch DB, old
code reading the migrated copy, and every mandatory runbook step present.

## 2. Quiesce ALL staging database writers

The independent C2 service uses its own database and is **not** stopped.

```bash
sudo systemctl stop vizhi-staging-engine.service
sudo systemctl stop vizhi-staging-web.service
sleep 3
systemctl is-active vizhi-staging-engine.service vizhi-staging-web.service  # inactive
```

Verify nothing still holds the database (the preflight scans `/proc/*/fd`; the
live check must also return none):

```bash
/home/ubuntu/edge/.venv/bin/python - <<'PY'
import os, sys; sys.path.insert(0, '/home/ubuntu/edge-release-v7')
from tools.deploy_preflight import live_writers
w = live_writers(os.environ['STAGING_DB'])
print('writers:', w)
assert not w, 'a writer is still running: stop it before backup'
PY
```

## 3. WAL-safe, consistent backup

```bash
export STAMP BK   # already exported in §1; re-export if this is a new shell
# 3a. checkpoint so no committed page lives only in the WAL
sqlite3 "$STAGING_DB" 'PRAGMA journal_mode; PRAGMA wal_checkpoint(TRUNCATE);'
# 3b. consistent copy through the SQLite backup API (never cp a live WAL DB)
/home/ubuntu/edge/.venv/bin/python - <<'PY'
import os, sqlite3
src = sqlite3.connect(f"file:{os.environ['STAGING_DB']}?mode=ro", uri=True)
dst = sqlite3.connect(os.path.join(os.environ['BK'], 'staging.db'))
src.backup(dst); dst.close(); src.close()
PY
# 3c. verify the backup before trusting it
sqlite3 "$BK/staging.db" 'PRAGMA integrity_check; PRAGMA quick_check;'
```

`journal_mode` must report `wal` and the checkpoint must not report a busy
writer. The backup must have no companion `-wal`/`-shm` files (the backup API
produces a self-contained database):

```bash
ls "$BK"/staging.db*        # exactly staging.db, no -wal/-shm
test ! -e "$BK/staging.db-wal" && echo "backup is WAL-free"
```

Preserve state and secrets together, then seal the backup:

```bash
tar -C /home/ubuntu/edge-staging -czf "$BK/state.tgz" data staging.env
chmod 600 "$BK"/staging.db "$BK"/state.tgz
git -C /home/ubuntu/edge rev-parse HEAD > "$BK/running-commit.txt"
cp "$BK/running-commit.txt" "$BK/rollback-commit.txt"
sha256sum "$BK"/staging.db "$BK"/state.tgz > "$BK/SHA256SUMS"
sqlite3 "$BK/staging.db" "select count(*) from users; select count(*) from trades; select count(*) from paper_funding;" \
  > "$BK/row-counts.txt"
cat "$BK/row-counts.txt"
```
If MariaDB is configured, dump it here too (`mysqldump ... > "$BK/db.sql"`) and
include it in `SHA256SUMS`.

## 4. Deploy the exact commit and start both services

```bash
cd /home/ubuntu/edge
git fetch origin
git checkout --detach "$(cat "$BK/release-commit.txt")"
test "$(git rev-parse HEAD)" = "$(cat "$BK/release-commit.txt")"
sudo systemctl start vizhi-staging-engine.service
sudo systemctl start vizhi-staging-web.service
# vizhi-c2-paper.service is intentionally NOT restarted: keep it running
systemctl is-active vizhi-c2-paper.service
```

The engine applies the additive migration on start; a failure here is rollback
trigger #1.

## 5. Verify (within 10 minutes)

```bash
systemctl is-active vizhi-staging-engine.service vizhi-staging-web.service
/home/ubuntu/edge/.venv/bin/python tools/user_status_probe.py \
  --db sqlite:////home/ubuntu/edge-staging/data/staging.db --json /tmp/status.json
/home/ubuntu/edge/.venv/bin/python tools/funding_reconcile.py \
  --db sqlite:////home/ubuntu/edge-staging/data/staging.db --json /tmp/funding.json
# authenticated dashboard check
curl -s -c /tmp/cj -X POST "https://$PUBLIC_URL/login" \
  -d "email=$ADMIN_EMAIL&password=$DASHBOARD_PASSWORD" >/dev/null
curl -s -b /tmp/cj "https://$PUBLIC_URL/api/runtime_status" | head -c 400; echo
```
Pass: both services active; heartbeat < 180 s; `user_status:<uid>` for every
enabled account; funding ledger `ok: true` with **coverage complete** for
pairs that have authoritative evidence, and `coverage: unresolved` explicitly
reported (never silently PASS) for pairs without it; no new CL/USDT errors;
row counts unchanged except expected growth.

## 6. Rollback rehearsal (before §4, on copies only)

```bash
/home/ubuntu/edge/.venv/bin/python - <<'PY'
import os, shutil, sqlite3
bk = os.path.join(os.environ['BK'], 'staging.db')
scratch = '/tmp/vizhi-rollback-rehearsal.db'
shutil.copy2(bk, scratch)
assert sqlite3.connect(scratch).execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
print('restore rehearsal ok:', scratch)
PY
```
The preflight in §1 already ran the old commit against the migrated copy; that
is the executable proof that rollback does not require a schema downgrade.

## 7. Automatic rollback triggers (any one)

1. Engine or dashboard fails to start / restart-loops.
2. Heartbeat older than 180 s on two consecutive checks.
3. Migration error, or a new traceback absent before the change.
4. Any funding reconciliation ownership/duplicate/sign/missing violation that
   is not a known first-settlement gap.
5. Coverage silently reported as complete for a pair with no evidence.
6. Dashboard `/api/runtime_status` returns 5xx or omits the customer block.
7. Row counts differ from `row-counts.txt` beyond expected new rows.

## 8. Executable rollback

Restoring the database requires quiescing writers first; a code-only rollback
does not touch data and is preferred.

```bash
# 8a. code rollback (no data change)
sudo systemctl stop vizhi-staging-engine.service
sudo systemctl stop vizhi-staging-web.service
git -C /home/ubuntu/edge checkout --detach "$(cat "$BK/running-commit.txt")"
sudo systemctl restart vizhi-staging-engine.service
sudo systemctl restart vizhi-staging-web.service
# vizhi-c2-paper stays running

# 8b. data restore ONLY if the additive migration itself must be undone
sudo systemctl stop vizhi-staging-engine.service
sudo systemctl stop vizhi-staging-web.service
# remove the -wal and -shm of the live DB before replacing it
rm -f /home/ubuntu/edge-staging/data/staging.db-wal \
      /home/ubuntu/edge-staging/data/staging.db-shm
cp "$BK/staging.db" /home/ubuntu/edge-staging/data/staging.db
sqlite3 /home/ubuntu/edge-staging/data/staging.db 'PRAGMA integrity_check;'
sudo systemctl start vizhi-staging-engine.service
sudo systemctl start vizhi-staging-web.service
```
Post-rollback: both services active, one clean cycle, row counts equal
`row-counts.txt`, heartbeat fresh, and `vizhi-c2-paper` still active.

## 9. Owner approval

Approval covers: deploying this exact hash, stopping and restarting **both**
staging services, the additive migration, and leaving `vizhi-c2-paper`
untouched.
