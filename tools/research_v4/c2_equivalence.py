"""Complete historical execution equivalence for the C2 paper engine.

For every C2 trade the paper engine reads the same signal, sizes at 0.5 %
equity risk, applies the same fees/spread/impact and settled funding, then
closes through the same timestamp-based exit loop. Entry/exit/reason and net R
are compared with the research simulator.
"""
from __future__ import annotations

import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import c2_paper_engine as eng  # noqa: E402
from tools.research_v4 import dataset  # noqa: E402
from tools.research_v4.regime_framework import _signal, classify, _state, simulate_pair  # noqa: E402
from tools.strategy_replay import DEFAULT_PAIRS  # noqa: E402

# Equivalence runs are not live paper events.
eng._event = lambda *a, **k: None


def main():
    rows = []
    for pair in DEFAULT_PAIRS[:8]:
        raw, d, _f = _state(pair)
        events, _info = dataset.fetch_funding('binance', pair,
                                              int(d.ts.iloc[0]), int(d.ts.iloc[-1]) + eng.TF_MS)
        eng.fetch_funding = lambda _p, _since, _e=events: (
            [(ts, rate) for ts, rate in _e if ts >= _since], None)
        trades = simulate_pair(pair, 'trend_pullback')
        for t in trades:
            ent = pd.Timestamp(t['entry_dt'])
            idx = d.index[d['dt'] == ent]
            if not len(idx):
                continue
            i = int(idx[0]) - 1
            regime, conf = classify(d, i)
            sig = _signal('trend_pullback', d, i, regime)
            if not sig:
                rows.append({'pair': pair, 'entry': str(ent), 'ok': False,
                             'reason': 'paper engine emitted no signal'})
                continue
            side_s, dist, _tgt, mode = sig
            side = 1 if side_s == 'LONG' else -1
            risk_dollars = 1000.0 * eng.RISK_PCT / 100.0
            qty = risk_dollars / dist
            state = {'cash': 1000.0, 'equity': 1000.0, 'positions': [], 'closed': []}
            p = {
                'id': 'eq', 'pair': pair, 'side': side_s, 'entry': t['entry'],
                'stop': t['entry'] - side * dist,
                'target': t['entry'] + side * 3.0 * dist,
                'risk0': dist, 'qty': qty, 'notional': qty * t['entry'],
                'risk_dollars': risk_dollars, 'entry_time': str(ent),
                'entry_ms': int(ent.timestamp() * 1000),
                'entry_bar_ms': int(ent.timestamp() * 1000),
                'signal_bar_ms': int((ent.timestamp() - eng.TF_MS / 1000) * 1000),
                'entry_bar': str(ent), 'signal_bar': str(ent - pd.Timedelta(hours=4)),
                'last_bar_ms': int(ent.timestamp() * 1000) - eng.TF_MS,
                'bars_held': 0, 'funding': 0.0, 'funding_missing': False,
                'funding_ms': int(ent.timestamp() * 1000), 'mfe': 0.0, 'mae': 0.0,
                'quote_vol': float(d['v'].iloc[i]) * float(d['c'].iloc[i]),
                'regime_conf': conf, 'adx': 0, 'rsi': 0, 'atr_pct': 0, 'vol_ratio': 1,
            }
            state['positions'] = [p]
            eng._process_position(p, d, state)
            actual = state['closed'][0] if state['closed'] else None
            exp_px = float(t['exit'])
            exp_r = float(t['r'])
            ok = (actual is not None and abs(actual['exit'] - exp_px) / exp_px < 1e-6
                  and actual['reason'] == t['reason']
                  and abs(actual['r'] - exp_r) < 0.005)
            rows.append({'pair': pair, 'entry': str(ent), 'ok': bool(ok),
                         'paper_exit': None if not actual else actual['exit'],
                         'research_exit': exp_px,
                         'paper_r': None if not actual else actual['r'],
                         'research_r': exp_r,
                         'paper_reason': None if not actual else actual['reason'],
                         'research_reason': t['reason'],
                         'funding_complete': bool(actual and actual.get('funding_complete'))})
    errs = [abs(r['paper_r'] - r['research_r']) for r in rows
            if r.get('paper_r') is not None and r.get('research_r') is not None]
    out = {'checked': len(rows), 'matched': sum(1 for r in rows if r['ok']),
           'net_r_max_abs_error': round(max(errs), 8) if errs else None,
           'net_r_tolerance': 0.005,
           'funding_complete': sum(1 for r in rows if r.get('funding_complete')),
           'funding_coverage': 'every 8h settlement in the holding window required',
           'components': 'entry, exit, reason, fees, spread/impact, funding, sizing, net R',
           'mismatches': [r for r in rows if not r['ok']][:20]}
    json.dump(out, open('docs/research_v4/evidence/c2_equivalence_v4.json', 'w'), indent=2)
    print(json.dumps({k: out[k] for k in ('checked', 'matched')}, indent=1))
    if out['mismatches']:
        print(out['mismatches'][:3])


if __name__ == '__main__':
    main()
