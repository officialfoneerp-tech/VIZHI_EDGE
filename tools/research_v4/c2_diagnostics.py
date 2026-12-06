"""C2 failure anatomy: losing months, entry quality and exit efficiency.

Development trades only (frozen window). MFE is walked on 1h bars and stops at
the first stop, so post-stop favourable movement is not counted.
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import dataset  # noqa: E402


def _stats(df):
    r = df['r'].astype(float)
    w, l = r[r > 0], -r[r < 0]
    return {'n': int(len(r)), 'total_r': round(float(r.sum()), 2),
            'expectancy_r': round(float(r.mean()), 4),
            'pf': round(float(w.sum() / l.sum()), 3) if l.sum() else None,
            'win_pct': round(float((r > 0).mean() * 100), 1)}


def _add_path(df):
    raw = {}
    out = []
    for r in df.to_dict('records'):
        p = r['pair']; side = 1 if r['side'] == 'LONG' else -1
        if p not in raw:
            raw[p] = dataset.load_candles('binance', p)
        d = raw[p]
        ts = d['ts'].to_numpy(dtype='int64')
        i0 = int(np.searchsorted(ts, int(pd.Timestamp(r['entry_dt']).timestamp() * 1000), 'left'))
        stop = r['entry'] - side * r['risk0']
        mfe = 0.0
        for j in range(i0, len(d)):
            o, h, l = float(d.open.iloc[j]), float(d.high.iloc[j]), float(d.low.iloc[j])
            if side == 1:
                if o <= stop or l <= stop:
                    break
                mfe = max(mfe, (h - r['entry']) / r['risk0'])
            else:
                if o >= stop or h >= stop:
                    break
                mfe = max(mfe, (r['entry'] - l) / r['risk0'])
            if pd.Timestamp(d.ts.iloc[j], unit='ms', tz='UTC') >= pd.Timestamp(r['exit_available_dt']):
                break
        r['mfe_r'] = round(mfe, 3)
        r['captured_frac'] = round(r['r'] / mfe, 3) if mfe > 0 else None
        out.append(r)
    return pd.DataFrame(out)


def main():
    doc = json.load(open('docs/research_v4/evidence/regime_dev_v4.json'))
    df = pd.DataFrame(doc['results']['trend_pullback']['trades'])
    df = _add_path(df)
    out = {'source': 'regime_dev_v4.json / trend_pullback', 'summary': _stats(df)}
    out['by_side'] = {k: _stats(v) for k, v in df.groupby('side')}
    out['by_regime'] = {k: _stats(v) for k, v in df.groupby('regime')}
    out['by_reason'] = {k: _stats(v) for k, v in df.groupby('reason')}
    for key, bins in (('adx', [0, 25, 30, 35, 100]),
                      ('rsi', [0, 47, 50, 53, 100]),
                      ('regime_conf', [0, .45, .6, .8, 1.01]),
                      ('atr_pct', [0, .015, .02, .028, 1])):
        g = {}
        for a, b in zip(bins[:-1], bins[1:]):
            sel = df[(df[key] >= a) & (df[key] < b)]
            if len(sel):
                g[f'{a}-{b}'] = _stats(sel)
        out[f'by_{key}'] = g
    losses = df[df.r <= 0]
    out['losses'] = {
        'n': int(len(losses)),
        'mfe_ge_1r': int((losses.mfe_r >= 1).sum()),
        'mfe_lt_0_5r': int((losses.mfe_r < 0.5).sum()),
        'median_mfe_r': round(float(losses.mfe_r.median()), 3),
    }
    out['exit_efficiency'] = {
        'median_captured_frac': round(float(df.captured_frac.dropna().median()), 3),
        'winners_median_captured': round(float(df[df.r > 0].captured_frac.dropna().median()), 3),
    }
    m = pd.to_datetime(df.entry_dt, utc=True).dt.to_period('M')
    out['monthly_r'] = {str(k): round(float(v), 2) for k, v in df.groupby(m).r.sum().items()}
    out['worst_months'] = sorted(out['monthly_r'].items(), key=lambda kv: kv[1])[:5]
    json.dump(out, open('docs/research_v4/evidence/c2_diagnostics_v4.json', 'w'), indent=2)
    print(json.dumps({k: v for k, v in out.items() if k != 'monthly_r'}, indent=2))


if __name__ == '__main__':
    main()
