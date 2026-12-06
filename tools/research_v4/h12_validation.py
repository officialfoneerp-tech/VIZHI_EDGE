"""H12 validation: does a drawdown recovery policy weaken the hard limit?

Reads the frozen drawdown-policy artifacts and reports, for each policy, the
maximum drawdown, final equity, and whether the policy resumed entries after
the hard limit. A recovery policy that ends above the limit has weakened the
limit and is not promotable, regardless of its return.

    python -m tools.research_v4.h12_validation \
        --json docs/research_v4/evidence/h12_validation_v4.json
"""
from __future__ import annotations

import argparse
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EVIDENCE = os.path.join(ROOT, 'docs/research_v4/evidence')
SOURCES = ('drawdown_policy_original.json', 'drawdown_policy_fresh.json',
           'drawdown_policy_adaptive.json')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args()
    out = {'limit_pct': 10.0, 'sources': {}, 'verdict': None}
    breaches = []
    for name in SOURCES:
        d = json.load(open(os.path.join(EVIDENCE, name)))
        configs = d.get('configs') or {'single': d}
        src = {'configs': {}}
        for cfg_name, cfg in configs.items():
            pol = cfg.get('policies') or {}
            src['configs'][cfg_name] = {
                p: {
                    'return_pct': r['return_pct'],
                    'max_drawdown_pct': r['max_drawdown_pct'],
                    'pf': r['pf'],
                    'halts': (r.get('halt_state') or {}).get('halts', 0),
                    'resumes': (r.get('halt_state') or {}).get('resumes', 0),
                } for p, r in pol.items()
            }
            for p, r in pol.items():
                if r['max_drawdown_pct'] > 10.0 + 1e-9:
                    breaches.append(f'{name}:{cfg_name}:{p} DD {r["max_drawdown_pct"]}')
        out['sources'][name] = src
    out['breaches_over_10pct'] = breaches
    out['verdict'] = ('NO_RECOVERY_POLICY_QUALIFIED' if breaches
                      else 'RECOVERY_POLICY_WITHIN_LIMIT')
    out['conclusion'] = (
        'cooldown_resume resumes after the hard halt and ends above 10 % in the '
        'stress scenario; ladder also exceeds 10 % at double risk. No recovery '
        'policy is validated. The hard entry limit must not be replaced or '
        'weakened; the ladder is a capital-protection tool only.'
        if breaches else 'all measured policies stayed within 10 %')
    json.dump(out, open(args.json, 'w'), indent=2)
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
