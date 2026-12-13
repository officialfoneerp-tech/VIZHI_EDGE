#!/usr/bin/env python3
"""Storage retention plan — dry run only (V16.4).

The 2026-12-12 investigation found +9.1 GB in the window, almost all of it
other projects/tool caches, plus 2.08 GB of deleted-but-open files. VIZHI's
own growth was ~0.2 GB. Deleting anything requires owner approval, so this
tool only produces a plan and refuses `--apply` unless a future policy enables
it explicitly.

Protected without exception: databases, backups, monitoring/collector
evidence, configuration and owner files. Candidate cache/temp paths are
reported with size and age; nothing is removed.
"""
import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

PROTECTED_MARKERS = (
    '/backups/', '/evidence/', '.db', '.db-wal', '.db-shm', 'config.yaml',
    'staging.env', '/reports7d/', '/research/', '/logs/bot.log',
)
CACHE_MARKERS = (
    '/tmp/pytest-of-', '/tmp/opencode/', '/.npm/_cacache/', '/.cache/pip/',
    '/.cache/ms-playwright/', '/.gradle/caches/', '/var/cache/apt/',
    '/tmp/ve/', '/tmp/fx/',
)


def classify(path):
    text = '/' + str(path).replace(os.sep, '/').lstrip('/')
    if any(marker in text for marker in PROTECTED_MARKERS):
        return 'protected'
    if any(marker in text for marker in CACHE_MARKERS):
        return 'cache_candidate'
    return 'review'


def plan(roots, min_age_days=7, min_size_mb=50, now=None):
    now = now or time.time()
    out = {'generated_utc': datetime.now(timezone.utc).isoformat(),
           'dry_run': True, 'apply_permitted': False,
           'policy': {'min_age_days': min_age_days,
                      'min_size_mb': min_size_mb},
           'totals': {'protected_bytes': 0, 'cache_candidate_bytes': 0,
                      'review_bytes': 0},
           'items': []}
    for root in roots:
        base = Path(root)
        if not base.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            for name in filenames:
                path = Path(dirpath) / name
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if stat.st_size < min_size_mb * 1024 * 1024:
                    continue
                age_days = (now - stat.st_mtime) / 86400.0
                if age_days < min_age_days:
                    continue
                kind = classify(path)
                out['totals'][f'{kind}_bytes'] += stat.st_size
                out['items'].append({
                    'path': str(path), 'bytes': stat.st_size,
                    'age_days': round(age_days, 1), 'kind': kind,
                    'action': ('never delete' if kind == 'protected'
                               else 'owner approval required')})
    out['items'].sort(key=lambda item: -item['bytes'])
    out['totals'] = {k: round(v / 1073741824, 2)
                     for k, v in out['totals'].items()}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', action='append', default=None)
    ap.add_argument('--min-age-days', type=float, default=7)
    ap.add_argument('--min-size-mb', type=float, default=50)
    ap.add_argument('--out', default=None)
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args(argv)
    if args.apply:
        print(json.dumps({'ok': False, 'error':
                          'apply is disabled: owner approval is required '
                          'before deleting any data'}))
        return 2
    roots = args.root or ['/home/ubuntu', '/tmp', '/var/cache']
    result = plan(roots, args.min_age_days, args.min_size_mb)
    text = json.dumps(result, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + '\n')
    print(text)
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())
