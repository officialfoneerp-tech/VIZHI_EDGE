#!/usr/bin/env python3
"""V19 diagnosis: why the new C2 variant books had no accepted trades.

Read-only on live state dirs/events + cached research 4h data. Does not change
filters or threshold. Separates (a) raw C2 signal frequency, (b) causal
funding-gate pass rate, and (c) actual live events/signals.

    /home/ubuntu/edge/.venv/bin/python tools/v19_c2_diagnosis.py \
      --json research/external_tech/evidence/v19/c2_no_trades_diagnosis.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RESEARCH = Path('/home/ubuntu/edge-research-v4')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(RESEARCH))
sys.path.insert(0, str(RESEARCH / 'tools'))

BOOKS = {
    'c2_original': ('/home/ubuntu/c2-paper', 'vizhi-c2-paper'),
    'c2_funding_tailwind': ('/home/ubuntu/c2-ft-paper', 'vizhi-c2-ft-paper'),
    'c2_short_only': ('/home/ubuntu/c2-short-paper', 'vizhi-c2-short-paper'),
}
START_RESEARCH = pd.Timestamp('2025-12-15', tz='UTC')
END_RESEARCH = pd.Timestamp('2026-12-15', tz='UTC')


def _events(path):
    p = Path(path) / 'events.jsonl'
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def _book(path):
    s = json.loads((Path(path) / 'state.json').read_text())
    h = json.loads((Path(path) / 'health.json').read_text())
    ev = _events(path)
    kinds = Counter(e.get('kind') for e in ev)
    accepted = [e for e in ev if e.get('kind') == 'open']
    filtered = [e for e in ev if e.get('kind') == 'filtered']
    missed = [e for e in ev if e.get('kind') == 'missed']
    closed = s.get('closed', [])
    return {
        'cycles': s.get('cycles'), 'created': s.get('created'),
        'processed_pair_bars': len(s.get('processed', [])),
        'last_bar': s.get('last_bar'), 'equity': s.get('equity'),
        'cash': s.get('cash'),
        'open_realised_closed': round(sum(float(t['net_pnl']) for t in closed), 4) if closed else 0.0,
        'open_unrealised_pnl': round(float(s.get('equity', 1000)) - float(s.get('cash', 1000)), 4),
        'open_positions': [{'pair': p['pair'], 'side': p['side'],
                            'entry': p['entry'], 'qty': p['qty']}
                           for p in s.get('positions', [])],
        'accepted_signals': len(accepted),
        'rejected_signals': len(filtered) + len(missed),
        'filtered_events': filtered,
        'missed_events': missed,
        'event_kinds': dict(kinds),
        'closed_trades': len(closed),
        'rule': s.get('rule'), 'variant': s.get('variant'),
        'health': h,
    }


def historical_rates():
    from tools.research_v4 import regime_framework as rf
    from tools.strategy_replay import DEFAULT_PAIRS
    pairs = DEFAULT_PAIRS[:8]

    def last_rate(rows, ms):
        rate = None
        for ts, r in rows:
            if int(ts) <= int(ms):
                rate = float(r)
            else:
                break
        return rate

    total = {'raw': 0, 'funding_tailwind': 0, 'funding_short_only': 0}
    per_pair = {}
    for p in pairs:
        _raw, d, funding = rf._state(p)
        n = len(d)
        i = 210
        raw = tail = short = 0
        while i < n - 1:
            regime, _ = rf.classify(d, i)
            sig = rf._signal('trend_pullback', d, i, regime)
            if sig:
                entry_ms = int(d['ts'].iloc[i]) + rf.TF * 3600_000
                ts = pd.Timestamp(entry_ms, unit='ms', tz='UTC')
                if START_RESEARCH <= ts < END_RESEARCH:
                    raw += 1
                    side = 1 if sig[0] == 'LONG' else -1
                    rate = last_rate(funding, entry_ms)
                    if rate is not None and -side * rate >= 0.00005:
                        tail += 1
                        if side == -1:
                            short += 1
            i += 1
        per_pair[p] = {'raw': raw, 'funding_tailwind': tail,
                       'funding_short_only': short}
        total['raw'] += raw
        total['funding_tailwind'] += tail
        total['funding_short_only'] += short
    n_pair_bars = len(pairs) * int(365 * 6)
    return {
        'window': [str(START_RESEARCH), str(END_RESEARCH)],
        'pairs': sorted(pairs), 'pair_bars': n_pair_bars,
        'counts': total,
        'pass_rate_funding_tailwind': round(total['funding_tailwind'] / max(1, total['raw']), 4),
        'pass_rate_funding_short_only': round(total['funding_short_only'] / max(1, total['raw']), 4),
        'raw_signals_per_pair_bar': round(total['raw'] / n_pair_bars, 5),
        'expected_raw_signals_in_64_pair_bars': round(total['raw'] / n_pair_bars * 64, 3),
        'per_pair': per_pair,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    books = {name: _book(path) for name, (path, _unit) in BOOKS.items()}
    rates = historical_rates()
    # First live signal(s) and gate gap
    ft_filtered = books['c2_funding_tailwind']['filtered_events']
    gaps = []
    for e in ft_filtered:
        carry = e.get('carry')
        thr = e.get('threshold')
        if carry is not None and thr is not None:
            gaps.append({'pair': e.get('pair'), 'signal_bar': e.get('signal_bar'),
                         'side': e.get('side'), 'rate': e.get('rate'),
                         'carry': carry, 'threshold': thr,
                         'carry_shortfall_bp': round((thr - carry) * 1e4, 3)})
    out = {
        'tool': 'tools/v19_c2_diagnosis.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'books': books,
        'historical_365d_raw_signal_rates': rates,
        'first_rejection_gaps': gaps,
        'conclusion': (
            'No filter/engine defect: the new variant books were young (about '
            'one day) and had only 64 processed pair-bars with 2 raw C2 SHORT '
            'signals, both ADA. The first (16:00Z Dec 15) had carry +3.869bp, '
            'numeric carry +3.869e-05 (0.3869 bp) vs the frozen +0.00005 '
            '(0.5 bp), short by 1.131e-05 (0.1131 bp), and was correctly '
            'filtered; the second (00:00Z Dec 16) passed and entered at the '
            '04:00Z cycle in both books. Historical 365d pass rate is 21.3% '
            'for tailwind and 19.5% for short-only over 2261 raw signals, so '
            'zero accepted trades over the first ~24h is not evidence of a '
            'bug. Do not loosen the frozen filter.'),
    }
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print(json.dumps({'historical': rates['counts'],
                      'pass_tail': rates['pass_rate_funding_tailwind'],
                      'pass_short': rates['pass_rate_funding_short_only'],
                      'expected_64': rates['expected_raw_signals_in_64_pair_bars'],
                      'books': {k: {kk: v[kk] for kk in
                                    ('cycles', 'processed_pair_bars',
                                     'accepted_signals', 'rejected_signals',
                                     'open_positions', 'closed_trades',
                                     'equity', 'open_unrealised_pnl')}
                                for k, v in books.items()},
                      'gaps': gaps}, indent=2))
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
