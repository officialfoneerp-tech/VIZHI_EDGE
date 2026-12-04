# BACKUP, RESTORE AND ROLLBACK

## 1. What is backed up
- `tools/backup_db.py` (installed in cron by `deploy/install.sh`, marked
  `# vizhi-edge`) runs a `mysqldump --single-transaction --routines --triggers`
  of the database named by `DATABASE_URL`.
- Output: `~/db-backups/<database>-YYYYmmdd-HHMMSS.sql.gz`, gzip, **0600**,
  in a **0700** directory. Retention: 30 days (older files deleted after a
  successful new dump).
- Integrity gate: the dump is kept only if it decompresses, contains
  `CREATE TABLE \`trades\`` and ends with the `Dump completed` trailer. A
  failed or partial dump is discarded and is **not** counted for retention.
- The database dump contains encrypted API-key blobs and account/trade data.
  It never contains the encryption key. **Back up `.env` and the encryption
  key separately**, or the restored keys cannot be decrypted.

## 2. Restore procedure (manual, destructive)
```bash
# 1. Stop writers
sudo systemctl stop vizhi-edge-engine vizhi-edge-web

# 2. Verify the dump (no database touched)
venv/bin/python tools/restore_db.py ~/db-backups/vizhi_edge-YYYYmmdd-HHMMSS.sql.gz
#    refuses: missing file, broken gzip, no trades table, truncated trailer

# 3. Restore (prints target host:port/database and row counts)
venv/bin/python tools/restore_db.py ~/db-backups/<dump>.sql.gz --yes

# 4. Start and verify
sudo systemctl start vizhi-edge-web vizhi-edge-engine
bash deploy/health.sh
```
Credentials are written to a 0600 temporary `--defaults-extra-file` and removed
in a `finally`; they never appear on the command line.

## 3. What was tested in this workspace
Unit/stub tests:
```
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_backup_db.py tests/test_restore_db.py -q
# 9 passed
```
Real MariaDB 10.11 staging (isolated database, no production data):
```
sudo mysql -e "CREATE DATABASE vizhi_edge_staging; ..."
STAGING_DATABASE_URL='mysql+pymysql://vizhi_stage:***@127.0.0.1:3306/vizhi_edge_staging' \
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_mariadb_staging.py -q
# 2 passed
```
The integration test runs real `mysqldump --single-transaction --routines
--triggers`, verifies the gzip and `CREATE TABLE \`trades\``, restores the dump
through the `--yes` gate, and confirms the marker account and trade survived.
The staging password is disposable and not stored in the repo.

Stub coverage (no real database):
- complete dump kept, readable, 0600;
- incomplete dump raises and leaves no `.sql.gz` or `.part`;
- dumps older than 30 days deleted, fresh one kept;
- DATABASE_URL’s database name reaches the dump command;
- truncated gzip / missing trades table / missing `--yes` refused **before**
  any write;
- a good dump is decompressed into `mysql` stdin for the named database;
- an `mysql` failure is reported, not swallowed.

## 4. Not tested — BLOCKED
- An actual dump/restore on the **production** server. The workspace staging
  drill passed, but production is untouched and must not be used for drills.
  **BLOCKED** on owner approval of a staging host.
- Restore while the engine is writing (the procedure says stop writers first;
  the tool does not lock the database).
- Disaster recovery of the encryption key: there is no key-escrow mechanism;
  owner must keep an offline copy.

## 5. Rollback of a deploy
`deploy/update.sh` prints the current commit before changing anything and has a
`restore_old()` path: on a failed install/restart it runs
`git reset -q --hard "$OLD"` and restarts. Manual rollback:
```bash
git rev-parse --short HEAD           # note the failing commit
git reset --hard <previous commit printed by update.sh>
bash deploy/update.sh --no-pull
bash deploy/health.sh
```
`deploy/retire_old.sh` is for an earlier install on the same server; it never
deletes data and refuses while the old database holds real positions or orders.

## 6. Verdict
Backup/restore **software + real MariaDB staging round trip: PASS**. A
production restore drill and the encryption-key escrow remain owner actions.
