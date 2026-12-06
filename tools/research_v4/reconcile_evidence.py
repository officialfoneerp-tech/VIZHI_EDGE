"""Reconcile the report's headline numbers with the raw evidence JSONs.

Every check names the artifact, the path inside it, the value the plan/ledger
states, and a tolerance. The script fails if any stated value no longer matches
the artifact. It does not parse prose; it proves the numbers the prose is based
on are still the numbers in the evidence.

    python -m tools.research_v4.reconcile_evidence \
        --json docs/research_v4/evidence/reconciliation_v4.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EV = os.path.join(ROOT, 'docs/research_v4/evidence')

# (label, artifact, path, stated, tolerance)
CHECKS = [
    ('H8 combined PF', 'crypto_trend_v4_fixed.json', ('combined', 'pf'), 1.1111, 0.001),
    ('H8 combined n', 'crypto_trend_v4_fixed.json', ('combined', 'n'), 1384, 0),
    ('H8 validation PF', 'crypto_trend_v4_fixed.json', ('by_window', 'validation', 'pf'), 1.1701, 0.001),
    ('H8 holdout PF', 'crypto_trend_v4_fixed.json', ('by_window', 'holdout', 'pf'), 1.0647, 0.001),
    ('H8 pre2022 PF', 'crypto_trend_pre2022_fixed.json', ('combined', 'pf'), 1.208, 0.001),
    ('H8 pre2022 n', 'crypto_trend_pre2022_fixed.json', ('combined', 'n'), 1138, 0),
    ('H8 Gate PF', 'crypto_trend_gate_v4_fixed.json', ('combined', 'pf'), 1.2284, 0.001),
    ('H14 independent PF', 'crypto_trend_full_pre2022_fixed_v4.json', ('policies', 'base_quality', 'metrics', 'pf'), 1.0809, 0.001),
    ('H15 independent PF', 'crypto_trend_vol_ema_pre2022_fixed_v4.json', ('policies', 'base_quality', 'metrics', 'pf'), 1.0782, 0.001),
    ('H1 adaptive DD', 'h1_vol_target_adaptive_v4.json', ('vol_target', 'vol_target_scaled_to_10dd', 'max_drawdown_pct'), 11.076, 0.01),
    ('H1 crypto DD', 'h1_vol_target_crypto_fixed_v4.json', ('vol_target', 'vol_target_scaled_to_10dd', 'max_drawdown_pct'), 11.689, 0.01),
    ('H5 BE1R validation R', 'h5_break_even_v4.json', ('variants', 'break_even_1R', 'validation', 'total_r'), -22.961, 0.01),
    ('H5 removed validation R', 'h5_break_even_v4.json', ('variants', 'break_even_removed', 'validation', 'total_r'), -25.755, 0.01),
    ('Adaptive validation R', 'adaptive_failure_v4.json', ('by_window', 'validation', 'total_r'), -25.755, 0.01),
    ('Adaptive validation PF', 'adaptive_failure_v4.json', ('by_window', 'validation', 'pf'), 0.565, 0.001),
    ('Adaptive top2 share', 'adaptive_failure_v4.json', ('top2_share_pct',), 227.8, 0.1),
    ('PAXG executable PF', 'gold_oil_executable_summary_v4.json', ('instruments', 0, 'pf'), 2.642, 0.001),
    ('PAXG executable n', 'gold_oil_executable_summary_v4.json', ('instruments', 0, 'n'), 33, 0),
    ('Gate XAU covered n', 'gold_oil_executable_summary_v4.json', ('instruments', 3, 'n'), 5, 0),
    ('H9 combined PF', 'trend_book_fixed_v4.json', ('combined', 'no_brake', 'pf'), 1.1804, 0.001),
    ('H9 ladder DD', 'trend_book_fixed_v4.json', ('combined', 'risk_ladder_10dd', 'max_drawdown_pct'), 8.871, 0.01),
    ('H8 1h +1R losers', 'h8_path_audit_v4.json', ('losses_reached_1r_before_stop',), 371, 0),
    ('H16 unseen PF', 'h8_variants_unseen_v4.json', ('variants', 'vol_stop', 'pf'), 1.0255, 0.001),
    ('H17 unseen PF', 'h8_variants_unseen_v4.json', ('variants', 'failure_exit', 'pf'), 0.9091, 0.001),
    ('H18 unseen PF', 'h8_variants_unseen_v4.json', ('variants', 'partial', 'pf'), 0.9414, 0.001),
    ('H12 cooldown stress DD', 'h12_validation_v4.json', ('sources', 'drawdown_policy_fresh.json', 'configs', 'double_risk_~20dd', 'cooldown_resume', 'max_drawdown_pct'), 14.928, 0.01),
    ('H12 ladder stress DD', 'h12_validation_v4.json', ('sources', 'drawdown_policy_fresh.json', 'configs', 'double_risk_~20dd', 'ladder', 'max_drawdown_pct'), 11.187, 0.01),
    ('C2 unseen PF', 'regime_unseen_v4.json', ('results', 'trend_pullback', 'pf'), 1.2454, 0.001),
    ('C2 unseen monthly win', 'regime_unseen_v4.json', ('results', 'trend_pullback', 'monthly', 'monthly_win_pct'), 81.25, 0.01),
    ('C2 unseen DD', 'regime_unseen_v4.json', ('results', 'trend_pullback', 'monthly', 'portfolio', 'max_drawdown_pct'), 13.045, 0.01),
    ('C1 unseen PF', 'regime_unseen_v4.json', ('results', 'range_meanrev', 'pf'), 0.6525, 0.001),
    ('C2 dev PF', 'regime_dev_v4.json', ('results', 'trend_pullback', 'pf'), 1.0993, 0.001),
    ('C2 dev n', 'regime_dev_v4.json', ('results', 'trend_pullback', 'n'), 833, 0),
    ('C2 dev DD', 'regime_dev_v4.json', ('results', 'trend_pullback', 'monthly', 'portfolio', 'max_drawdown_pct'), 11.847, 0.01),
    ('C2-A unseen2 PF', 'c2_unseen2_adx_cap35_v4.json', ('results', 'trend_pullback', 'pf'), 1.2317, 0.001),
]


def get(obj, path):
    for p in path:
        obj = obj[p]
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args()
    checks = []
    failed = []
    for label, name, path, stated, tol in CHECKS:
        actual = get(json.load(open(os.path.join(EV, name))), path)
        ok = abs(float(actual) - float(stated)) <= float(tol)
        checks.append({'claim': label, 'artifact': name, 'path': list(path),
                       'stated': stated, 'actual': actual, 'ok': ok})
        if not ok:
            failed.append(label)
    out = {'checks': checks, 'passed': len(checks) - len(failed),
           'failed': failed, 'verdict': 'RECONCILED' if not failed else 'MISMATCH'}
    json.dump(out, open(args.json, 'w'), indent=2)
    print(json.dumps(out, indent=2))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
