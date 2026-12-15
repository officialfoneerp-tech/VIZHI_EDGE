#!/usr/bin/env python3
"""V18: 730-day baseline summary and market-regime coverage of the window.

Reads `win730.json` when present, prints per-strategy 730-day and 365-day
metrics, monthly consistency, and the share of 4h bars spent in each causal
BTC regime (bull / bear / range and high / mid / low volatility) over the
730-day window, to show which market conditions the history covers.
"""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v18')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from mc_robustness import optimal_block_length, simulate  # noqa: E402
S = ROOT / 'research/external_tech/evidence/strategy'


def stats(rows):
    if not rows:
        return {'n': 0}
    r = np.array([t['r'] for t in rows], float)
    wins, losses = r[r > 0], -r[r < 0]
    eq = np.cumsum(r)
    return {'n': int(len(r)), 'win': round(float((r > 0).mean() * 100), 1),
            'exp': round(float(r.mean()), 4),
            'pf': round(float(wins.sum() / losses.sum()), 3) if losses.sum() > 0 else None,
            'tot': round(float(r.sum()), 2),
            'maxdd_r': round(float((eq - np.maximum.accumulate(eq)).min()), 2)}


def main():
    d = json.loads((S / 'win730.json').read_text())
    out = {'validation_ok': d.get('validation_ok'),
           'pairs': d.get('loaded_pairs', len(d['data'])),
           'requested_pairs': d.get('requested_pairs'),
           'funding_events_min': min(v.get('funding_events', 0)
                                     for v in d['data'].values()),
           'windows': {}, 'strategies': {}}
    # regime coverage from BTC 4h (causal labels on closed bars)
    raw = pd.read_csv('/tmp/ve-qual/binance/BTC_USDT-USDT_1h_17520.csv')
    raw['dt'] = pd.to_datetime(raw['ts'], unit='ms', utc=True)
    c = raw.set_index('dt')['close'].resample('4h').last().dropna()
    ema50 = c.ewm(span=50, adjust=False).mean()
    ema200 = c.ewm(span=200, adjust=False).mean()
    slope = ema50 - ema50.shift(6)
    tr = (c.diff().abs())
    atr = tr.rolling(14).mean()
    vol_pct = (atr / c).rolling(200).apply(
        lambda w: (w <= w[-2]).mean() if len(w) else np.nan, raw=False)
    trend = []
    for i in range(len(c)):
        if pd.isna(ema200.iloc[i]) or pd.isna(slope.iloc[i]):
            trend.append('warmup')
        elif c.iloc[i] > ema50.iloc[i] > ema200.iloc[i] and slope.iloc[i] > 0:
            trend.append('bull')
        elif c.iloc[i] < ema50.iloc[i] < ema200.iloc[i] and slope.iloc[i] < 0:
            trend.append('bear')
        else:
            trend.append('range')
    out['regime_coverage_btc_4h'] = dict(Counter(trend))
    out['window'] = {'start': str(c.index[0]), 'end': str(c.index[-1]),
                     'bars_4h': int(len(c))}
    now = pd.Timestamp('2026-12-15', tz='UTC')
    for name, v in d['strategies'].items():
        tr = v['trades']
        df = pd.DataFrame(tr)
        df['entry'] = pd.to_datetime(df['entry_dt'], utc=True)
        df['exit'] = pd.to_datetime(df['dt'], utc=True)
        df['month'] = df['exit'].dt.strftime('%Y-%m')
        g = df.groupby('month')['r'].agg(['sum', 'count'])
        dfa = df.sort_values('entry').reset_index(drop=True)
        r = dfa['r'].to_numpy(float)
        mc = simulate(r, runs=2000, block=optimal_block_length(r)['stationary'],
                      scheme='stationary', risk_frac=0.01, dd_limit=0.15)
        span = dfa['entry'].max() - dfa['entry'].min()
        edges = [dfa['entry'].min() + span * i / 4 for i in range(4)]
        folds = []
        for k in range(4):
            if k < 3:
                seg = dfa[(dfa['entry'] >= edges[k])
                          & (dfa['entry'] < edges[k + 1])]
            else:
                seg = dfa[dfa['entry'] >= edges[k]]
            st = stats(seg.to_dict('records'))
            folds.append({'fold': k + 1, 'n': st['n'], 'exp': st['exp'],
                          'pf': st['pf']})
        out['strategies'][name] = {
            '730d': stats(tr),
            '365d': stats(df[df['entry'] >= now - pd.Timedelta(days=365)]
                          .to_dict('records')),
            'positive_months': int((g['sum'] > 0).sum()),
            'months': int(len(g)),
            'note': 'monthly bucketed by exit month',
            'folds': folds,
            'monte_carlo': {'runs': mc.runs, 'scheme': mc.scheme,
                            'risk_frac': mc.risk_frac,
                            'block': round(float(mc.block), 4),
                            'prob_exp_le_0': mc.prob_exp_le_0,
                            'dd_p95': round(float(mc.dd_p95), 4)},
        }
        s = out['strategies'][name]
        print(f"{name:22} 730d n={s['730d']['n']:4d} exp={s['730d']['exp']:+.3f} "
              f"PF={s['730d']['pf']} | 365d n={s['365d']['n']:4d} "
              f"exp={s['365d']['exp']:+.3f} | months+={s['positive_months']}/{s['months']} "
              f"folds={[f['exp'] for f in s['folds']]} "
              f"P(E<=0)={s['monte_carlo']['prob_exp_le_0']}")
    print('regime coverage', out['regime_coverage_btc_4h'])
    (ROOT / 'research/external_tech/evidence/v18/win730_summary.json').write_text(
        json.dumps(out, indent=2) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
