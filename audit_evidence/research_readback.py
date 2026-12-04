"""Recompute descriptive arithmetic from committed trade rows, without replaying."""
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs/recovery'


def read(name):
    return json.loads((DOCS / f'{name}.json').read_text())


def metrics(values):
    n = len(values)
    total = math.fsum(values)
    gross_win = math.fsum(x for x in values if x > 0)
    gross_loss = -math.fsum(x for x in values if x < 0)
    return dict(n=n, total_r=total, exp_r=total / n if n else None,
                profit_factor=gross_win / gross_loss if gross_loss else None)


def adaptive(artifact):
    data = read(artifact)
    trades = data['trades']
    values = defaultdict(list)
    for trade in trades:
        values[trade['pair']].append(trade['r'])
    by_pair = {pair: metrics(rows) for pair, rows in values.items()}
    base = metrics([t['r'] for t in trades])
    ranks = sorted(values, key=lambda pair: by_pair[pair]['total_r'], reverse=True)
    excluded = set(ranks[:2])
    top_r = math.fsum(by_pair[pair]['total_r'] for pair in excluded)
    positive_pair_r = math.fsum(m['total_r'] for m in by_pair.values() if m['total_r'] > 0)
    split = sorted(trades, key=lambda t: datetime.fromisoformat(t['entry_dt']))
    split = [split[:len(split) // 2], split[len(split) // 2:]]
    return {'all': base, 'top_two': ranks[:2], 'top_two_net_pct': 100 * top_r / base['total_r'],
            'top_two_positive_pct': 100 * top_r / positive_pair_r,
            'without_top_two': metrics([t['r'] for t in trades if t['pair'] not in excluded]),
            'without_bnb': metrics([t['r'] for t in trades if not t['pair'].startswith('BNB/')]),
            'same_pair_sensitivity': {p: metrics([t['r'] for t in trades if t['pair'] != p])
                                      for p in ranks},
            'chronological_trade_count_halves': [metrics([t['r'] for t in half]) for half in split],
            'by_pair': by_pair,
            'scenarios': {k: {x: v[x] for x in ('return_pct', 'max_drawdown_pct', 'closed')}
                          for k, v in data['scenarios'].items()}}


def main():
    files = ['adaptive_root_binance_8x12000', 'adaptive_root_binance_8x3000',
             'adaptive_root_gate_8x3000']
    folds = read('adaptive_walkforward_unseen')
    metals = read('gold_oil_halves')
    out = {'adaptive': {name: adaptive(name) for name in files},
           'walkforward': [{'fold': f['fold'], 'trades': f['trades'],
                            'profiles': {k: (p['return_pct'], p['max_drawdown_pct'])
                                         for k, p in f['profiles'].items()}}
                           for f in folds['folds']],
           'gold_oil': [{k: r[k] for k in ('venue', 'symbol', 'n', 'tot_r', 'pf',
                                          'halves', 'doubled_cost')}
                        for r in metals['instruments']],
           'cross_asset': read('cross_asset_portfolio'),
           'holdout': read('holdout_eval')}
    assert out['adaptive'][files[0]]['all']['n'] == 126
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
