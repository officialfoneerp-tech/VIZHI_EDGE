"""H-F5: historical order-book depth imbalance vs the next 1 h return.

Pre-registered in CRYPTO_FEATURE_RESEARCH.md ("Addendum: H-F5", written before
this file ran). Uses Binance UM daily `bookDepth` files: 3-second snapshots of
cumulative depth at percentage levels around mid. The feature is the mean
hourly imbalance of the ±5 % cumulative depth (equivalent to summing the
per-band deltas), computed only from snapshots inside the bar and joined to the
next-open 1 h return.

Measurement only: no strategy, no order, no database write.

    .venv/bin/python tools/depth_features.py --pairs 5 --days 30
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import os
import sys
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from crypto_features import (load_candles, pooled_ic, spearman,  # noqa: E402
                             _rank)

S3 = 'https://data.binance.vision'
CACHE = '/tmp/ve-depth'


def _sym(pair):
    return pair.split(':')[0].replace('/', '')


def fetch(pair, day):
    sym = _sym(pair)
    out = os.path.join(CACHE, f'{sym}-bookDepth-{day}.csv')
    if os.path.exists(out):
        return out
    url = (f'{S3}/data/futures/um/daily/bookDepth/{sym}/'
           f'{sym}-bookDepth-{day}.zip')
    try:
        if not url.startswith(f'{S3}/'):
            return None                       # fixed https host, no scheme input
        with urllib.request.urlopen(url, timeout=60) as r:  # nosec B310
            blob = r.read()
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            data = z.read(z.namelist()[0])
        os.makedirs(CACHE, exist_ok=True)
        tmp = out + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(data)
        os.replace(tmp, out)
        return out
    except Exception:
        return None


def download(pairs, days, workers=8):
    jobs = [(p, d) for p in pairs for d in days]
    ok = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, f in enumerate([ex.submit(fetch, p, d) for p, d in jobs], 1):
            ok += bool(f.result())
            if i % 25 == 0:
                print(f'  depth {i}/{len(jobs)} ok={ok}')
    return ok


def hourly_imbalance(pair):
    """Hourly mean of ±5 % cumulative-depth imbalance, indexed by bar OPEN."""
    files = sorted(glob.glob(os.path.join(CACHE, f'{_sym(pair)}-bookDepth-*.csv')))
    frames = []
    for f in files:
        try:
            d = pd.read_csv(f, usecols=['timestamp', 'percentage', 'depth'])
        except Exception:
            continue
        d = d[d['percentage'].isin([-5.0, 5.0])]
        if d.empty:
            continue
        piv = d.pivot_table(index='timestamp', columns='percentage',
                            values='depth', aggfunc='last')
        if -5.0 not in piv.columns or 5.0 not in piv.columns:
            continue
        bid, ask = piv[-5.0], piv[5.0]
        with np.errstate(divide='ignore', invalid='ignore'):
            imb = (bid - ask) / (bid + ask)
        s = pd.Series(imb.to_numpy(float), index=pd.to_datetime(
            piv.index, utc=True, errors='coerce')).dropna()
        s = s[s.index.notna()]
        frames.append(s)
    if not frames:
        return pd.DataFrame()
    s = pd.concat(frames).sort_index()
    s = s[~s.index.duplicated(keep='last')]
    h = s.resample('1h').mean()
    n = s.resample('1h').count()
    h = h.where(n >= 100)          # need ~100 of the 1200 3s snapshots
    return pd.DataFrame({'depth_imb': h})


def build(pair, bars=3000):
    candles = load_candles(pair, bars)
    h = hourly_imbalance(pair)
    if candles.empty or h.empty:
        return pd.DataFrame()
    # snapshot timestamps are inside the bar that opens at floor(hour)
    h.index = h.index.tz_convert('UTC') if h.index.tz else h.index.tz_localize('UTC')
    feat = h['depth_imb']
    idx = candles['open_dt']
    d = pd.DataFrame({'open_dt': idx})
    d['depth_imb'] = feat.reindex(idx).to_numpy()
    opens = candles['open'].to_numpy(float)
    n = len(candles)
    fwd = np.full(n, np.nan)
    end = np.arange(n) + 2
    ok = end < n
    fwd[ok] = opens[end[ok]] / opens[np.arange(n)[ok] + 1] - 1.0
    d['fwd_1'] = fwd
    return d.dropna(subset=['depth_imb', 'fwd_1']).reset_index(drop=True)


def quintile_spread(frames, runs=2000, seed=5):
    """Mean next-1h return (bps) per feature quintile, equal-weight pairs.

    Economic-size check: an IC says the ranking has signal, this says whether
    the top-minus-bottom spread survives the 14 bps round-trip taker cost.
    """
    rows = []
    for d in frames:
        v = d['depth_imb'].to_numpy(float)
        y = d['fwd_1'].to_numpy(float)
        ok = np.isfinite(v) & np.isfinite(y)
        v, y = v[ok], y[ok]
        if v.size < 50:
            continue
        q = pd.qcut(pd.Series(v), 5, labels=False, duplicates='drop')
        for k in range(5):
            rows.append((k, float(y[q == k].mean() * 1e4)))
    if not rows:
        return {}
    import collections
    means = collections.defaultdict(list)
    for k, bps in rows:
        means[k].append(bps)
    out = {f'Q{k + 1}': float(np.mean(means[k])) for k in range(5)}
    rng = np.random.default_rng(seed)
    spread = np.empty(runs)
    per = []
    for d in frames:
        v = d['depth_imb'].to_numpy(float)
        y = d['fwd_1'].to_numpy(float)
        ok = np.isfinite(v) & np.isfinite(y)
        v, y = v[ok], y[ok]
        if v.size < 50:
            continue
        q = pd.qcut(pd.Series(v), 5, labels=False, duplicates='drop').to_numpy()
        per.append((q, y))
    for r in range(runs):
        vals = []
        for q, y in per:
            n = y.size
            block = 6
            idx = np.empty(n, dtype=np.intp)
            pos = int(rng.integers(0, n))
            for j in range(n):
                if j and rng.random() < 1 / block:
                    pos = int(rng.integers(0, n))
                idx[j] = pos
                pos = (pos + 1) % n
            hi = y[idx][q[idx] == 4].mean()
            lo = y[idx][q[idx] == 0].mean()
            vals.append((hi - lo) * 1e4)
        spread[r] = float(np.mean(vals))
    lo, hi = np.quantile(spread, [.025, .975])
    out['Q5-Q1_bps'] = float(out['Q5'] - out['Q1'])
    out['Q5-Q1_ci_lo'] = float(lo)
    out['Q5-Q1_ci_hi'] = float(hi)
    out['cost_bps_round_trip'] = 14.0
    out['beats_cost'] = bool(lo > 14.0)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=5)
    ap.add_argument('--start', default='2026-10-01')
    ap.add_argument('--end', default='2026-10-30')
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--skip-download', action='store_true')
    ap.add_argument('--json', default='/tmp/ve/depth.json')
    args = ap.parse_args(argv)

    candle_files = sorted(glob.glob(f'/tmp/ve-replay/*_1h_{args.bars}.csv'))
    pairs = []
    for f in candle_files:
        stem = os.path.basename(f).replace(f'_1h_{args.bars}.csv', '')
        b, q = stem.split('_', 1)
        pairs.append(f'{b}/{q.replace("-", ":")}')
    prefer = ['BTC/USDT:USDT', 'ETH/USDT:USDT', 'SOL/USDT:USDT',
              'XRP/USDT:USDT', 'DOGE/USDT:USDT']
    pairs = [p for p in prefer if p in pairs] or pairs[:args.pairs]
    pairs = pairs[:args.pairs]

    d0 = date.fromisoformat(args.start)
    d1 = date.fromisoformat(args.end)
    days = [(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]
    if not args.skip_download:
        ok = download(pairs, days)
        print(f'depth files ok {ok}/{len(pairs) * len(days)}')

    frames, per_pair = [], []
    for p in pairs:
        d = build(p, args.bars)
        if d.empty:
            continue
        frames.append(d)
        ic, n = spearman(d['depth_imb'], d['fwd_1'])
        per_pair.append({'pair': p, 'n': n, 'ic': ic})
    if not frames:
        print('no usable depth/candle overlap'); return 2

    pooled = pooled_ic(frames, 'depth_imb', 'fwd_1', runs=2000)
    halves = []
    for part in (0, 1):
        hs = []
        for d in frames:
            k = len(d) // 2
            hs.append(d.iloc[:k] if part == 0 else d.iloc[k:])
        halves.append(pooled_ic(hs, 'depth_imb', 'fwd_1',
                                block=pooled.get('block'), runs=400)['ic'])
    same_sign = np.isfinite(halves).all() and np.sign(halves[0]) == np.sign(halves[1])
    passed = (abs(pooled['ic']) >= 0.05
              and not (pooled['ci_lo'] <= 0 <= pooled['ci_hi'])
              and same_sign)
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'hypothesis': 'H-F5', 'pairs': pairs,
           'spread': quintile_spread(frames),
           'window': [args.start, args.end],
           'pooled': pooled, 'half_ic': [float(x) for x in halves],
           'same_sign': bool(same_sign), 'per_pair': per_pair,
           'pass': bool(passed),
           'note': '30-day exploratory sample; a pass is not adoptable'}
    print(json.dumps(out, indent=2, default=float)[:1200])
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2, default=float)
        print('written', args.json)
    return 0 if passed else 0


if __name__ == '__main__':
    sys.exit(main())
