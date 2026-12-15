#!/usr/bin/env python3
"""V18: C2 Funding Tailwind — negative-quarter diagnosis and regime robustness.

The 365-day window of the C2 funding candidates contains a negative calendar
quarter (Jun–Sep 2026). This tool attaches causal market-context features to
every committed C2 trade (baseline, funding_tailwind, funding_short_only) and
answers:

1. What was the Jun–Sep 2026 quarter: which pairs, sides, regimes, funding?
2. Is the funding filter's edge robust across market conditions — BTC trend
   (bull / bear / range), BTC volatility (low / mid / high), pair ADX, sides?
3. Does the edge hold in every regime, or does it depend on one?

All features use only bars closed before the entry (the signal bar and
earlier). Data: the frozen research 4h frame (`regime_framework._state`).

    .venv/bin/python tools/v18_c2_regime.py --json .../c2_regime.json
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v18')
sys.path.insert(0, '/home/ubuntu/edge-research-v4')
sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')
E = ROOT / 'research/external_tech/evidence/strategy'

Q3_START = pd.Timestamp('2026-06-14', tz='UTC')
Q3_END = pd.Timestamp('2026-09-12', tz='UTC')


def _stats(rs):
    r = np.asarray(rs, float)
    if len(r) == 0:
        return {'n': 0}
    wins, losses = r[r > 0], -r[r < 0]
    eq = np.cumsum(r)
    dd = float((eq - np.maximum.accumulate(eq)).min())
    return {'n': int(len(r)), 'exp': round(float(r.mean()), 4),
            'win': round(float((r > 0).mean() * 100), 1),
            'pf': round(float(wins.sum() / losses.sum()), 3)
            if losses.sum() > 0 else None,
            'tot': round(float(r.sum()), 2), 'maxdd_r': round(dd, 2)}


def _context(states, pair, entry_dt, funding, side):
    raw, d, _fund = states[pair]
    ts = int(pd.Timestamp(entry_dt).timestamp() * 1000)
    idx = int(d.index[d['ts'].astype('int64') == ts][0]) - 1   # signal bar
    row = d.iloc[idx]
    _r, btc, _bf = states['BTC/USDT:USDT']
    bidx = int(btc.index[btc['ts'].astype('int64') == ts][0]) - 1
    b = btc.iloc[bidx]
    # BTC trend from closed 4h bars: EMA50/200 alignment + 6-bar slope (1 day)
    slope = float(b['ema50'] - btc['ema50'].iloc[max(0, bidx - 6)])
    if b['c'] > b['ema50'] > b['ema200'] and slope > 0:
        trend = 'bull'
    elif b['c'] < b['ema50'] < b['ema200'] and slope < 0:
        trend = 'bear'
    else:
        trend = 'range'
    # BTC volatility percentile over trailing 200 bars (ATR/close)
    av = (btc['atr'] / btc['c']).iloc[max(0, bidx - 199):bidx + 1]
    pct = float((av <= av.iloc[-1]).mean()) if len(av) > 20 else None
    vol = 'high' if pct is not None and pct >= 0.70 else (
        'low' if pct is not None and pct <= 0.30 else 'mid')
    # settled funding carry at entry (last settlement <= entry_ms)
    rate = None
    for t, rr in sorted(_fund):
        if int(t) <= ts:
            rate = float(rr)
        else:
            break
    side_sign = 1 if side == 'LONG' else -1
    carry = -side_sign * rate if rate is not None else None
    return {
        'entry_ts': ts, 'btc_trend': trend, 'btc_vol': vol,
        'btc_ret_7d': round(float(b['c'] / btc['c'].iloc[max(0, bidx - 42)] - 1), 4)
        if bidx >= 42 else None,
        'pair_adx': round(float(row['adx']), 1) if pd.notna(row['adx']) else None,
        'pair_atr_pct': round(float(row['atr'] / row['c']), 4),
        'pair_above_ema200': bool(row['c'] > row['ema200']),
        'pair_regime': str(row.get('regime', '')),
        'funding_carry': carry,
        'funding_rate': rate,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    from tools.research_v4 import regime_framework as rf
    cv = json.loads((E / 'c2_variants.json').read_text())['variants']
    short = json.loads((E / 'c2_short_only.json').read_text())['variants']
    streams = {
        'baseline': cv['baseline']['trades'],
        'funding_tailwind': cv['funding_tailwind']['trades'],
        'funding_short_only': short['funding_short_only']['trades'],
    }
    pairs = sorted({t['pair'] for t in streams['baseline']})
    states = {p: rf._state(p) for p in pairs}
    now = pd.Timestamp('2026-12-14', tz='UTC')
    enriched = {}
    for name, rows in streams.items():
        out = []
        for t in rows:
            ctx = _context(states, t['pair'], t['entry_dt'], states[t['pair']][2], t['side'])
            item = dict(t); item.update(ctx)
            item['entry_ts_dt'] = pd.Timestamp(t['entry_dt'])
            out.append(item)
        enriched[name] = out

    def group_stats(rows, keyfn):
        g = defaultdict(list)
        for r in rows:
            g[keyfn(r)].append(r['r'])
        return {str(k): _stats(v) for k, v in sorted(g.items())}

    report = {'tool': 'tools/v18_c2_regime.py',
              'generated_utc': datetime.now(timezone.utc).isoformat(),
              'q3_window': [str(Q3_START), str(Q3_END)],
              'variants': {}}
    for name, rows in enriched.items():
        in_q3 = [r for r in rows if Q3_START <= r['entry_ts_dt'] < Q3_END]
        outside = [r for r in rows if not (Q3_START <= r['entry_ts_dt'] < Q3_END)]
        last365 = [r for r in rows if r['entry_ts_dt'] >= now - pd.Timedelta(days=365)]
        report['variants'][name] = {
            'all': _stats([r['r'] for r in rows]),
            'q3_2026': _stats([r['r'] for r in in_q3]),
            'outside_q3': _stats([r['r'] for r in outside]),
            'last365': _stats([r['r'] for r in last365]),
            'by_btc_trend': group_stats(rows, lambda r: r['btc_trend']),
            'by_btc_vol': group_stats(rows, lambda r: r['btc_vol']),
            'by_side': group_stats(rows, lambda r: r['side']),
            'by_pair': group_stats(rows, lambda r: r['pair']),
            'q3_by_pair': group_stats(in_q3, lambda r: r['pair']),
            'q3_by_side': group_stats(in_q3, lambda r: r['side']),
            'q3_by_btc_trend': group_stats(in_q3, lambda r: r['btc_trend']),
            'q3_by_btc_vol': group_stats(in_q3, lambda r: r['btc_vol']),
            'by_adx': group_stats(rows, lambda r: 'adx>=25' if (r['pair_adx'] or 0) >= 25
                                  else 'adx<25'),
            '365_by_btc_trend': group_stats(last365, lambda r: r['btc_trend']),
            '365_by_btc_vol': group_stats(last365, lambda r: r['btc_vol']),
            'q3_trades': [{'pair': r['pair'], 'side': r['side'],
                           'entry_dt': r['entry_dt'], 'r': round(r['r'], 3),
                           'reason': r['reason'], 'btc_trend': r['btc_trend'],
                           'btc_vol': r['btc_vol'], 'adx': r['pair_adx'],
                           'carry': None if r['funding_carry'] is None
                           else round(r['funding_carry'], 6)}
                          for r in sorted(in_q3, key=lambda x: x['r'])],
        }
    # Robustness verdict rule pre-registered for this study: the filtered
    # variant is "regime-robust" only if its expectancy beats the baseline in
    # every BTC-trend bucket, every vol bucket and on both sides (n >= 8).
    verdicts = {}
    base = report['variants']['baseline']
    for name in ('funding_tailwind', 'funding_short_only'):
        v = report['variants'][name]
        cuts = {}
        for key in ('by_btc_trend', 'by_btc_vol', 'by_side'):
            for bucket, st in v[key].items():
                b = base[key].get(bucket, {})
                if st.get('n', 0) >= 8 and b.get('n', 0) >= 8:
                    cuts[f'{key}:{bucket}'] = {
                        'variant_exp': st['exp'], 'baseline_exp': b['exp'],
                        'better': st['exp'] > b['exp']}
        verdicts[name] = {'cuts': cuts,
                          'all_better': all(c['better'] for c in cuts.values())
                          if cuts else None,
                          'n_cuts': len(cuts)}
    report['robustness_verdict'] = verdicts
    Path(args.json).write_text(json.dumps(report, indent=2, default=str) + '\n')
    for name, v in report['variants'].items():
        print(f"{name:20} all {v['all']['n']}/{v['all']['exp']:+.3f} "
              f"q3 {v['q3_2026'].get('n',0)}/{v['q3_2026'].get('exp',0):+.3f} "
              f"outside {v['outside_q3'].get('exp',0):+.3f}")
        print('   trend', {k: (x['n'], x['exp']) for k, x in v['by_btc_trend'].items()})
        print('   vol  ', {k: (x['n'], x['exp']) for k, x in v['by_btc_vol'].items()})
    for name, v in verdicts.items():
        print(name, 'all_better', v['all_better'], 'cuts', v['n_cuts'],
              'misses', [k for k, c in v['cuts'].items() if not c['better']])
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
