#!/usr/bin/env python3
"""Condition an existing trade stream on causal, entry-time market features.

This is a measurement tool, not a strategy. It answers one question for each
candidate feature: *if the strategy had refused the trades this feature flags,
would expectancy have improved out of sample?*

Rules enforced here (AGENTS.md §2a):

* a feature at entry uses only bars that closed at or before the entry time;
* the stream is split by time into in-sample (first 70 %) and out-of-sample
  (last 30 %) before any bucket is read;
* every bucket's p-value and the BH-FDR family are computed on the **in-sample
  half only**; out-of-sample numbers are descriptive and never choose a bucket;
* the output reports effect size, sample size and both halves; a filter is only
  "supported" when the improvement is materially positive in both.

    .venv/bin/python tools/feature_conditioning.py \
        --trades .../win365.json --strategy supply_demand_v1 \
        --json .../features_sd_v1_365.json
"""
import argparse
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CACHE = Path('/tmp/ve-qual/binance')
HOUR = 3600 * 1000

FEATURE_HELP = {
    'trend4h': '4h EMA50 vs EMA200 and its 12-bar slope',
    'trend1d': '1d EMA50 slope over 5 days',
    'atr_pct': 'ATR(24)/close on 1h (volatility level)',
    'vol_z': 'volume z-score over 24 bars',
    'dist_ema20': '(close - EMA20)/ATR on 1h',
    'btc_trend4h': 'BTC 4h EMA50 vs EMA200 (market influence)',
    'btc_corr': '60-bar return correlation with BTC (pair beta)',
    'funding': 'last settled funding rate before entry',
    'hour': 'UTC hour of entry',
    'side': 'LONG/SHORT',
    'regime': 'causal 1h regime label from the replay',
}


def _load(pair):
    path = CACHE / f"{pair.replace('/', '_').replace(':', '-')}_1h_8760.csv"
    if not path.exists():
        return None
    df = pd.read_csv(path)
    df['dt'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
    df = df.sort_values('dt').reset_index(drop=True)
    c = df['close'].astype(float)
    df['ema20'] = c.ewm(span=20, adjust=False).mean()
    df['ema50'] = c.ewm(span=50, adjust=False).mean()
    tr = pd.concat([df['high'] - df['low'],
                    (df['high'] - c.shift()).abs(),
                    (df['low'] - c.shift()).abs()], axis=1).max(axis=1)
    df['atr'] = tr.rolling(24).mean()
    df['atr_pct'] = df['atr'] / c
    v = df['volume'].astype(float)
    df['vol_z'] = (v - v.rolling(24).mean()) / v.rolling(24).std()
    df['ret'] = c.pct_change()
    return df


def _htf(df, rule):
    # A resampled bucket is only KNOWABLE at its close. The previous version
    # used the bucket containing the entry bar, which includes bars after the
    # entry: a look-ahead leak in the feature study itself (found while
    # validating the strict-trend variant, whose trades were all "aligned"
    # because the strategy's own filter uses the closed frame).
    offset = pd.Timedelta(rule)
    d = df.set_index('dt')
    o = pd.DataFrame({
        'open': d['open'].resample(rule).first(),
        'high': d['high'].resample(rule).max(),
        'low': d['low'].resample(rule).min(),
        'close': d['close'].resample(rule).last(),
        'volume': d['volume'].resample(rule).sum(),
    }).dropna()
    o['ema50'] = o['close'].ewm(span=50, adjust=False).mean()
    o['ema200'] = o['close'].ewm(span=200, adjust=False).mean()
    o['closed'] = o.index + offset
    return o.reset_index()


def _funding(pair):
    path = Path('/tmp/ve-qual/funding') / f"binance_{pair.replace('/', '_').replace(':', '-')}.csv"
    if not path.exists():
        return None
    f = pd.read_csv(path)
    return f.sort_values('ts')


def _asof(series_dt, series_value, when):
    idx = series_dt.searchsorted(when, side='right') - 1
    if idx < 0:
        return None
    value = series_value.iloc[idx]
    return float(value) if pd.notna(value) else None


def features_for(entry_dt, pair, side, frames, htf4, htf1d, btc4, btc1h, funding):
    """Causal feature vector at `entry_dt` (the next-open entry bar)."""
    df = frames.get(pair)
    if df is None:
        return None
    # The decision bar is the last bar that closed at or before entry_dt.
    cutoff = entry_dt - pd.Timedelta(hours=1)
    i = df['dt'].searchsorted(cutoff, side='right') - 1
    if i < 220:
        return None
    row = df.iloc[i]
    out = {'entry_dt': str(entry_dt), 'pair': pair, 'side': side,
           'atr_pct': float(row['atr_pct']) if pd.notna(row['atr_pct']) else None,
           'vol_z': float(row['vol_z']) if pd.notna(row['vol_z']) else None,
           'hour': int(entry_dt.hour)}
    if pd.notna(row['atr']) and row['atr'] > 0:
        out['dist_ema20'] = float((row['close'] - row['ema20']) / row['atr'])
    h4 = htf4.get(pair)
    if h4 is not None:
        j = h4['closed'].searchsorted(cutoff, side='right') - 1
        if j >= 200:
            r4 = h4.iloc[j]
            slope = (r4['ema50'] - h4['ema50'].iloc[j - 12]) / r4['ema50'] if r4['ema50'] else 0
            out['trend4h'] = _trend_label(r4['close'], r4['ema50'],
                                          r4['ema200'], slope)
    h1 = htf1d.get(pair)
    if h1 is not None:
        j = h1['closed'].searchsorted(cutoff, side='right') - 1
        if j >= 55:
            e = h1['ema50']
            slope = (e.iloc[j] - e.iloc[j - 5]) / e.iloc[j] if e.iloc[j] else 0
            out['trend1d'] = 'up' if slope > 0.002 else (
                'down' if slope < -0.002 else 'flat')
    if btc4 is not None:
        j = btc4['closed'].searchsorted(cutoff, side='right') - 1
        if j >= 210:
            b = btc4.iloc[j]
            slope = (b['ema50'] - btc4['ema50'].iloc[j - 12]) / b['ema50'] if b['ema50'] else 0
            out['btc_trend4h'] = _trend_label(b['close'], b['ema50'],
                                              b['ema200'], slope)
    if btc1h is not None and pair != 'BTC/USDT:USDT':
        # Returns must be joined by TIME, not by row position: pairs with
        # different gaps would otherwise be paired with the wrong hours.
        a = df.loc[df['dt'] <= cutoff, ['dt', 'ret']].tail(60)
        b = btc1h.loc[btc1h['dt'] <= cutoff, ['dt', 'ret']].tail(60)
        m = a.merge(b, on='dt', suffixes=('_a', '_b')).dropna()
        if len(m) >= 45 and m['ret_a'].std() > 0 and m['ret_b'].std() > 0:
            out['btc_corr'] = float(np.corrcoef(m['ret_a'], m['ret_b'])[0, 1])
    f = funding.get(pair)
    if f is not None and len(f):
        ms = int(entry_dt.timestamp() * 1000)
        idx = f['ts'].searchsorted(ms, side='right') - 1
        if idx >= 0:
            out['funding'] = float(f['rate'].iloc[idx])
    return out


def _trend_label(close, ema50, ema200, slope):
    if pd.isna(ema50) or pd.isna(ema200):
        return None
    if close > ema50 > ema200 and slope > 0:
        return 'up'
    if close < ema50 < ema200 and slope < 0:
        return 'down'
    return 'mixed'


def _bucket(values, edges):
    for i, (lo, hi) in enumerate(edges):
        if (lo is None or values >= lo) and (hi is None or values < hi):
            return f'[{lo},{hi})'
    return None


def _bh(pvals):
    n = len(pvals)
    order = np.argsort(pvals)
    q = np.ones(n)
    prev = 1.0
    for rank, idx in enumerate(reversed(order), start=1):
        k = n - rank + 1
        prev = min(prev, pvals[idx] * n / k)
        q[idx] = prev
    return q


def _welch(a, b):
    if len(a) < 5 or len(b) < 5:
        return 1.0
    va, vb = np.var(a, ddof=1), np.var(b, ddof=1)
    se = math.sqrt(va / len(a) + vb / len(b))
    if se == 0:
        return 1.0
    from math import erf, sqrt
    z = abs(np.mean(a) - np.mean(b)) / se
    return 2 * (1 - 0.5 * (1 + erf(z / sqrt(2))))


NUM_EDGES = {
    'atr_pct': [(None, 0.004), (0.004, 0.008), (0.008, 0.015),
                (0.015, None)],
    'vol_z': [(None, -0.5), (-0.5, 0.5), (0.5, 1.5), (1.5, None)],
    'dist_ema20': [(None, -1), (-1, 0), (0, 1), (1, None)],
    'btc_corr': [(None, 0.2), (0.2, 0.5), (0.5, 0.8), (0.8, None)],
    'funding': [(None, -0.00005), (-0.00005, 0.00005),
                (0.00005, 0.0002), (0.0002, None)],
    'hour': [(None, 6), (6, 12), (12, 18), (18, None)],
}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--trades', required=True)
    ap.add_argument('--strategy', required=True,
                    help='strategy key, or "flat" with --flat')
    ap.add_argument('--flat', action='store_true',
                    help='the file has a top-level trades list (C2/gold)')
    ap.add_argument('--json', required=True)
    ap.add_argument('--is-share', type=float, default=0.70)
    ap.add_argument('--min-n', type=int, default=10)
    args = ap.parse_args(argv)
    data = json.loads(Path(args.trades).read_text())
    if args.flat:
        trades = data.get('trades') or data.get('_trades') or []
    else:
        trades = (data['strategies'][args.strategy]['trades'])
    trades = sorted(trades, key=lambda t: str(t['entry_dt']))
    pairs = sorted({t['pair'] for t in trades})
    frames = {p: _load(p) for p in pairs}
    htf4 = {p: _htf(f, '4h') for p, f in frames.items() if f is not None}
    htf1d = {p: _htf(f, '1D') for p, f in frames.items() if f is not None}
    btc1h = frames.get('BTC/USDT:USDT')
    btc4 = htf4.get('BTC/USDT:USDT')
    funding = {p: _funding(p) for p in pairs}

    rows = []
    for t in trades:
        entry = pd.Timestamp(t['entry_dt'])
        if entry.tzinfo is None:
            entry = entry.tz_localize('UTC')
        f = features_for(entry, t['pair'], t['side'], frames, htf4, htf1d,
                         btc4 if t['pair'] != 'BTC/USDT:USDT' else None,
                         btc1h, funding)
        if f:
            f['r'] = float(t['r'])
            f['reason'] = t.get('reason')
            f['regime'] = t.get('regime')
            rows.append(f)
    n = len(rows)
    if n < 40:
        print(json.dumps({'error': f'only {n} trades with features'}))
        return 2
    rows.sort(key=lambda r: r['entry_dt'])
    cut = rows[int(n * args.is_share)]['entry_dt']
    is_rows = [r for r in rows if r['entry_dt'] < cut]
    oos_rows = [r for r in rows if r['entry_dt'] >= cut]

    def stats(rs):
        r = np.array([x['r'] for x in rs], dtype=float)
        if len(r) == 0:
            return {'n': 0}
        wins = r[r > 0]
        losses = r[r < 0]
        return {'n': int(len(r)), 'exp': round(float(r.mean()), 4),
                'win': round(float((r > 0).mean() * 100), 1),
                'pf': round(float(wins.sum() / -losses.sum()), 3)
                if losses.sum() < 0 else None,
                'tot': round(float(r.sum()), 2)}

    tests = []
    for feature in FEATURE_HELP:
        vals = [r.get(feature) for r in rows]
        if all(v is None for v in vals):
            continue
        if feature in NUM_EDGES:
            buckets = {}
            for r in rows:
                v = r.get(feature)
                if v is None:
                    continue
                key = _bucket(float(v), NUM_EDGES[feature])
                if key:
                    buckets.setdefault(key, []).append(r)
        else:
            buckets = {}
            for r in rows:
                v = r.get(feature)
                if v is None:
                    continue
                buckets.setdefault(str(v), []).append(r)
        is_ids = {id(x) for x in is_rows}
        for key, group in sorted(buckets.items()):
            if len(group) < args.min_n:
                continue
            # Significance and the FDR family are computed on the IN-SAMPLE
            # half only (V17 audit A2-F1): testing on the pooled stream lets
            # the holdout choose the bucket. The full-sample and out-of-sample
            # numbers are descriptive and never enter the decision.
            g_ids = {id(x) for x in group}
            g = np.array([x['r'] for x in group if id(x) in is_ids])
            rest = np.array([x['r'] for x in is_rows if id(x) not in g_ids])
            if len(g) < 5:
                continue
            p = _welch(g, rest)
            tests.append({'feature': feature, 'bucket': key,
                          'stats': stats(group),
                          'is_p': round(float(p), 6),
                          'vs_rest_p': round(float(p), 6),
                          'p_basis': 'in_sample_only',
                          'is': stats([x for x in group if id(x) in is_ids]),
                          'oos': stats([x for x in group
                                        if id(x) not in is_ids])})
    if tests:
        q = _bh([t['vs_rest_p'] for t in tests])
        for t, qv in zip(tests, q):
            t['q'] = round(float(qv), 4)
    # Pre-registered combination: trade only with the higher-timeframe trend.
    combo = {}
    for name, keep in (
            ('trend4h_aligned',
             lambda r: (r.get('side') == 'LONG' and r.get('trend4h') == 'up')
             or (r.get('side') == 'SHORT' and r.get('trend4h') == 'down')),
            ('btc_trend_aligned',
             lambda r: (r.get('side') == 'LONG'
                        and r.get('btc_trend4h') == 'up')
             or (r.get('side') == 'SHORT'
                 and r.get('btc_trend4h') == 'down')),
            ('both_aligned',
             lambda r: ((r.get('side') == 'LONG'
                         and r.get('trend4h') == 'up'
                         and r.get('btc_trend4h') == 'up')
                        or (r.get('side') == 'SHORT'
                            and r.get('trend4h') == 'down'
                            and r.get('btc_trend4h') == 'down')))):
        kept = [r for r in rows if keep(r)]
        combo[name] = {'all': stats(kept),
                       'is': stats([r for r in is_rows if keep(r)]),
                       'oos': stats([r for r in oos_rows if keep(r)])}
    out = {'tool': 'tools/feature_conditioning.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'trades': str(args.trades), 'strategy': args.strategy,
           'feature_help': FEATURE_HELP,
           'n_trades': n, 'split_cutoff': cut,
           'baseline': {'all': stats(rows), 'is': stats(is_rows),
                        'oos': stats(oos_rows)},
           'tests': sorted(tests, key=lambda t: t['q']),
           'combinations': combo,
           'bh_fdr_family': len(tests), 'min_n': args.min_n}
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + '\n')
    print(f"{args.strategy}: {n} trades | base exp "
          f"{out['baseline']['all']['exp']:+.3f}R | "
          f"OOS {out['baseline']['oos']['exp']:+.3f}R")
    for name, c in combo.items():
        a, o = c['all'], c['oos']
        print(f"  {name:20} n={a.get('n',0):3d} exp={a.get('exp',0):+.3f}R "
              f"(OOS n={o.get('n',0):3d} exp={o.get('exp',0):+.3f}R)")
    strong = [t for t in out['tests'] if t['q'] < 0.10 and t['stats']['n'] >= 30]
    print(f"  significant buckets (q<0.10, n>=30): {len(strong)}")
    for t in strong[:6]:
        print(f"    {t['feature']}={t['bucket']} n={t['stats']['n']} "
              f"exp={t['stats']['exp']:+.3f} q={t['q']} "
              f"OOS={t['oos'].get('exp')}")
    print('written', path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
