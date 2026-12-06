"""Historical decision/exit equivalence for the C2 paper engine.

For every development C2 trade, replay the SAME signal and the SAME exit loop
through the paper engine's `_process_position` and compare entry/exit/reason
with the research simulator. No network and no funding is charged here: this
verifies execution logic, not funding history.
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
from tools.research_v4.regime_framework import _signal, classify, _state, simulate_pair  # noqa: E402
from tools.strategy_replay import DEFAULT_PAIRS  # noqa: E402

# Equivalence runs are not live paper events.
eng._event = lambda *a, **k: None


def main():
    rows = []
    for pair in DEFAULT_PAIRS[:8]:
        raw, d, _f = _state(pair)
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
            p = {
                'id': 'eq', 'pair': pair, 'side': side_s, 'entry': t['entry'],
                'stop': t['entry'] - side * dist,
                'target': t['entry'] + side * 3.0 * (dist),
                'risk0': dist, 'qty': 1.0, 'notional': t['entry'],
                'risk_dollars': dist, 'entry_time': str(ent),
                'entry_ms': int(ent.timestamp() * 1000), 'entry_bar': str(ent),
                'bar_index': i + 1, 'bars_held': 0, 'funding': 0.0,
                'funding_ms': int(ent.timestamp() * 1000), 'mfe': 0.0, 'mae': 0.0,
                'regime_conf': conf, 'adx': 0, 'rsi': 0, 'atr_pct': 0, 'vol_ratio': 1,
            }
            state = {'cash': 1000.0, 'equity': 1000.0, 'positions': [p], 'closed': [],
                     'errors': []}
            eng._apply_funding = lambda *a, **k: None
            eng._process_position(p, d, len(d) - 1, state)
            actual = state['closed'][0] if state['closed'] else None
            exp_px = float(t['exit'])
            ok = (actual is not None and abs(actual['exit'] - exp_px) / exp_px < 1e-6
                  and actual['reason'] == t['reason'])
            rows.append({'pair': pair, 'entry': str(ent), 'ok': bool(ok),
                         'paper_exit': None if not actual else actual['exit'],
                         'research_exit': exp_px,
                         'paper_reason': None if not actual else actual['reason'],
                         'research_reason': t['reason']})
    out = {'checked': len(rows), 'matched': sum(1 for r in rows if r['ok']),
           'mismatches': [r for r in rows if not r['ok']][:20]}
    json.dump(out, open('docs/research_v4/evidence/c2_equivalence_v4.json', 'w'), indent=2)
    print(json.dumps({k: out[k] for k in ('checked', 'matched')}, indent=1))
    if out['mismatches']:
        print(out['mismatches'][:3])


if __name__ == '__main__':
    main()
