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
        and rep['steps']['restore']['ok'])
    rep['duration_s'] = round(time.time() - started, 1)
    text = json.dumps(rep, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
    print(text)
    sys.exit(0 if rep['ok'] else 1)


if __name__ == '__main__':
    main()
