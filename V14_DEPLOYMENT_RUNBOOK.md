# V14 deployment and rollback runbook (staging)

**Deployment is NOT authorized by this document.** It is the procedure an
owner-approved deployment follows. Nothing here may be executed against
production, and `vizhi-c2-paper` is never stopped or restarted.

Scope: `vizhi-staging-engine`, `vizhi-staging-web`, the new
`vizhi-stability-monitor` unit and its check timer. C2, the demo probes, nginx
and the database server are out of scope and are protected by
`ops/service_guard.py`.

## 0. Preconditions

| # | Check | Command | Pass looks like |
|---|---|---|---|
| P1 | Release commit is the tested one | `git -C /home/ubuntu/edge-v14 rev-parse HEAD` | matches `V14_FINAL_ACCEPTANCE.md` |
| P2 | Clean release tree | `git -C /home/ubuntu/edge-v14 status --short` | empty |
| P3 | Full suite green on the release commit | `PYTHONPATH=.:tests pytest tests -q` | 0 failed (see acceptance doc) |
| P4 | C2 is healthy and untouched | `systemctl show vizhi-c2-paper -p NRestarts,ActiveState,MainPID` | `active`, `NRestarts` unchanged |
| P5 | Seven-day collector still running | `pgrep -af paper_report_collector` | one process, same PID as before |
| P6 | Staging DB quiesced before any copy | engine/web stopped (step 2) | no writers |

## 1. Preflight (read-only, on a COPY)

```bash
export STAMP=$(date -u +%Y%m%dT%H%M%SZ)
export BK=/home/ubuntu/edge-staging/backups/$STAMP
export STAGING_DB=/home/ubuntu/edge-staging/data/staging.db
mkdir -p "$BK"
# Copy with SQLite's own backup API, never `cp` on a live WAL database.
python3 - <<'PY'
import sqlite3, os
src = sqlite3.connect(f"file:{os.environ['STAGING_DB']}?mode=ro", uri=True)
dst = sqlite3.connect(os.path.join(os.environ['BK'], 'staging.db'))
src.backup(dst)          # src.backup(dst) is WAL-safe and consistent
dst.close(); src.close()
con = sqlite3.connect(os.path.join(os.environ['BK'], 'staging.db'))
assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'   # integrity_check
con.close()
PY
sha256sum "$BK/staging.db" > "$BK/staging.db.sha256"
/home/ubuntu/edge-v14/.venv/bin/python tools/deploy_preflight.py \
  --staging-db "$BK/staging.db" --workdir "$BK/preflight" \
  --release-commit "$(git -C /home/ubuntu/edge-v14 rev-parse HEAD)" \
  --running-checkout /home/ubuntu/edge \
  --runbook /home/ubuntu/edge-v14/V14_DEPLOYMENT_RUNBOOK.md \
  --out "$BK/preflight.json"
```

`ok: true` requires: no live writers, backup integrity, counts match, the
migration and restore on throwaway copies succeed, funding coverage resolves
every active perpetual, and this runbook contains every required step.

**V14-specific expectation:** `funding_coverage.unresolved` is empty. Before
V14 it contained `BAS/USDT` (the H2 defect). A non-empty list means the
deployment must stop.

## 2. Quiesce only the two staging units

```bash
sudo -n systemctl stop vizhi-staging-engine
sudo -n systemctl stop vizhi-staging-web
# Make sure C2 is still running and was not touched:
systemctl is-active vizhi-c2-paper        # must print: active
```

## 3. Seal the database (WAL checkpoint only; the engine is stopped)

```bash
python3 - <<'PY'
import sqlite3, os
con = sqlite3.connect(os.environ['STAGING_DB'])
con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
con.close()
PY
ls -l "$STAGING_DB" "$STAGING_DB"-wal 2>/dev/null || true
```

Do **not** remove the -wal and -shm by hand while any process has the database
open; the checkpoint above (`PRAGMA wal_checkpoint(TRUNCATE)`; the engine's own
startup uses `PRAGMA journal_mode=WAL`) already truncates the WAL and the
engine recreates the sidecars on start. If the WAL is still present and no process holds the
file (`lsof "$STAGING_DB"` is empty), remove the -wal and -shm only after the
verified backup exists — the backup is the recovery path, not the sidecar.

## 4. Backup (state, database, checksums)

```bash
tar -C /home/ubuntu/edge-staging -czf "$BK/state-$STAMP.tgz" \
    config.yaml staging.env data/session.key database 2>/dev/null || true
cp "$STAGING_DB" "$BK/staging.db.sealed"
sha256sum "$BK/staging.db.sealed" >> "$BK/staging.db.sha256"
cat "$BK/staging.db.sha256"
# Record what is running NOW, before it changes. This file is the rollback target.
git -C /home/ubuntu/edge rev-parse HEAD > "$BK/running-commit.txt"
git -C /home/ubuntu/edge rev-parse HEAD > /path/to/rollback/running-commit.txt
```

## 5. Deploy the release commit

```bash
git -C /home/ubuntu/edge fetch --all --tags
# Deploy the exact tested commit. Equivalent to `git checkout --detach <sha>`
# inside the release checkout; never a branch and never a merge.
git -C /home/ubuntu/edge checkout --detach "$(cat /path/to/release-commit.txt)"
# schema: DBHandler runs create_all + the additive column migrations on start.
# The only new object is the empty `funding_coverage` table (no row is altered).
sudo -n systemctl restart vizhi-staging-engine
sudo -n systemctl restart vizhi-staging-web
```

## 6. Verify the runtime

```bash
/home/ubuntu/edge-v14/.venv/bin/python tools/staging_verify.py \
  --db "$STAGING_DB" --since "10 minutes ago" --out "$BK/runtime.json"
```

Required: `ok: true`, `paper_only.ok`, `funding_ledger.ok`, and a fresh
heartbeat. Then confirm the first funding settlements appear:

```bash
sqlite3 "$STAGING_DB" \
  "select user_id, strategy, count(*), round(sum(amount),8) from paper_funding group by 1,2;"
sqlite3 "$STAGING_DB" \
  "select user_id, strategy, pair, status, expected_settlements, booked_settlements from funding_coverage;"
```

A book with `status` other than `complete`/`not_applicable` is reported, not
ignored: it means the venue has no settlement evidence for that pair and its
funding is **unverified**.

## 7. Enable the monitor (new in V14)

```bash
sudo cp deploy/vizhi-stability-monitor.service \
        deploy/vizhi-stability-monitor-check.service \
        deploy/vizhi-stability-monitor-check.timer /etc/systemd/system/
# __USER__/__APP_DIR__ substitution follows deploy/install.sh
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now vizhi-stability-monitor.service
sudo -n systemctl enable --now vizhi-stability-monitor-check.timer
systemctl list-timers vizhi-stability-monitor-check.timer
```

The monitor's own heartbeat must be younger than 45 minutes; the check timer
raises `monitor_stale` otherwise.

## 8. Rollback (verified)

```bash
# 1. Stop the two staging units (never C2).
sudo -n systemctl stop vizhi-staging-engine
sudo -n systemctl stop vizhi-staging-web

# 2. Point the checkout back at the recorded running commit.
git -C /home/ubuntu/edge checkout --detach "$(cat "$BK/running-commit.txt")"
git -C /home/ubuntu/edge rev-parse HEAD   # must equal running-commit.txt

# 3. Restore the sealed database only if the schema or data was damaged.
#    A rollback of CODE does not require a database restore: the V14 schema
#    change is additive and lies unused by V13 code.
python3 - <<'PY'
import os, shutil, sqlite3
bk = os.environ['BK']; live = os.environ['STAGING_DB']
for suffix in ('-wal', '-shm'):
    try: os.unlink(live + suffix)
    except FileNotFoundError: pass
shutil.copy2(os.path.join(bk, 'staging.db.sealed'), live)
con = sqlite3.connect(live)
assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
print('counts', con.execute('select count(*) from trades').fetchone()[0])
con.close()
PY

# 4. Start the two staging units and verify.
sudo -n systemctl restart vizhi-staging-engine
sudo -n systemctl restart vizhi-staging-web
/home/ubuntu/edge-v14/.venv/bin/python tools/staging_verify.py \
  --db "$STAGING_DB" --since "10 minutes ago" --out "$BK/rollback.json"
```

Rollback is **verified** only when: `running-commit.txt` matches the checked
out HEAD, `integrity_check ok`, the trade/user counts equal the pre-deploy
snapshot in `preflight.json → checks.live_counts`, both staging units are
`active`, and C2's `NRestarts` is unchanged.

## 9. What this runbook must never do

* stop, restart or reconfigure `vizhi-c2-paper` (the guard refuses it, and the
  deployment unit list does not contain it);
* restart the seven-day collector (it is restart-safe, but a restart is not
  part of a deployment);
* deploy to production or enable live trading;
* change a strategy parameter, risk limit or qualification threshold.
