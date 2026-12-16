#!/usr/bin/env python3
"""Historical trade-for-trade parity for the V19 VOL_EXPANSION_FUNDING engine.

Replays the 20-pair V19-CORR1 gate-first engine with the paper engine's own
signal, funding gate, entry/exit, funding and cost functions against the
committed `vol_funding_gate_first.json` trade list (n=357). The V18-CONT-1
overlay (n=328) was a post-hoc filter of the unfiltered trade stream and is
NOT the parity target (causal gate-first replay yields 357 trades). Also
checks funding coverage for every pair and holding window, gate rate
equality, timing invariants and the data window boundaries.

    /home/ubuntu/edge/.venv/bin/python tools/research_v4/vol_funding_parity.py \
      --evidence /home/ubuntu/edge-v19/research/external_tech/evidence/v19/vol_funding_gate_first.json \
      --json /tmp/opencode/vol_funding_parity.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import vol_funding_paper_engine as eng  # noqa: E402

DATA_END_MS = int(pd.Timestamp('2026-12-15 00:00', tz='UTC').timestamp() * 1000)
TF_MS = eng.TF_MS


def _load_pair(pair, candle_dir, funding_dir):
    cpath = os.path.join(
        candle_dir, pair.replace('/', '_').replace(':', '-') + '_1h_17520.csv')
    if not os.path.exists(cpath):
        return None, None
    raw = pd.read_csv(cpath)
    raw.columns = [str(c).lower() for c in raw.columns]
    if 'close' not in raw.columns and 'c' in raw.columns:
        raw = raw.rename(columns={'o': 'open', 'h': 'high', 'l': 'low',
                                  'c': 'close', 'v': 'volume'})
    raw['dt'] = pd.to_datetime(raw['ts'], unit='ms', utc=True)
    d = raw.set_index('dt').resample('4h').agg({
        'ts': 'first', 'open': 'first', 'high': 'max', 'low': 'min',
        'close': 'last', 'volume': 'sum'}).dropna().reset_index(names='bucket')
    d = d[d['ts'].astype('int64') < DATA_END_MS].reset_index(drop=True)
    d = d.rename(columns={'open': 'o', 'high': 'h', 'low': 'l',
                          'close': 'c', 'volume': 'v'})
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = eng.add_indicators(d)
    fpath = os.path.join(
        funding_dir, 'binance_' + pair.replace('/', '_').replace(':', '-') + '.csv')
    if not os.path.exists(fpath):
        return d, None
    f = pd.read_csv(fpath).sort_values('ts')
    funding = sorted((int(ts), float(rate)) for ts, rate in
                     zip(f['ts'], f['rate']))
    return d, funding


def _funding_validation(pair, d, funding):
    if not funding:
        return {'ok': False, 'error': 'no funding rows'}
    first_ms, last_ms = int(funding[0][0]), int(funding[-1][0])
    bar_first = int(d['ts'].iloc[0])
    bar_last_end = int(d['ts'].iloc[-1]) + TF_MS
    expected = max(1, (bar_last_end - bar_first) // eng.FUNDING_MS)
    coverage = len(funding) / expected
    ok = (first_ms <= bar_first and last_ms >= bar_last_end and coverage >= 0.98)
    return {
        'rows': len(funding), 'expected': expected,
        'coverage': round(coverage, 4),
        'first': str(pd.Timestamp(first_ms, unit='ms', tz='UTC')),
        'last': str(pd.Timestamp(last_ms, unit='ms', tz='UTC')),
        'ok': bool(ok),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--evidence', required=True)
    ap.add_argument('--candle-dir', default='/tmp/ve-qual/binance')
    ap.add_argument('--funding-dir', default='/tmp/ve-qual/funding')
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)

    src = json.load(open(args.evidence))
    expected = [dict(t) for t in src['trades']]
    expected_by_pair = defaultdict(list)
    for t in expected:
        expected_by_pair[t['pair']].append(t)

    # Parity runs must not append live paper events.
    eng._event = lambda *a, **k: None

    out = {
        'tool': 'tools/research_v4/vol_funding_parity.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'evidence': args.evidence, 'expected_n': len(expected),
        'matches': {}, 'funding_validation': {},
        'max_errors': {}, 'mismatches': [],
    }
    got_all = []
    funding_by_pair = {}
    rate_mismatches = 0
    funding_gaps = 0
    timing_bad = 0
    cost_bad = 0
    for pair in sorted(expected_by_pair):
        d, funding = _load_pair(pair, args.candle_dir, args.funding_dir)
        if d is None or funding is None:
            out['mismatches'].append({'pair': pair, 'error': 'missing data'})
            continue
        out['funding_validation'][pair] = _funding_validation(pair, d, funding)
        funding_by_pair[pair] = funding
        trades, open_pos = eng.replay_pair(pair, d, funding)
        if open_pos:
            out['mismatches'].append({'pair': pair,
                                      'error': f'{len(open_pos)} open at end'})
        got_all.extend(trades)

    exp_by = {(t['pair'], int(t['entry_ms'])): t for t in expected}
    got_by = {(t['pair'], int(t['entry_ms'])): t for t in got_all}
    missing = sorted(set(exp_by) - set(got_by))
    extra = sorted(set(got_by) - set(exp_by))
    out['missing_keys'] = len(missing)
    out['extra_keys'] = len(extra)
    out['examples_missing'] = missing[:5]
    out['examples_extra'] = extra[:5]

    max_abs = {'r': 0.0, 'funding_r': 0.0, 'fee_r': 0.0,
               'entry_price': 0.0, 'exit_price': 0.0}
    matched = 0
    for key in sorted(set(exp_by) & set(got_by)):
        e, g = exp_by[key], got_by[key]
        entry_dt = str(pd.Timestamp(g['entry_ms'], unit='ms', tz='UTC'))
        exit_dt = g['exit_time']
        ok = (
            e['pair'] == g['pair'] and e['side'] == g['side'] and
            e['entry_dt'] == entry_dt and e['exit_dt'] == exit_dt and
            abs(float(e['entry']) - float(g['entry'])) < 1e-8 and
            abs(float(e['exit']) - float(g['exit'])) < 1e-8 and
            e['reason'] == g['reason'] and int(e['bars']) == int(g['bars'])
        )
        dr = abs(float(e['r']) - float(g['r']))
        dfr = abs(float(e['funding_r']) - float(g['funding_r']))
        dfe = abs(float(e['fee_r']) - float(g['fee_r']))
        de = abs(float(e['entry']) - float(g['entry']))
        dx = abs(float(e['exit']) - float(g['exit']))
        max_abs['r'] = max(max_abs['r'], dr)
        max_abs['funding_r'] = max(max_abs['funding_r'], dfr)
        max_abs['fee_r'] = max(max_abs['fee_r'], dfe)
        max_abs['entry_price'] = max(max_abs['entry_price'], de)
        max_abs['exit_price'] = max(max_abs['exit_price'], dx)
        ok = ok and dr < 5e-6 and dfr < 5e-6 and dfe < 5e-6
        if not ok:
            out['mismatches'].append({'key': list(key), 'expected': e, 'got': g})
        else:
            matched += 1
        # timing invariants
        if not (g['exit_ms'] > g['entry_ms'] and
                g['signal_bar_ms'] + TF_MS == g['entry_ms'] and
                1 <= g['bars'] <= eng.MAX_BARS and
                (g['reason'] != 'Time' or g['bars'] == eng.MAX_BARS)):
            timing_bad += 1
        # gate rate matches committed trade entry funding rate
        if abs(float(g['funding_rate_entry']) -
               float(e['funding_rate_entry'])) > 1e-12:
            rate_mismatches += 1
        # every settlement in the holding window is present in cache
        rows = funding_by_pair[pair]
        if eng._funding_gaps(g['entry_ms'], g['exit_ms'], rows):
            funding_gaps += 1
        # independent cost formula check from committed entry/exit/risk
        exp_fee_r = (float(e['entry']) + float(e['exit'])) * eng.FEE_PER_SIDE / float(e['risk0'])
        if abs(exp_fee_r - float(g['fee_r'])) > 5e-6:
            cost_bad += 1

    out['matched'] = matched
    out['checks'] = {
        'all_keys_match': not missing and not extra,
        'trade_fields_match': matched == len(expected) and not out['mismatches'],
        'funding_coverage_20_pairs': (
            len(out['funding_validation']) == 20 and
            all(v.get('ok') for v in out['funding_validation'].values())),
        'funding_gaps_in_holds': funding_gaps,
        'gate_rate_mismatches': rate_mismatches,
        'timing_invariants_bad': timing_bad,
        'cost_formula_bad': cost_bad,
        'all_funding_complete': all(bool(t.get('funding_complete'))
                                    for t in got_all),
        'side_counts': dict(Counter(t['side'] for t in got_all)),
        'reason_counts': dict(Counter(t['reason'] for t in got_all)),
        'pair_counts': {p: len(v) for p, v in sorted(expected_by_pair.items())},
    }
    out['max_errors'] = {k: round(v, 12) for k, v in max_abs.items()}
    out['tolerance_r'] = 5e-6
    out['ok'] = bool(
        matched == len(expected) and not missing and not extra and
        not out['mismatches'] and
        all(v.get('ok') for v in out['funding_validation'].values()) and
        funding_gaps == 0 and rate_mismatches == 0 and timing_bad == 0 and
        cost_bad == 0 and out['checks']['all_funding_complete'])
    os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
    with open(args.json, 'w') as fh:
        json.dump(out, fh, indent=2, default=str)
        fh.write('\n')
    print(json.dumps({k: out[k] for k in
                      ('expected_n', 'matched', 'missing_keys', 'extra_keys',
                       'checks', 'max_errors', 'ok')}, indent=2))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
