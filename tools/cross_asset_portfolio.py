"""Does adding gold/oil to Adaptive improve the book, or just add trades?

Adaptive is the only crypto family with positive replay evidence and gold/oil is
the only other candidate that survives doubled costs. They trade different
assets on different venues, so the obvious portfolio question is whether
putting both on one risk budget improves the risk-adjusted result or merely
doubles the trade count.

This is allocation work: no entry rule, parameter or universe is touched. Both
books keep their own fixed rules and their own costs; only the shared equity,
slots and stop-risk cap are joint.

Pre-registered: profiles `production` (3 %) and `adaptive_conservative_v1`
(0.5 %/3 slots); 1R = each trade's own stop distance; fees and funding already
inside each R; realized-only equity (no mark-to-market), because the metals
trades come from 4h candles that are not cached at the same bar clock as the
crypto ones. Realized-only drawdown is therefore a *lower bound* and is applied
identically to all three arms.

    .venv/bin/python tools/cross_asset_portfolio.py \
        --adaptive docs/recovery/adaptive_root_binance_8x12000.json \
        --metals  /tmp/ve/gold_oil_trades.json
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

import yaml  # noqa: E402

from core.risk_profiles import portfolio_kwargs  # noqa: E402

PROFILES = ('production', 'adaptive_conservative_v1')


def _load_adaptive(path):
    d = json.load(open(path))
    out = []
    for t in d.get('trades') or []:
        if not t.get('entry_dt') or t.get('risk0') is None:
            continue
        out.append({'pair': t['pair'], 'strategy': 'adaptive',
                    'side': t['side'], 'r': float(t['r']),
                    'risk0': float(t['risk0']), 'entry': float(t['entry']),
                    'entry_dt': t['entry_dt'], 'dt': t['dt'],
                    'exit_available_dt': t.get('exit_available_dt', t['dt'])})
    return out


def _load_metals(path):
    d = json.load(open(path))
    out = []
    for t in d.get('trades') or []:
        if not t.get('entry_dt') or not t.get('risk0'):
            continue
        out.append({'pair': t['pair'], 'strategy': 'gold_oil',
                    'side': 'LONG' if int(t['side']) > 0 else 'SHORT',
                    'r': float(t['r']), 'risk0': float(t['risk0']),
                    'entry': float(t['entry']), 'entry_dt': t['entry_dt'],
                    'dt': str(t['dt']),
                    'exit_available_dt': t.get('exit_available_dt', str(t['dt']))})
    return out


def _run(trades, cfg, profile):
    from portfolio_sim import simulate
    out = simulate(trades, require_complete_data=False,
                   **portfolio_kwargs(profile, cfg))
    return {'return_pct': out['return_pct'],
            'max_drawdown_pct': out['max_drawdown_pct'],
            'closed': out['closed'],
            'rejected': out['rejected']}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--adaptive', default='docs/recovery/adaptive_root_binance_8x12000.json')
    ap.add_argument('--metals', default='/tmp/ve/gold_oil_trades.json')
    ap.add_argument('--json', default='/tmp/ve/cross_asset_portfolio.json')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    adaptive = _load_adaptive(args.adaptive)
    metals = _load_metals(args.metals)
    if not adaptive or not metals:
        print('need both books to compare')
        return 2
    # Like-for-like: every arm is restricted to the window both books cover.
    # Comparing a 6-month crypto arm with a 21-month metals arm would attribute
    # calendar differences to diversification.
    import pandas as pd
    a_lo = min(pd.Timestamp(t['entry_dt']) for t in adaptive)
    a_hi = max(pd.Timestamp(t['exit_available_dt']) for t in adaptive)
    m_lo = min(pd.Timestamp(t['entry_dt']) for t in metals)
    m_hi = max(pd.Timestamp(t['exit_available_dt']) for t in metals)
    lo, hi = max(a_lo, m_lo), min(a_hi, m_hi)

    def _clip(trades):
        return [t for t in trades
                if lo <= pd.Timestamp(t['entry_dt'])
                and pd.Timestamp(t['exit_available_dt']) <= hi]

    adaptive, metals = _clip(adaptive), _clip(metals)
    if not adaptive or not metals:
        print(f'no common window ({lo} .. {hi})')
        return 2
    arms = {'adaptive_only': adaptive, 'metals_only': metals,
            'combined': adaptive + metals}
    result = {'generated': datetime.now(timezone.utc).isoformat(),
              'common_window': [str(lo), str(hi)],
              'source_trades': {'adaptive': len(adaptive), 'metals': len(metals)},
              'mtm': False,
              'note': 'realized-only equity; drawdown is a lower bound, same for every arm',
              'profiles': {}}
    for profile in PROFILES:
        row = {}
        for name, trades in arms.items():
            row[name] = _run(trades, cfg, profile)
            r = row[name]
            r['return_per_dd'] = (round(r['return_pct'] / r['max_drawdown_pct'], 3)
                                  if r['max_drawdown_pct'] else None)
        result['profiles'][profile] = row
        print(f"[{profile}] " + ' | '.join(
            f"{n}: {v['return_pct']:+.2f}% DD{v['max_drawdown_pct']:.2f}% "
            f"({v['closed']} closed, R/DD {v['return_per_dd']})"
            for n, v in row.items()))
    # Mechanical verdict: combined must beat the better single book per profile.
    verdicts = {}
    for profile, row in result['profiles'].items():
        best_single = max(row['adaptive_only']['return_per_dd'] or -99,
                          row['metals_only']['return_per_dd'] or -99)
        verdicts[profile] = ('COMBINED_BETTER'
                             if (row['combined']['return_per_dd'] or -99) > best_single
                             else 'COMBINED_NOT_BETTER')
    result['verdict'] = verdicts
    print(json.dumps(verdicts, indent=1))
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(result, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
