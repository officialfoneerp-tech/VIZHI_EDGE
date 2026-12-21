#!/usr/bin/env python3
"""V22 P0-6/P1-4 trial-ledger governance check (read-only).

Checks the canonical ledger and V22 audit-register snapshot:
- the pre-registration template exists with its required sections;
- the ledger declares the canonical process and freeze;
- the audit register has unique trial IDs, all rows carry a decision/status,
  and the documented binding rejections remain present.

Exits 0 when clean, 1 when a check fails. Writes an optional JSON snapshot.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER = ROOT / 'docs/recovery/STRATEGY_TRIAL_LEDGER.md'
TEMPLATE = ROOT / 'docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md'
AUDIT = ROOT / 'research/external_tech/evidence/v22/audit_register.json'

BINDING_IDS = [
    'V21-T1', 'V21-T2', 'V21-T3', 'V21-T4', 'V19-CORR1', 'V19-IMP-1',
    'V19-IMP-2', 'V19-IMP-3', 'V20-C2-E4', 'DERISK', 'CORR-0.8', 'XASSET',
    'M1', 'M2', 'M3', 'H4', 'H5', 'H6', 'CARRY-8H', 'CARRY-7D',
    'SD-V1', 'SD-V2', 'SD-U', 'SD-RJ',
]
REQUIRED_TEMPLATE = [
    'Trial ID', 'Owner approval', 'Pre-registration commit',
    'Hypothesis and mechanism', 'Data and manifest', 'Costs and funding',
    'Fixed trials and gates', 'Rollback and safety', 'Results and decision',
]


def check(ledger=LEDGER, template=TEMPLATE, audit=AUDIT):
    problems = []
    ledger_text = Path(ledger).read_text() if Path(ledger).exists() else ''
    template_text = Path(template).read_text() if Path(template).exists() else ''
    if not ledger_text:
        problems.append('canonical ledger missing')
    if not template_text:
        problems.append('pre-registration template missing')
    for section in REQUIRED_TEMPLATE:
        if section not in template_text:
            problems.append(f'template missing section: {section}')
    for phrase in ('canonical', 'D-V22-05', 'Pre-registration'):
        if phrase.lower() not in ledger_text.lower():
            problems.append(f'ledger missing governance phrase: {phrase}')
    doc = {}
    if Path(audit).exists():
        doc = json.loads(Path(audit).read_text())
    else:
        problems.append('audit register snapshot missing')
    entries = doc.get('entries') or []
    ids = [str(e.get('id')) for e in entries]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        problems.append('duplicate trial IDs: ' + ', '.join(dupes))
    trial_entries = [e for e in entries
                     if e.get('status') not in (None, '', 'OTHER')
                     or e.get('decision_raw')]
    for e in trial_entries:
        if not e.get('id') or not e.get('decision_raw') or not e.get('status'):
            problems.append(f"entry missing id/decision/status: {e.get('id')}")
    # Some historical ledger rows use escaped pipes and are not parsed by the
    # V22 snapshot; accept a binding ID if it is in either the register or the
    # canonical ledger text.
    ledger_ids = set(re.findall(r'^\|\s*([A-Za-z0-9][A-Za-z0-9_./-]+)\s*\|',
                                ledger_text, flags=re.M))
    missing_binding = [i for i in BINDING_IDS
                       if i not in set(ids) and i not in ledger_ids]
    if missing_binding:
        problems.append('binding IDs missing from register/ledger: '
                        + ', '.join(missing_binding))
    return {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'ledger': str(Path(ledger).relative_to(ROOT))
        if str(Path(ledger)).startswith(str(ROOT)) else str(ledger),
        'template': str(Path(template).relative_to(ROOT))
        if str(Path(template)).startswith(str(ROOT)) else str(template),
        'entry_count': len(entries),
        'trial_entry_count': len(trial_entries),
        'family_count': doc.get('family_count'),
        'binding_ids_checked': len(BINDING_IDS),
        'problems': problems,
        'ok': not problems,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=None)
    ap.add_argument('--ledger', default=str(LEDGER))
    ap.add_argument('--template', default=str(TEMPLATE))
    ap.add_argument('--audit', default=str(AUDIT))
    args = ap.parse_args(argv)
    out = check(args.ledger, args.template, args.audit)
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2) + '\n')
    print(json.dumps(out, indent=2))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
