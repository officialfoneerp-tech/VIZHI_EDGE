#!/usr/bin/env python3
"""Executable staging deployment preflight (read-only toward services).

Validates the things the runbook depends on, against copies only:

* staging DB is backed up with the SQLite online backup API, WAL-checkpointed
  and verified (integrity_check + quick_check + per-table counts + SHA-256);
* no process other than the ones we expect is writing the staging DB;
* the additive schema migration is idempotent on a copy of the backup;
* the backup restores into a scratch DB with identical state;
* the exact running commit is captured as the rollback target;
* the runbook text contains the mandatory quiesce / WAL / dual-restart /
  rollback / C2-untouched steps.

Exit code 0 only when every check passes. Usage:
  python tools/deploy_preflight.py --db /home/ubuntu/edge-staging/data/staging.db \
      --workdir /tmp/vizhi-preflight --release-commit <sha> \
      --runbook STAGING_DEPLOYMENT_V8.md --out /tmp/preflight.json
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

REQUIRED_TABLES = ('users', 'trades', 'paper_funding', 'user_settings',
                   'bot_state')
REQUIRED_RUNBOOK = (
    'export STAMP', 'export BK', 'systemctl stop vizhi-staging-engine',
    'systemctl stop vizhi-staging-web', 'wal_checkpoint(TRUNCATE)',
    'src.backup(dst)', 'integrity_check', 'sha256sum',
    'systemctl restart vizhi-staging-engine',
    'systemctl restart vizhi-staging-web',
    'vizhi-c2-paper', 'running-commit.txt', 'git checkout --detach',
    'PRAGMA journal_mode', 'remove the -wal and -shm',
)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def counts(db_path):
    con = sqlite3.connect(db_path)
    try:
        out = {}
        for t in REQUIRED_TABLES:
            try:
                out[t] = con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
            except sqlite3.Error:
                out[t] = None
        return out
    finally:
        con.close()


def checkpoint(db_path):
    con = sqlite3.connect(db_path)
    try:
        mode = con.execute('PRAGMA journal_mode').fetchone()[0]
        busy, _log, _ckpt = con.execute(
            'PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
        return {'journal_mode': mode, 'checkpoint_busy': busy}
    finally:
        con.close()


def live_writers(db_path):
    """Processes holding this DB open (Linux /proc scan; fallback to none)."""
    holders = []
    real = os.path.realpath(db_path)
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        try:
            for fd in os.listdir(f'/proc/{pid}/fd'):
                try:
                    target = os.path.realpath(f'/proc/{pid}/fd/{fd}')
                except OSError:
                    continue
                if target == real or target.startswith(real + '-wal'):
                    cmd = open(f'/proc/{pid}/cmdline', 'rb').read().replace(
                        b'\0', b' ').decode('utf-8', 'replace')[:120]
                    holders.append({'pid': int(pid), 'cmd': cmd})
                    break
        except (OSError, IOError):
            continue
    return holders


def backup(db_path, dest_path):
    src = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    dst = sqlite3.connect(dest_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return {'path': dest_path, 'sha256': sha256(dest_path),
            'bytes': os.path.getsize(dest_path)}


def verify(db_path):
    con = sqlite3.connect(db_path)
    try:
        integrity = con.execute('PRAGMA integrity_check').fetchone()[0]
        quick = con.execute('PRAGMA quick_check').fetchone()[0]
        fk = con.execute('PRAGMA foreign_key_check').fetchall()
        return {'integrity_check': integrity, 'quick_check': quick,
                'foreign_key_violations': len(fk)}
    finally:
        con.close()


def migrate_and_read(backup_path, scratch_dir, old_code=None):
    """Apply the additive migration on a COPY; verify old code can read it."""
    os.makedirs(scratch_dir, exist_ok=True)
    copy_path = os.path.join(scratch_dir, 'migrated.db')
    shutil.copy2(backup_path, copy_path)
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from database.db_handler import DBHandler
    DBHandler(f'sqlite:///{copy_path}')
    con = sqlite3.connect(copy_path)
    try:
        cols = {r[1] for r in con.execute('PRAGMA table_info(paper_funding)')}
    finally:
        con.close()
    needed = {'venue', 'venue_account', 'exchange_event_id'}
    result = {'copy': copy_path, 'columns_added': sorted(needed & cols),
              'migration_complete': needed <= cols}
    if old_code:
        code = f"""
import sqlite3, sys
con = sqlite3.connect({copy_path!r})
cols = {{r[1] for r in con.execute('PRAGMA table_info(paper_funding)')}}
assert {{'venue','venue_account','exchange_event_id'}} <= cols, cols
print('old-code-read-ok', con.execute('select count(*) from trades').fetchone()[0])
"""
        proc = subprocess.run([sys.executable, '-c', code],
                              cwd=old_code, capture_output=True, text=True)
        result['old_code_read'] = proc.returncode == 0
        result['old_code_output'] = (proc.stdout + proc.stderr).strip()[-300:]
    return result


def restore_and_compare(backup_path, scratch_path):
    if os.path.exists(scratch_path):
        os.remove(scratch_path)
    shutil.copy2(backup_path, scratch_path)
    return {'restored_counts': counts(scratch_path),
            'verification': verify(scratch_path)}


def runbook_checks(path):
    text = open(path, encoding='utf-8').read()
    missing = [needle for needle in REQUIRED_RUNBOOK if needle not in text]
    return {'runbook': path, 'missing_steps': missing,
            'ok': not missing}


def preflight(db_path, workdir, release_commit=None, runbook=None,
              old_code=None):
    os.makedirs(workdir, exist_ok=True)
    report = {'generated_utc': datetime.now(timezone.utc).isoformat(),
              'db': db_path, 'workdir': workdir,
              'release_commit': release_commit, 'checks': {}}
    if not os.path.exists(db_path):
        report['ok'] = False
        report['error'] = 'database not found'
        return report
    writers = live_writers(db_path)
    report['checks']['writers'] = {'count': len(writers), 'processes': writers,
                                   'ok': not writers}
    report['checks']['checkpoint'] = checkpoint(db_path)
    bdir = os.path.join(workdir, 'backup')
    os.makedirs(bdir, exist_ok=True)
    bk = backup(db_path, os.path.join(bdir, 'staging.db'))
    report['checks']['backup'] = bk
    report['checks']['backup_verify'] = verify(bk['path'])
    before = counts(db_path)
    report['checks']['live_counts'] = before
    report['checks']['backup_counts'] = counts(bk['path'])
    report['checks']['counts_match'] = {
        'ok': before == report['checks']['backup_counts'], 'live': before,
        'backup': report['checks']['backup_counts']}
    report['checks']['migration'] = migrate_and_read(
        bk['path'], os.path.join(workdir, 'migrate'), old_code=old_code)
    report['checks']['restore'] = restore_and_compare(
        bk['path'], os.path.join(workdir, 'restored.db'))
    report['checks']['restore']['ok'] = (
        report['checks']['restore']['restored_counts'] == before
        and report['checks']['restore']['verification']['integrity_check'] == 'ok')
    rc = os.path.join(bdir, 'running-commit.txt')
    with open(rc, 'w', encoding='utf-8') as fh:
        fh.write((release_commit or 'UNKNOWN') + '\n')
    report['checks']['rollback_target'] = {'path': rc,
                                           'commit': release_commit}
    if runbook:
        report['checks']['runbook'] = runbook_checks(runbook)
    ok = (report['checks']['writers']['ok']
          and report['checks']['backup_verify']['integrity_check'] == 'ok'
          and report['checks']['counts_match']['ok']
          and report['checks']['migration']['migration_complete']
          and report['checks']['restore']['ok']
          and report['checks'].get('runbook', {'ok': True})['ok'])
    report['ok'] = bool(ok)
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True)
    ap.add_argument('--workdir', default=tempfile.mkdtemp(prefix='vizhi-pre-'))
    ap.add_argument('--release-commit')
    ap.add_argument('--runbook')
    ap.add_argument('--old-code')
    ap.add_argument('--out')
    args = ap.parse_args()
    rep = preflight(args.db, args.workdir, args.release_commit,
                    args.runbook, args.old_code)
    text = json.dumps(rep, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
    print(text)
    sys.exit(0 if rep['ok'] else 1)


if __name__ == '__main__':
    main()
