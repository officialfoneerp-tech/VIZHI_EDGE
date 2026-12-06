# V6 DISASTER RECOVERY REPORT

Date: 2026-12-06 · disposable MariaDB only

## 1. Backup and restore evidence
- `tests/test_backup_db.py` + `tests/test_restore_db.py` + MariaDB staging:
  **11 passed**.
- The drill runs real `mysqldump --single-transaction --routines --triggers`,
  checks gzip integrity, the `trades` table marker and the trailing
  `Dump completed` line, restores through the explicit `--yes` gate and
  compares restored rows.
- Truncated dumps, missing trade tables and missing confirmation are refused
  before any write.
- Restart recovery of pending/open positions is covered by the existing
  restart and reconciliation tests.

## 2. Independent audit cases
The 3 previously skipped audit cases need a separate disposable MariaDB at
127.0.0.1:43367. A temporary instance was created, `vizhi_defect_test` was
created, and:
```
AUDIT_DEFECT_DB_URL=mysql+pymysql://root@127.0.0.1:43367/vizhi_defect_test \
  pytest tests/test_independent_audit_cases.py -q -rs
# 40 passed
```
The instance was stopped afterwards. These are no longer unverified skips.

## 3. Remaining recovery gaps
- Production-host restore drill: **BLOCKED** (no production access).
- The v4 branch's trust-manifest backup (`tools/backup_manifest.py`) is not
  merged. Current restore verifies the dump structure but does not have the
  v4 independent per-table re-export manifest. This is a release blocker.
- Encryption-key escrow is owner-owned; without it encrypted API credentials
  cannot be recovered.

## 4. Verdict
**Disposable restore: PASS. Production disaster recovery: BLOCKED.**
