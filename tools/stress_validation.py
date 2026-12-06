"""Stress validation: doubled costs, walk-forward folds, block bootstrap.

Uses the same funded trade stream as the strategy matrix. No new signals, no
parameter search: this asks whether the *existing* trades survive costs,
time order and sampling uncertainty.

    .venv/bin/python tools/stress_validation.py --strategies adaptive,supply_demand
"""
import argparse
import json
import os
import random
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from strategy_matrix import metrics  # noqa: E402


def double_cost(t, fee=0.0007):
    extra = (float(t['entry']) + float(t['exit'])) * fee / float(t['risk0'])
    return {**t, 'r': float(t['r']) - extra, 'double_cost_extra_r': extra}


def walk_forward(trades, folds=4):
    n = len(trades)
    out = []
    for k in range(1, folds + 1):
        cut = int(n * k / (folds + 1))
        part = trades[:cut]
        m = metrics(part)
        out.append({'fold': k, 'through_trade': cut, 'n': len(part),
                    'expectancy': round(m['exp'], 6) if m else None,
                    'pf': round(m['pf'], 4) if m else None,
                    'net': round(m['tot'], 4) if m else None,
                    'note': None if m else 'no trades in fold'})
    return out


def bootstrap(trades, rounds=1000, block=5, seed=7):
    rng = random.Random(seed)
    n = len(trades)
    if n < block * 2:
        return None
    exps, pfs, dds = [], [], []
    for _ in range(rounds):
        seq = []
        while len(seq) < n:
            start = rng.randrange(0, n - block + 1)
            seq += trades[start:start + block]
        seq = seq[:n]
        m = metrics(seq)
        exps.append(m['exp']); pfs.append(m['pf']); dds.append(m['maxdd'])
    exps.sort(); pfs.sort(); dds.sort()

    def q(xs, p):
        return xs[min(len(xs) - 1, int(len(xs) * p))]
    return {'rounds': rounds, 'block': block,
            'exp_p05': round(q(exps, .05), 6), 'exp_p50': round(q(exps, .50), 6),
            'exp_p95': round(q(exps, .95), 6),
            'pf_p05': round(q(pfs, .05), 4), 'pf_p50': round(q(pfs, .50), 4),
            'dd_p05': round(q(dds, .05), 4), 'dd_p50': round(q(dds, .50), 4),
            'prob_exp_le_0': round(sum(1 for x in exps if x <= 0) / len(exps), 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--trades', default='docs/recovery/backtest_crypto_20pairs_funding.json')
    ap.add_argument('--strategies', default='adaptive,supply_demand,supply_demand_v2')
    ap.add_argument('--rounds', type=int, default=1000)
    ap.add_argument('--json', default='/tmp/ve/stress_validation.json')
    args = ap.parse_args()
    d = json.load(open(args.trades))
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'source': args.trades, 'strategies': {}}
    for name in [s.strip() for s in args.strategies.split(',') if s.strip()]:
        v = (d.get('strategies') or {}).get(name)
        if not v:
            continue
        tr = sorted(v['trades'], key=lambda t: (str(t['dt']), str(t.get('pair'))))
        tr2 = [double_cost(t) for t in tr]
        base = metrics(tr)
        dbl = metrics(tr2)
        wf = walk_forward(tr2, 4)
        bs = bootstrap(tr2, args.rounds)
        # Small or empty streams are a normal research state (a new paper book
        # has 0-10 trades). Report them instead of crashing on bs=None.
        skipped = None if bs is not None else (
            f'n={len(tr)} < 2*block={2 * 5}')
        out['strategies'][name] = {'n': len(tr), 'base': base,
                                   'doubled_cost': dbl, 'walk_forward': wf,
                                   'bootstrap': bs,
                                   'bootstrap_skipped': skipped}
        if base is None or dbl is None:
            out['strategies'][name]['skipped'] = 'no closed trades'
            print(f'{name:18} n=  0 skipped (no closed trades)')
            continue
        bs_txt = (f"p05={bs['exp_p05']:+.4f} p(exp<=0)={bs['prob_exp_le_0']:.2f}"
                  if bs else f"p05=n/a ({skipped})")
        print(f"{name:18} n={len(tr):3d} base={base['exp']:+.4f}R "
              f"double={dbl['exp']:+.4f}R PF={dbl['pf']:.2f} bootstrap_{bs_txt}")
        print('  folds', [(x['n'], x['expectancy']) for x in wf])
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
