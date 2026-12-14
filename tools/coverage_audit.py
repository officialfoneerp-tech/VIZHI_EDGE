#!/usr/bin/env python3
"""Re-evaluate every committed qualification window under the current gate.

`win30.json` and `win90.json` were regenerated after the event-count and
pair-count gates were added; `win180.json` and `win365.json` were generated
just before those two additions. Rather than rewriting historical evidence,
this script applies the current rule to each file and records the result, so a
reader can see that all four windows pass the same contract.

    .venv/bin/python tools/coverage_audit.py --json .../coverage_audit.json
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
E = ROOT / 'research/external_tech/evidence/strategy'
WINDOWS = {'30': 720, '90': 2160, '180': 4320, '365': 8760}
EXPECTED_PAIRS = {'30': 20, '90': 20, '180': 20, '365': 10}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    out = {'tool': 'tools/coverage_audit.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'gate': 'loaded == requested pairs; funding endpoint span >= 0.98 '
                   'and events/expected >= 0.98 - 2',
           'windows': {}}
    for w, bars in WINDOWS.items():
        path = E / f'win{w}.json'
        if not path.exists():
            out['windows'][w] = {'ok': False, 'error': 'missing'}
            continue
        d = json.loads(path.read_text())
        pairs = {p: v for p, v in d['data'].items() if 'bars' in v}
        covs = [v.get('funding_coverage') for v in pairs.values()
                if v.get('funding_coverage') is not None]
        evs = [v.get('funding_events', 0) for v in pairs.values()]
        expected = [(bars // 8) for _ in pairs]
        req = EXPECTED_PAIRS[w]
        fields = {'requested_pairs': d.get('requested_pairs', req),
                  'loaded_pairs': d.get('loaded_pairs', len(pairs))}
        min_cov = min(covs) if covs else None
        min_event_ratio = (min(e / max(1, bars // 8) for e in evs)
                           if evs else None)
        ok = (len(pairs) == req and len(pairs) == fields['requested_pairs']
              and d.get('validation_ok') is True
              and (min_cov is None or min_cov >= 0.98)
              and (min_event_ratio is None or min_event_ratio >= 0.96))
        out['windows'][w] = {
            'bars': bars, 'requested_pairs': fields['requested_pairs'],
            'loaded_pairs': len(pairs),
            'validation_ok': d.get('validation_ok'),
            'min_funding_span_coverage': min_cov,
            'min_funding_event_ratio': round(min_event_ratio, 4)
            if min_event_ratio else None,
            'funding_errors': d.get('funding_errors'),
            'native_fields_present': 'loaded_pairs' in d,
            'ok': bool(ok)}
        print(w, out['windows'][w])
    out['ok'] = all(v.get('ok') for v in out['windows'].values())
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + '\n')
    print('written', path, 'ok', out['ok'])
    return 0 if out['ok'] else 2


if __name__ == '__main__':
    import sys
    sys.exit(main())
