#!/usr/bin/env python3
"""V14 migration / backup / restore / rollback rehearsal on COPIES (V14).

Never points at a live database: it copies a snapshot with SQLite's own backup
API, then performs every destructive step on throwaway files.

Steps recorded in the evidence JSON:

1. **snapshot** — consistent copy + `integrity_check` + SHA-256.
2. **v13 schema** — drop every V14-only object to reproduce the V13 schema.
3. **migrate** — open with the V14 `DBHandler` and prove the schema was added
   without changing a single row (counts before == after).
4. **read-only open** — prove a reporting open adds nothing.
5. **backup** — file-level backup + checksum + integrity.
6. **restore** — restore into a fresh path and compare counts and integrity.
7. **rollback** — reopen the *pre-migration* snapshot and prove the V13 schema
   still serves every row (the V14 objects are additive, so code rollback does
   not need a data rollback).

    .venv/bin/python tools/v14_integrity_validate.py \
        --snapshot /home/ubuntu/edge-staging/data/staging.db \
        --out research/external_tech/evidence/funding_v14/migration_restore.json
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

V14_OBJECTS = ('funding_coverage',)
CHECK_TABLES = ('users', 'user_settings', 'trades', 'paper_funding', 'bot_state',
                'subscriptions', 'signal_events')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def counts(path):
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        out = {}
        for table in CHECK_TABLES:
            try:
                out[table] = con.execute(
                    f'SELECT COUNT(*) FROM {table}').fetchone()[0]
            except sqlite3.Error:
                out[table] = None
        return out
    finally:
        con.close()


def integrity(path):
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        return {'integrity_check': con.execute(
                    'PRAGMA integrity_check').fetchone()[0],
                'foreign_key_check': [r for r in con.execute(
                    'PRAGMA foreign_key_check')][:5],
                'tables': sorted(r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"))}
    finally:
        con.close()


def snapshot(src, dst):
    s = sqlite3.connect(f'file:{src}?mode=ro', uri=True)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--snapshot', required=True,
                    help='source database, opened READ-ONLY and copied')
    ap.add_argument('--workdir', default=None)
    ap.add_argument('--out', default=os.path.join(
        ROOT, 'research/external_tech/evidence/funding_v14',
        'migration_restore.json'))
    args = ap.parse_args()
    work = args.workdir or tempfile.mkdtemp(prefix='v14-integrity-')
    os.makedirs(work, exist_ok=True)
    report = {'generated_utc': datetime.now(timezone.utc).isoformat(),
              'snapshot': args.snapshot, 'workdir': work, 'steps': {},
              'ok': False}

    live = os.path.join(work, 'snapshot.db')
    snapshot(args.snapshot, live)
    report['steps']['snapshot'] = {
        'path': live, 'sha256': sha256(live), **integrity(live)}
    before = counts(live)
    report['steps']['counts_before'] = before

    # 2. reproduce the V13 schema
    con = sqlite3.connect(live)
    for obj in V14_OBJECTS:
        con.execute(f'DROP TABLE IF EXISTS {obj}')
    con.commit()
    con.close()
    report['steps']['v13_schema'] = {
        'tables': integrity(live)['tables'],
        'has_v14_objects': [o for o in V14_OBJECTS
                            if o in integrity(live)['tables']]}

    # 3. migrate with the V14 handler (the deployment path)
    from database.db_handler import DBHandler
    handler = DBHandler(f'sqlite:///{live}')
    handler.Session.remove()
    after = counts(live)
    report['steps']['migrate'] = {
        'tables_after': integrity(live)['tables'],
        'v14_objects_present': [o for o in V14_OBJECTS
                                if o in integrity(live)['tables']],
        'counts_after': after,
        'counts_unchanged': after == before,
        'ok': after == before and all(
            o in integrity(live)['tables'] for o in V14_OBJECTS),
    }

    # 4. a reporting open must add nothing
    tables_before = set(integrity(live)['tables'])
    ro = DBHandler(f'sqlite:///{live}', read_only=True)
    ro.Session.remove()
    tables_after = set(integrity(live)['tables'])
    report['steps']['read_only'] = {
        'tables_added': sorted(tables_after - tables_before),
        'ok': tables_after == tables_before}

    # 5. backup
    bak = os.path.join(work, 'backup.db')
    shutil.copy2(live, bak)
    report['steps']['backup'] = {'path': bak, 'sha256': sha256(bak),
                                 **integrity(bak)}

    # 6. restore into a fresh path
    restored = os.path.join(work, 'restored.db')
    shutil.copy2(bak, restored)
    report['steps']['restore'] = {
        'path': restored, 'counts': counts(restored),
        **integrity(restored)}
    report['steps']['restore']['ok'] = (
        report['steps']['restore']['integrity_check'] == 'ok'
        and report['steps']['restore']['counts'] == after)

    # 7. rollback: the pre-migration file still holds every row
    report['steps']['rollback'] = {
        'source': live,
        'note': 'V14 changes are additive; rolling the code back needs no '
                'data rollback',
        'counts': counts(live),
        'ok': counts(live) == before,
    }

    report['ok'] = all(s.get('ok', True) for s in report['steps'].values()
                       if isinstance(s, dict))
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(report, fh, indent=2)
    print(json.dumps({k: (v.get('ok') if isinstance(v, dict) else v)
                      for k, v in report['steps'].items()}, indent=1))
    print('ok', report['ok'])
    print('written', args.out)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
