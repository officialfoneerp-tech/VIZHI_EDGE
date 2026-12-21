#!/usr/bin/env python3
"""Write SHA-256 manifest of P23-REGIME committed evidence files (read-only)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / 'research/external_tech/evidence/p23'
OUT = EVID / 'evidence_manifest.json'


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    files = []
    for p in sorted(EVID.rglob('*')):
        if not p.is_file() or p == OUT:
            continue
        files.append({'path': str(p.relative_to(ROOT)), 'bytes': p.stat().st_size,
                      'sha256': sha(p)})
    out = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'read_only': True,
        'investigation': 'P23-REGIME',
        'pre_registration_commits': {
            'P23_PREREGISTRATION.md': '26651856cf433ac0620a94fa2b7c0596bdb4eff2',
            'addendum_01': 'f5834903a7e6f1aa30bd82dab729bf7e9bd8910d',
            'addendum_02': '851159e59a05875fea64b5d13e2e236f6ddfc04f',
            'addendum_03': '8f4489e22f3e851fe1a09c2094bf5fb78e9b92ad',
            'addendum_04': 'ccf0c9cb084ef0ec2d427c1d5a94ccafce4bd627',
            'addendum_05': '797f20d87ca5c551b7f8307068f3da21c78b1082',
        },
        'file_count': len(files),
        'files': files,
    }
    OUT.write_text(json.dumps(out, indent=2) + '\n')
    print(json.dumps({'ok': True, 'file_count': len(files), 'bytes': sum(f['bytes'] for f in files)}, indent=2))


if __name__ == '__main__':
    main()
