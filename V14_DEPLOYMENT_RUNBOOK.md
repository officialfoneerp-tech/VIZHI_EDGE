# V14 deployment and rollback runbook (staging)

**Deployment is NOT authorized by this document.** It is the procedure an
owner-approved deployment follows. Nothing here may be executed against
production, and `vizhi-c2-paper` is never stopped or restarted.

Scope: `vizhi-staging-engine`, `vizhi-staging-web`, the new
`vizhi-stability-monitor` unit and its check timer. C2, the demo probes, nginx
and the database server are out of scope and are protected by
`ops/service_guard.py`.

Every path below is a variable defined in **step 0.1**: there are no
placeholder paths in this file, and `tools/v14_deploy_check.py` fails if one is
added back. The units in `deploy/` are templates rendered by
`tools/v14_deploy_check.py render` (placeholders `__APP_DIR__`, `__USER__`,
`__ENV_FILE__`); a rendered unit that still contains a placeholder is a
failure, and the rendered `ExecStart` binary is checked for existence before
anything is installed.

## 0. Variables (export in the deploying shell)

```bash
export RELEASE_DIR=/home/ubuntu/edge-v14          # tested checkout (branch HEAD)
export LIVE_DIR=/home/ubuntu/edge                 # staging checkout that serves
export STAGING_ENV=/home/ubuntu/edge-staging/staging.env
export STAGING_DB=/home/ubuntu/edge-staging/data/staging.db
export BACKUP_ROOT=/home/ubuntu/edge-staging/backups
export DEPLOY_USER=ubuntu
export STAMP=$(date -u +%Y%m%dT%H%M%SZ)
export BK="$BACKUP_ROOT/$STAMP"
export PY="$RELEASE_DIR/.venv/bin/python"
mkdir -p "$BK"
```

## 1. Preconditions

| # | Check | Command | Pass looks like |
|---|---|---|---|
| P1 | Release commit is the tested one | `git -C "$RELEASE_DIR" rev-parse HEAD` | matches the tested code SHA in `FINAL_ENGINEERING_ACCEPTANCE.md` |
| P2 | Clean release tree | `git -C "$RELEASE_DIR" status --short` | empty (untracked `.venv`, `node_modules` excepted) |
| P3 | Full suite green on the release commit | `cd "$RELEASE_DIR" && PYTHONPATH=.:tests "$PY" -m pytest tests -q` | 0 failed |
| P4 | C2 healthy and untouched | `systemctl show vizhi-c2-paper -p NRestarts,ActiveState,MainPID` | `active`, `NRestarts` equal to the pre-deploy value |
| P5 | Seven-day collector still running | `pgrep -af paper_report_collector` | one process, same PID as before |
| P6 | Staging DB quiesced before any copy | engine/web stopped (step 3) | no writers |

Executable check of P1/P2 and of every shipped unit template:

```bash
git -C "$RELEASE_DIR" rev-parse HEAD
git -C "$RELEASE_DIR" status --short
VIZHI_APP_DIR="$LIVE_DIR" VIZHI_USER="$DEPLOY_USER" VIZHI_ENV_FILE="$STAGING_ENV" \
  "$PY" "$RELEASE_DIR/tools/v14_deploy_check.py" --render > "$BK/units.json"
```

`--render` exits non-zero and names the unit if a placeholder survives or a
rendered `ExecStart` binary is missing.

## 2. Preflight (read-only, on a COPY)

```bash
# Copy with SQLite's own backup API, never `cp` on a live WAL database.
"$PY" - <<'PY'
import os, sqlite3
src = sqlite3.connect(f"file:{os.environ['STAGING_DB']}?mode=ro", uri=True)
dst = sqlite3.connect(os.path.join(os.environ['BK'], 'staging.db'))
src.backup(dst)                       # WAL-safe, consistent under readers
dst.close(); src.close()
con = sqlite3.connect(os.path.join(os.environ['BK'], 'staging.db'))
assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
print('copy ok', con.execute('select count(*) from trades').fetchone()[0])
con.close()
PY
sha256sum "$BK/staging.db" > "$BK/staging.db.sha256"
"$PY" "$RELEASE_DIR/tools/deploy_preflight.py" \
  --staging-db "$BK/staging.db" --workdir "$BK/preflight" \
  --release-commit "$(git -C "$RELEASE_DIR" rev-parse HEAD)" \
  --running-checkout "$LIVE_DIR" \
  --runbook "$RELEASE_DIR/V14_DEPLOYMENT_RUNBOOK.md" \
  --out "$BK/preflight.json"
# Deployment-shape checks (venv, units, backup, restore, rollback, runbook):
"$PY" "$RELEASE_DIR/tools/v14_deploy_check.py" \
  --database "$BK/staging.db" --workdir "$BK/deploy-check" \
  --app-dir "$LIVE_DIR" --user "$DEPLOY_USER" --env-file "$STAGING_ENV" \
  --out "$BK/deploy-check.json"
```

`preflight.json → ok: true` requires: no live writers, backup integrity, counts
match, the migration and restore on throwaway copies succeed, funding coverage
resolves every active perpetual, and the runbook contains every required step.
`deploy-check.json → ok: true` requires: units render with no placeholder and
no dangling `ExecStart`, the venv interpreter runs, the backup checksum and
integrity are valid, the restore reproduces every count, the pre-migration copy
still opens (code rollback needs no data rollback), and the runbook has no
placeholder path.

**V14-specific expectation:** `funding_coverage.unresolved` is empty. Before
V14 it contained `BAS/USDT` (the H2 defect). A non-empty list means the
deployment must stop.

## 3. Quiesce only the two staging units

```bash
sudo -n systemctl stop vizhi-staging-engine
sudo -n systemctl stop vizhi-staging-web
systemctl is-active vizhi-c2-paper        # must print: active
systemctl show vizhi-c2-paper -p NRestarts,MainPID   # unchanged
```

## 4. Seal the database (WAL checkpoint only; the engine is stopped)

```bash
"$PY" - <<'PY'
import os, sqlite3
con = sqlite3.connect(os.environ['STAGING_DB'])
con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
con.close()
PY
ls -l "$STAGING_DB" "$STAGING_DB"-wal 2>/dev/null || true
```

The engine runs with `PRAGMA journal_mode=WAL`, so a live copy must go through
SQLite's backup API (step 2), never `cp`. Do **not** remove the `-wal`/`-shm`
sidecars by hand while any process holds the database open. Only when
`lsof "$STAGING_DB"` is empty and the verified backup exists may you remove the -wal and -shm
(the backup is the recovery path, not the sidecar).

## 5. Backup (state, database, checksums, rollback target)

```bash
tar -C "$(dirname "$STAGING_DB")/.." -czf "$BK/state-$STAMP.tgz" \
    config.yaml staging.env data/session.key 2>/dev/null || true
"$PY" - <<'PY'
import os, sqlite3
src = sqlite3.connect(f"file:{os.environ['STAGING_DB']}?mode=ro", uri=True)
dst = sqlite3.connect(os.path.join(os.environ['BK'], 'staging.db.sealed'))
src.backup(dst); dst.close(); src.close()
con = sqlite3.connect(os.path.join(os.environ['BK'], 'staging.db.sealed'))
assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
con.close()
PY
sha256sum "$BK/staging.db.sealed" >> "$BK/staging.db.sha256"
cat "$BK/staging.db.sha256"
# Record what is running NOW, before it changes: the rollback target.
git -C "$LIVE_DIR" rev-parse HEAD > "$BK/running-commit.txt"
cat "$BK/running-commit.txt"
```

## 6. Deploy the release commit

```bash
export RELEASE_COMMIT=$(git -C "$RELEASE_DIR" rev-parse HEAD)
# Equivalent, run from inside "$LIVE_DIR": `git checkout --detach "$RELEASE_COMMIT"`
git -C "$LIVE_DIR" fetch --all --tags
git -C "$LIVE_DIR" checkout --detach "$RELEASE_COMMIT"
test "$(git -C "$LIVE_DIR" rev-parse HEAD)" = "$RELEASE_COMMIT" || exit 1
# Schema: DBHandler runs create_all + additive column migrations on start.
# The only new object is the (empty) `funding_coverage` table; no row is altered.
sudo -n systemctl restart vizhi-staging-engine
sudo -n systemctl restart vizhi-staging-web
```

## 7. Verify the runtime

```bash
"$PY" "$RELEASE_DIR/tools/staging_verify.py" \
  --staging-db "$STAGING_DB" --since "10 minutes ago" --json "$BK/runtime.json"
```

Required: `ok: true`, `paper_only.ok`, `funding_migration.ok`,
`funding_ledger.ok`, `funding_financial.ok`, `funding_evidence.ok`,
`funding_observability.ok`, and a fresh heartbeat. `funding_financial` is the
strict question ("is the money reconciled?"); `funding_migration` only asks
("is the schema ready?"). A reconciliation **error** is never a pass.

Then confirm the first funding settlements appear:

```bash
sqlite3 "$STAGING_DB" \
  "select user_id, strategy, count(*), round(sum(amount),8) from paper_funding group by 1,2;"
sqlite3 "$STAGING_DB" \
  "select user_id, strategy, pair, status, expected_settlements, booked_settlements from funding_coverage;"
```

A book with `status` other than `complete`/`not_applicable` is reported, not
ignored: the venue has no settlement evidence for that pair and its funding is
**unverified**.

## 8. Enable the monitor (new in V14)

```bash
# Render (no placeholders survive; fails loudly otherwise), then install.
VIZHI_APP_DIR="$LIVE_DIR" VIZHI_USER="$DEPLOY_USER" VIZHI_ENV_FILE="$STAGING_ENV" \
  "$PY" "$RELEASE_DIR/tools/v14_deploy_check.py" --render > "$BK/units.json"
"$PY" - "$BK/units.json" <<'PY'
import json, sys
units = json.load(open(sys.argv[1]))
for name in ('vizhi-stability-monitor.service',
             'vizhi-stability-monitor-check.service',
             'vizhi-stability-monitor-check.timer'):
    assert name in units, f'missing {name}'
assert '__APP_DIR__' not in json.dumps(units)
print('rendered', len(units), 'units')
PY
"$PY" - "$BK/units.json" <<'PY'
import json, os, sys
units = json.load(open(sys.argv[1]))
for name, text in units.items():
    if not name.endswith(('.service', '.timer')):
        continue
    with open(os.path.join('/etc/systemd/system', name), 'w') as fh:
        fh.write(text)
print('installed', len(units))
PY
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now vizhi-stability-monitor.service
sudo -n systemctl enable --now vizhi-stability-monitor-check.timer
systemctl list-timers vizhi-stability-monitor-check.timer
"$PY" "$RELEASE_DIR/tools/stability_monitor.py" --self-check --stale-after 2700 \
  --outdir "$LIVE_DIR/research/external_tech/evidence/stability_v14"
```

The monitor's own heartbeat must be younger than 45 minutes; the check timer
raises `monitor_stale` otherwise. The monitor runs `--hours 0` (continuous) and
`Restart=always`; it is not a one-shot process that can die unnoticed.

## 9. Rollback (verified)

```bash
# 1. Stop the two staging units (never C2).
sudo -n systemctl stop vizhi-staging-engine
sudo -n systemctl stop vizhi-staging-web

# 2. Point the checkout back at the recorded running commit.
git -C "$LIVE_DIR" checkout --detach "$(cat "$BK/running-commit.txt")"
test "$(git -C "$LIVE_DIR" rev-parse HEAD)" = "$(cat "$BK/running-commit.txt")" || exit 1

# 3. Restore the sealed database only if the schema or data was damaged.
#    A rollback of CODE does not require a database restore: the V14 schema
#    change is additive and is unused by V13 code.
"$PY" - <<'PY'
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
"$PY" "$RELEASE_DIR/tools/staging_verify.py" \
  --staging-db "$STAGING_DB" --since "10 minutes ago" --json "$BK/rollback.json"
```

Rollback is **verified** only when all of the following hold:

* `running-commit.txt` equals `git -C "$LIVE_DIR" rev-parse HEAD`;
* `PRAGMA integrity_check` is `ok`;
* trade and user counts equal `preflight.json → checks.live_counts`;
* both staging units are `active`;
* C2's `NRestarts` equals its pre-deploy value.

## 10. What this runbook must never do

* stop, restart or reconfigure `vizhi-c2-paper` (the guard refuses it, and the
  deployment unit list does not contain it);
* restart the seven-day collector (it is restart-safe, but a restart is not
  part of a deployment);
* deploy to production or enable live trading;
* change a strategy parameter, risk limit or qualification threshold.
