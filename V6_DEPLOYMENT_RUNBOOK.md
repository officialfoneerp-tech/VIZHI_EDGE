# V6 DEPLOYMENT RUNBOOK

Status: prepared, **not executed**. No production deployment is authorized.
Branch: `recovery/production-v2`. Never deploy `main` or a dirty worktree.

## 1. Preflight
```bash
cd /opt/vizhi-edge
git fetch origin recovery/production-v2
git status --porcelain          # must be empty
git rev-parse --short HEAD      # record it
.venv/bin/python -m pip check
.venv/bin/python -m pip_audit
PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q
STAGING_DATABASE_URL=... pytest tests/test_mariadb_staging.py -q
```
Stop if tests fail, hashes differ, or `pip-audit` reports a vulnerability.

## 2. Backup first
```bash
# Dump is written by tools/backup_db.py and integrity-checked.
.venv/bin/python tools/backup_db.py
sha256sum ~/db-backups/<newest>.sql.gz > <newest>.sha256
```
Back up `.env` and the encryption key separately; without the key encrypted
API credentials cannot be recovered. Verify the dump:
```bash
.venv/bin/python tools/restore_db.py ~/db-backups/<dump>.sql.gz
```

## 3. Deploy
```bash
sudo systemctl stop vizhi-edge-web
git checkout recovery/production-v2
git reset --hard <approved commit>
.venv/bin/pip install -r requirements.txt
sudo systemctl start vizhi-edge-web
curl -fsS http://127.0.0.1:5000/health
```
Do not start the engine until the web health probe and config are verified.

## 4. Rollback
`deploy/update.sh` records the old commit and has `restore_old()`:
```bash
git reset --hard <old commit printed by update.sh>
bash deploy/update.sh --no-pull
curl -fsS http://127.0.0.1:5000/health
```
If the database migration fails, stop writers, restore the verified dump with
`tools/restore_db.py --yes`, then roll back the application.

## 5. Post-deploy checks
- `/health` = 200 `ok`.
- Runtime heartbeat fresh; paper runner status fresh.
- No `SAFE_MODE` / `POSITION_ON_OTHER_VENUE` alerts.
- Account isolation and billing tests already green in staging.
- Watch logs for 30 minutes; do not enable live trading.

## 6. Hard prohibitions
No real-money order, no live-strategy promotion, no main merge, no destructive
production restore without the owner's explicit written approval.
