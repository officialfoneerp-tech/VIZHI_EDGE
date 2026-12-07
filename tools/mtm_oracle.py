"""Independent reconciliation oracle for `tools/portfolio_mtm.py` (V6).

Reads the per-trade ledger dumped by the engine (`--dump-ledger`) and re-derives
the accounting from scratch, without importing the engine's loop:

1. cash identity      : final cash = 1 + sum(risk_amount * r)
2. sizing rule        : risk_amount = risk_fraction * basis_at_entry
3. replay convention  : fixed-fraction replay (product in exit order)
                        = final + basis_effect + order_effect, exactly
4. decomposition      : replay_error = basis_effect + order_effect

A failure in (1) or (2) is an accounting or sizing defect. A non-zero value in
(3)/(4) is the documented difference between sizing at ENTRY on a live equity
(with overlapping trades) and compounding f*R in EXIT order; it is explained,
not hidden.

    .venv/bin/python tools/portfolio_mtm.py --family h8 --risk 0.0025 \
        --no-bootstrap --dump-ledger /tmp/h8_ledger.json --json /tmp/h8.json
    .venv/bin/python tools/mtm_oracle.py --ledger /tmp/h8_ledger.json \
        --result /tmp/h8.json --json evidence/mtm_oracle_h8.json
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np


def check_level(rows, level):
    rows = sorted(rows, key=lambda x: x['exit_bar'])
    risk = float(level['risk_frac'])
    pnl = np.array([float(x['pnl']) for x in rows], float)
    r = np.array([float(x['r']) for x in rows], float)
    amt = np.array([float(x['risk_amount']) for x in rows], float)
    basis = np.array([float(x['basis_at_entry']) for x in rows], float)
    final = float(level['final_equity'])
    cash = float(level['realized_cash'])

    identity_error = float(cash - (1.0 + pnl.sum()))
    sizing_error = float(np.max(np.abs(amt - risk * basis))) if len(rows) else 0.0
    replay = float(np.prod(1.0 + risk * r)) if len(rows) else 1.0
    basis_effect = float(((amt - risk) * r).sum())
    replay_error = final - replay
    order_effect = replay_error - basis_effect
    engine_oracle = level.get('oracle') or {}
    return {
        'trades': int(len(rows)),
        'risk_frac': risk,
        'final_equity': final,
        'realized_cash': cash,
        'identity_error': identity_error,
        'sizing_rule_error_max': sizing_error,
        'replay': replay,
        'replay_error': replay_error,
        'basis_effect': basis_effect,
        'order_effect': order_effect,
        'decomposition_error': float(
            abs(replay_error - (basis_effect + order_effect))),
        'engine_fields_agree': {
            'identity': abs(identity_error - float(
                engine_oracle.get('ledger_identity_error', identity_error))) < 1e-9,
            'replay': abs(replay_error - float(
                engine_oracle.get('replay_error', replay_error))) < 1e-9,
            'basis_effect': abs(basis_effect - float(
                engine_oracle.get('basis_effect_pnl', basis_effect))) < 1e-9,
        },
        'trades_with_unrealised_at_entry': int(
            (np.abs(np.array([float(x['equity_at_entry']) for x in rows]) - np.array(
                [float(x['cash_at_entry']) for x in rows])) > 1e-12).sum()),
        'pass': bool(abs(identity_error) < 1e-9 and sizing_error < 1e-9),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--ledger', required=True)
    ap.add_argument('--result', required=True)
    ap.add_argument('--json', default='/tmp/ve/mtm_oracle.json')
    args = ap.parse_args(argv)
    led = json.load(open(args.ledger))
    res = json.load(open(args.result))['result']['mtm']
    out = {'family': led.get('family'), 'sizing': led.get('sizing'),
           'levels': {}}
    for key, rows in led['levels'].items():
        if not rows:
            continue
        level = res['levels'][key]
        out['levels'][key] = check_level(rows, level)
    ok = all(v['pass'] for v in out['levels'].values())
    out['pass'] = ok
    for k, v in out['levels'].items():
        print(f"{k}: trades={v['trades']} identity_err={v['identity_error']:.1e} "
              f"sizing_err={v['sizing_rule_error_max']:.1e} "
              f"replay_err={v['replay_error']:+.6f} = basis "
              f"{v['basis_effect']:+.6f} + order {v['order_effect']:+.6f} "
              f"PASS={v['pass']}")
    json.dump(out, open(args.json, 'w'), indent=2)
    print('written', args.json, 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
