#!/usr/bin/env python3
"""V18 parity check: paper-engine funding gates vs the V17 historical replay.

Filtering changes the trade *sequence* (a rejected signal leaves the slot free,
so a later signal can be taken where the baseline was still in a position).
A gate comparison against baseline trades is therefore invalid; this tool
re-runs the frozen replay loop with the **engine's own** `variant_gate()` in
place of the research filter and requires the resulting trades to equal the
committed V17 variant trade lists trade-for-trade (pair, side, entry time,
exit, r). It also checks:

  * variant='original' reproduces the committed baseline exactly (proves the
    loop copy is faithful);
  * the engine's accounting maps to the research R formula;
  * risk constants match;
  * (optional) the live indicator frame equals the research frame.

    /home/ubuntu/edge/.venv/bin/python tools/research_v4/c2_variant_parity.py \
      --evidence /home/ubuntu/edge-research-v5/research/external_tech/evidence/strategy \
      --json /tmp/opencode/c2_variant_parity.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import c2_paper_engine as eng  # noqa: E402
from tools.research_v4 import regime_framework as rf  # noqa: E402


def _replay_with_engine_gate(pair, state, variant, threshold=0.00005):
    """The frozen trend_pullback loop with eng.variant_gate() as the filter."""
    raw, d, funding = state
    rows = []

    def fetcher(_pair, since):
        return [(t, r) for t, r in funding if t >= int(since)], None

    n = len(d)
    i = 210
    while i < n - 1:
        regime, rconf = rf.classify(d, i)
        sig = rf._signal('trend_pullback', d, i, regime)
        if not sig:
            i += 1
            continue
        side_s, dist, fixed_target, mode = sig
        side = 1 if side_s == 'LONG' else -1
        entry = float(d['o'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.15:
            i += 1
            continue
        entry_dt = pd.Timestamp(d['dt'].iloc[i + 1])
        entry_ms = int(entry_dt.timestamp() * 1000)
        allowed, _reason, _detail = eng.variant_gate(
            pair, side_s, entry_ms, variant=variant, threshold=threshold,
            fetch=fetcher)
        if not allowed:
            i += 1
            continue
        target = (fixed_target if fixed_target is not None
                  else entry + side * 3.0 * risk0)
        if (side == 1 and target <= entry) or (side == -1 and target >= entry):
            i += 1
            continue
        exit_px = exit_i = why = None
        for j in range(i + 1, n):
            op, hi, lo = (float(d['o'].iloc[j]), float(d['h'].iloc[j]),
                          float(d['l'].iloc[j]))
            if (op <= stop) if side == 1 else (op >= stop):
                exit_px, exit_i, why = op, j, 'Stop Loss'
                break
            if (op >= target) if side == 1 else (op <= target):
                exit_px, exit_i, why = op, j, 'Take Profit'
                break
            if (lo <= stop) if side == 1 else (hi >= stop):
                exit_px, exit_i, why = stop, j, 'Stop Loss'
                break
            if (hi >= target) if side == 1 else (lo <= target):
                exit_px, exit_i, why = target, j, 'Take Profit'
                break
            if j - i >= rf.PULLBACK_MAX_BARS:
                exit_px, exit_i, why = float(d['c'].iloc[j]), j, 'Time'
                break
        if exit_px is None:
            exit_i = n - 1
            exit_px, why = float(d['c'].iloc[exit_i]), 'End of Data'
        exit_dt = pd.Timestamp(d['dt'].iloc[exit_i]) + pd.Timedelta(hours=rf.TF)
        exit_ms = int(exit_dt.timestamp() * 1000)
        if not rf.funding_covers(funding, entry_ms, exit_ms):
            i = exit_i + 1
            continue
        hour_vol = float(d['v'].iloc[i]) * float(d['c'].iloc[i]) / rf.TF
        costs = rf.execution_costs(pair, entry, exit_px, risk0 / entry,
                                   hour_vol, 1000.0, rf.RISK_PCT,
                                   entry_is_maker=False,
                                   exit_is_maker=(why == 'Take Profit'),
                                   venue='binance')
        fr = rf.funding_cost_r(side_s, entry, risk0, entry_ms, exit_ms, funding)
        r_gross = side * (exit_px - entry) / risk0
        rows.append({
            'pair': pair, 'side': side_s, 'entry_dt': str(entry_dt),
            'exit_available_dt': str(exit_dt),
            'entry': entry, 'exit': exit_px, 'risk0': risk0,
            'r': r_gross - costs['cost_r'] - fr,
            'r_gross': r_gross, 'cost_r': costs['cost_r'], 'funding_r': fr,
            'reason': why})
        i = exit_i + 1
    return rows


def _key(t):
    return (t['pair'], str(t['entry_dt']),
            round(float(t['entry']), 8), round(float(t['exit']), 8),
            round(float(t['r']), 8))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--evidence', required=True)
    ap.add_argument('--json', required=True)
    ap.add_argument('--signal-parity', action='store_true')
    args = ap.parse_args(argv)
    ev = args.evidence
    variants = json.load(open(os.path.join(ev, 'c2_variants.json')))['variants']
    short = json.load(open(os.path.join(ev, 'c2_short_only.json')))['variants']
    expected = {
        'original': variants['baseline']['trades'],
        'funding_tailwind': variants['funding_tailwind']['trades'],
        'funding_short_only': short['funding_short_only']['trades'],
    }
    pairs = sorted({t['pair'] for t in expected['original']})
    out = {'tool': 'tools/research_v4/c2_variant_parity.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'evidence': ev, 'pairs': pairs, 'checks': {}}
    states = {p: rf._state(p) for p in pairs}
    for name, rows in expected.items():
        got = []
        for p in pairs:
            got.extend(_replay_with_engine_gate(p, states[p], name))
        want_keys = sorted(_key(t) for t in rows)
        got_keys = sorted(_key(t) for t in got)
        want_set, got_set = set(want_keys), set(got_keys)
        out['checks'][f'loop_{name}'] = {
            'expected_n': len(rows), 'engine_gate_n': len(got),
            'missing': len(want_set - got_set),
            'extra': len(got_set - want_set),
            'ok': want_keys == got_keys}
    # accounting parity on a long and a short baseline trade
    baseline = expected['original']
    acct = []
    for t in (next(x for x in baseline if x['side'] == 'LONG'),
              next(x for x in baseline if x['side'] == 'SHORT')):
        risk_dollars = 1000.0 * 0.5 / 100.0
        side = 1 if t['side'] == 'LONG' else -1
        qty = risk_dollars / float(t['risk0'])
        gross = (float(t['exit']) - float(t['entry'])) * side * qty
        funding_dollars = -float(t['funding_r']) * risk_dollars
        cost_dollars = float(t['cost_r']) * risk_dollars
        engine_r = (gross - cost_dollars + funding_dollars) / risk_dollars
        acct.append({'pair': t['pair'], 'side': t['side'],
                     'engine_r': round(engine_r, 9),
                     'research_r': round(float(t['r']), 9),
                     'diff': abs(engine_r - float(t['r']))})
    out['checks']['accounting'] = {
        'samples': acct, 'ok': all(a['diff'] < 1e-6 for a in acct)}
    out['checks']['constants'] = {
        'risk_pct': [eng.RISK_PCT, rf.RISK_PCT],
        'max_bars': [eng.MAX_BARS, rf.PULLBACK_MAX_BARS],
        'start_equity': eng.START_EQUITY, 'max_open': eng.MAX_OPEN,
        'ok': (eng.RISK_PCT == rf.RISK_PCT == 0.5
               and eng.MAX_BARS == rf.PULLBACK_MAX_BARS == 30
               and eng.START_EQUITY == 1000.0)}
    if args.signal_parity:
        try:
            pair = 'BTC/USDT:USDT'
            live = eng.fetch_bars(pair, limit=320)
            _raw, research, _fund = rf._state(pair)
            # The research cache ends earlier than live; compare at the latest
            # bar both frames contain.
            common = sorted(set(live['ts'].astype('int64'))
                            & set(research['ts'].astype('int64')))
            ts = common[-1]
            li = int(live.index[live['ts'].astype('int64') == ts][0])
            ri = int(research.index[research['ts'].astype('int64') == ts][0])
            lframe = live.iloc[:li + 1].reset_index(drop=True)
            rframe = research.iloc[:ri + 1].reset_index(drop=True)
            lrow, rrow = lframe.iloc[-1], rframe.iloc[-1]
            fields = ('c', 'ema20', 'rsi', 'adx', 'atr', 'vol_ratio')
            rel = {f: abs(float(lrow[f]) - float(rrow[f]))
                   / max(1e-12, abs(float(rrow[f]))) for f in fields}
            lsig = rf._signal('trend_pullback', lframe, len(lframe) - 1,
                              rf.classify(lframe, len(lframe) - 1)[0])
            rsig = rf._signal('trend_pullback', rframe, len(rframe) - 1,
                              rf.classify(rframe, len(rframe) - 1)[0])
            out['checks']['signal_frame'] = {
                'pair': pair, 'common_bars': len(common),
                'compared_bar_ts': int(ts),
                'rel_deltas': {k: round(v, 8) for k, v in rel.items()},
                'live_signal': None if not lsig else list(lsig),
                'research_signal': None if not rsig else list(rsig),
                'ok': (len(common) > 50 and max(rel.values()) < 1e-5
                       and (lsig is None) == (rsig is None))}
        except Exception as exc:                          # noqa: BLE001
            out['checks']['signal_frame'] = {
                'ok': None, 'skipped': f'{type(exc).__name__}: {str(exc)[:160]}'}
    out['ok'] = all(v.get('ok') is True for v in out['checks'].values())
    with open(args.json, 'w') as fh:
        json.dump(out, fh, indent=2, default=str)
    for k, v in out['checks'].items():
        print(k, {x: v[x] for x in v if x in ('ok', 'expected_n',
                                              'engine_gate_n', 'missing',
                                              'extra', 'skipped')})
    print('written', args.json, 'ok', out['ok'])
    return 0 if out['ok'] else 2


if __name__ == '__main__':
    sys.exit(main())
