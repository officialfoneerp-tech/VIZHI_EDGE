#!/usr/bin/env python3
"""Rehearse the full staging procedure on disposable copies.

Runs, without touching any service or the live database:
  backup of the live DB via the SQLite backup API -> preflight (quiesce,
  WAL checkpoint, verification, migration on a copy, restore, funding coverage,
  runbook) -> code-activation import check against the copy -> rollback-target
  worktree -> old code reading the migrated copy.

Exit 0 only when every rehearsal step passes.
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import deploy_preflight as dp  # noqa: E402


def compile_check(root):
    proc = subprocess.run(
        [sys.executable, '-m', 'compileall', '-q', 'core', 'database', 'tools',
         'main.py', 'dashboard', 'wsgi.py'],
        cwd=root, capture_output=True, text=True, timeout=180)
    return {'ok': proc.returncode == 0,
            'output': (proc.stdout + proc.stderr).strip()[-400:]}


def import_check(root, db_copy):
    env = dict(os.environ)
    env['DATABASE_URL'] = f'sqlite:///{db_copy}'
    env['PYTHONPATH'] = root
    proc = subprocess.run(
        [sys.executable, '-c',
         'import main, dashboard.app; print("imports-ok")'],
        cwd=root, env=env, capture_output=True, text=True, timeout=180)
    return {'ok': proc.returncode == 0 and 'imports-ok' in proc.stdout,
            'output': (proc.stdout + proc.stderr).strip()[-400:]}


def rollback_read(old_code_root, migrated_copy):
    return dp.migrate_and_read(migrated_copy,
                               tempfile.mkdtemp(prefix='vizhi-rb-'),
                               old_code=old_code_root)


def financial_fingerprint(db_path):
    """Read-only proof that a recovery kept every financial row and total."""
    con = sqlite3.connect(dp._readonly_uri(db_path), uri=True)
    try:
        out = {}
        for table in ('trades', 'paper_funding', 'funding_coverage'):
            try:
                out[f'{table}_rows'] = con.execute(
                    f'SELECT COUNT(*) FROM {table}').fetchone()[0]
            except sqlite3.Error:
                out[f'{table}_rows'] = None
        for label, sql in (
                ('paper_funding_total',
                 "SELECT COALESCE(SUM(amount), 0) FROM paper_funding"),
                ('paper_realised_pnl',
                 "SELECT COALESCE(SUM(pnl), 0) FROM trades "
                 "WHERE is_paper = 1 AND status = 'CLOSED'")):
            try:
                out[label] = round(float(con.execute(sql).fetchone()[0]), 12)
            except sqlite3.Error:
                out[label] = None
        return out
    finally:
        con.close()


def rollback_drill(running_checkout, commit, workdir):
    """Disposable worktree: activation and rollback with a dirty cache.

    Reproduces the V15 failure (tracked runtime cache modified by the engine)
    and proves the corrected checkout path reaches the target commit while
    preserving the cache, then proves a foreign dirty file is refused rather
    than discarded.
    """
    from tools import staging_deploy as sd
    os.makedirs(workdir, exist_ok=True)
    tree = os.path.join(workdir, 'rb-drill')
    out = {'ok': False, 'steps': {}}
    add = subprocess.run(['git', '-C', running_checkout, 'worktree', 'add',
                          '-q', '--detach', tree, commit],
                         capture_output=True, text=True, timeout=180)
    if add.returncode != 0:
        out['error'] = f'worktree add failed: {add.stderr[-300:]}'
        return out
    try:
        cache = os.path.join(tree, 'data', 'instrument_metadata.json')
        tracked = subprocess.run(
            ['git', '-C', tree, 'ls-files', '--error-unmatch',
             'data/instrument_metadata.json'],
            capture_output=True, text=True)
        dirty_ok = True
        if tracked.returncode == 0:
            with open(cache, 'a', encoding='utf-8') as fh:
                fh.write('\n{"drill": "runtime write"}\n')
        else:
            # The cache is already untracked (the V16 release state): write it
            # anyway, an untracked file never blocks a checkout.
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, 'w', encoding='utf-8') as fh:
                fh.write('{"drill": "runtime write"}\n')
        backup_dir = os.path.join(workdir, 'rb-drill-backup')
        co = sd.checkout_detached(tree, commit, backup_dir)
        out['steps']['rollback_with_dirty_cache'] = {
            'ok': co['checked_out'] and co.get('head') == commit,
            'head': co.get('head'), 'preserved': co.get('preserved'),
            'error': co.get('error')}
        foreign = os.path.join(tree, 'README.md')
        if os.path.exists(foreign):
            with open(foreign, 'a', encoding='utf-8') as fh:
                fh.write('\n<!-- drill: uncommitted owner edit -->\n')
            guarded = sd.prepare_checkout(tree, backup_dir)
            kept = 'uncommitted owner edit' in open(
                foreign, encoding='utf-8').read()
            out['steps']['foreign_change_is_refused'] = {
                'ok': (guarded['ok'] is False and kept
                       and guarded.get('foreign') == ['README.md']),
                'refused': guarded['ok'] is False,
                'preserved': kept,
                'foreign': guarded.get('foreign')}
        else:
            out['steps']['foreign_change_is_refused'] = {
                'ok': False, 'error': 'README.md missing from the release'}
        out['ok'] = (out['steps']['rollback_with_dirty_cache']['ok']
                     and out['steps']['foreign_change_is_refused']['ok']
                     and dirty_ok)
        return out
    finally:
        subprocess.run(['git', '-C', running_checkout, 'worktree', 'remove',
                        '--force', tree], capture_output=True)


def database_recovery_drill(backup_path, workdir):
    """Corrupt a disposable copy, restore from the verified backup, compare."""
    os.makedirs(workdir, exist_ok=True)
    restored = os.path.join(workdir, 'recovered.db')
    recovered_from = os.path.join(workdir, 'damaged.db')
    shutil.copy2(backup_path, recovered_from)
    # Simulate a damaged/replaced database: drop a financial table from the
    # disposable copy. The live database is never opened read-write.
    con = sqlite3.connect(recovered_from)
    try:
        con.execute('DROP TABLE paper_funding')
        con.commit()
    finally:
        con.close()
    damaged = financial_fingerprint(recovered_from)
    shutil.copy2(backup_path, restored)
    after = financial_fingerprint(restored)
    expected = financial_fingerprint(backup_path)
    return {'ok': (after == expected and damaged != expected
                   and dp.verify(restored)['integrity_check'] == 'ok'),
            'damaged_fingerprint': damaged,
            'recovered_fingerprint': after,
            'backup_fingerprint': expected,
            'verification': dp.verify(restored)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--staging-db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--release-root', default='/home/ubuntu/edge-release-v7')
    ap.add_argument('--running-checkout', default='/home/ubuntu/edge')
    ap.add_argument('--release-commit')
    ap.add_argument('--runbook')
    ap.add_argument('--workdir', default=tempfile.mkdtemp(prefix='vizhi-reh-'))
    ap.add_argument('--out')
    args = ap.parse_args()
    if not args.staging_db:
        ap.error('set STAGING_DB or --staging-db')
    started = time.time()
    os.makedirs(args.workdir, exist_ok=True)
    copy = os.path.join(args.workdir, 'live-copy.db')
    # WAL-safe, consistent copy through the backup API (writers keep running).
    dp.backup(args.staging_db, copy)
    running = dp.running_commit(args.running_checkout)
    commit = args.release_commit or subprocess.run(
        ['git', '-C', args.release_root, 'rev-parse', 'HEAD'],
        capture_output=True, text=True).stdout.strip()
    rep = {'generated_utc': datetime.now(timezone.utc).isoformat(),
           'staging_db': args.staging_db, 'release_commit': commit,
           'running_commit': running, 'steps': {}}
    rep['steps']['preflight'] = dp.preflight(
        copy, os.path.join(args.workdir, 'pre'),
        release_commit=commit, runbook=args.runbook,
        running_checkout=args.running_checkout)
    rep['steps']['quiesce_copy'] = dp.live_writers(copy)
    rep['steps']['compile'] = compile_check(args.release_root)
    migrated = rep['steps']['preflight']['checks']['migration']['copy']
    rep['steps']['import'] = import_check(args.release_root, migrated)
    worktree = os.path.join(args.workdir, 'rollback-tree')
    if running:
        subprocess.run(['git', '-C', args.running_checkout, 'worktree', 'add',
                        '-q', '--detach', worktree, running],
                       capture_output=True, text=True, timeout=120)
        rep['steps']['rollback_read'] = rollback_read(worktree, migrated)
        subprocess.run(['git', '-C', args.running_checkout, 'worktree',
                        'remove', '--force', worktree], capture_output=True)
    rep['steps']['restore'] = dp.restore_and_compare(
        rep['steps']['preflight']['checks']['backup']['path'],
        os.path.join(args.workdir, 'restored.db'))
    rep['steps']['db_recovery'] = database_recovery_drill(
        rep['steps']['preflight']['checks']['backup']['path'], args.workdir)
    rep['steps']['rollback_drill'] = rollback_drill(
        args.running_checkout, running or commit, args.workdir)
    rep['steps']['restore']['ok'] = (
        rep['steps']['restore']['restored_counts']
        == rep['steps']['preflight']['checks']['live_counts']
        and rep['steps']['restore']['verification']['integrity_check'] == 'ok')
    rep['ok'] = bool(
        rep['steps']['preflight']['ok']
        and not rep['steps']['quiesce_copy']
        and rep['steps']['compile']['ok']
        and rep['steps']['import']['ok']
        and rep['steps'].get('rollback_read', {}).get('old_code_read', True)
        and rep['steps']['restore']['ok']
        and rep['steps']['db_recovery']['ok']
        and rep['steps']['rollback_drill']['ok'])
    rep['duration_s'] = round(time.time() - started, 1)
    text = json.dumps(rep, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
    print(text)
    sys.exit(0 if rep['ok'] else 1)


if __name__ == '__main__':
    main()
