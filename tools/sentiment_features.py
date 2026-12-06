"""H-F6: crypto Fear & Greed sentiment vs forward BTC returns.

Pre-registered in CRYPTO_FEATURE_RESEARCH.md ("Addendum 2"). Downloads the
public Alternative.me index and Binance daily BTC candles (keyless, cached in
/tmp/ve-sentiment), aligns them with a one-day publication lag, and reports
rank ICs, half-sample stability and an explicit backward-looking diagnostic.

Measurement only: no strategy, no order.

    .venv/bin/python tools/sentiment_features.py --json /tmp/ve/sentiment.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from crypto_features import pooled_ic, spearman  # noqa: E402
from mc_robustness import stationary_bootstrap_indices  # noqa: E402

CACHE = '/tmp/ve-sentiment'
FNG_URL = 'https://api.alternative.me/fng/?limit=0&format=json'
KLINE_URL = 'https://api.binance.com/api/v3/klines'


def fetch_fng():
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, 'fng.json')
    if not os.path.exists(path):
        req = urllib.request.Request(FNG_URL, headers={'User-Agent': 'vizhi-research'})
        with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310
            blob = r.read()
        with open(path, 'wb') as f:
            f.write(blob)
    d = json.load(open(path))
    rows = [{'day': pd.to_datetime(int(x['timestamp']), unit='s', utc=True)
             .normalize().tz_localize(None),
             'fng': float(x['value'])} for x in d['data']]
    return pd.DataFrame(rows).drop_duplicates('day').sort_values('day')


def fetch_btc_daily():
    """Full daily BTCUSDT candles (spot), paged, cached as CSV."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, 'btc_1d.csv')
    if os.path.exists(path):
        d = pd.read_csv(path)
        d['open_dt'] = pd.to_datetime(d['open_dt'], utc=True)
        return d
    rows = []
    start = int(pd.Timestamp('2017-08-01', tz='UTC').timestamp() * 1000)
    while True:
        url = (f'{KLINE_URL}?symbol=BTCUSDT&interval=1d&limit=1000'
               f'&startTime={start}')
        req = urllib.request.Request(url, headers={'User-Agent': 'vizhi-research'})
        with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310
            batch = json.loads(r.read())
        if not batch:
            break
        rows.extend(batch)
        nxt = int(batch[-1][0]) + 86400000
        if nxt <= start or len(batch) < 1000:
            break
        start = nxt
    d = pd.DataFrame(rows, columns=['ts', 'open', 'high', 'low', 'close',
                                    'volume', 'ct', 'qv', 'n', 'tb', 'tq', 'i'])
    d = d.drop_duplicates('ts').sort_values('ts')
    d['open_dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d[['open_dt', 'open', 'high', 'low', 'close', 'volume']].to_csv(
        path, index=False)
    return d[['open_dt', 'open', 'high', 'low', 'close', 'volume']]


def build():
    fng = fetch_fng()
    btc = fetch_btc_daily()
    btc = btc.copy()
    btc['day'] = btc['open_dt'].dt.tz_localize(None).dt.normalize()
    d = btc.merge(fng, on='day', how='inner').sort_values('day').reset_index(drop=True)
    o = d['open'].to_numpy(float)
    c = d['close'].to_numpy(float)
    n = len(d)
    # conservative: feature from day D, entry at open of D+1
    f1 = np.full(n, np.nan)
    f7 = np.full(n, np.nan)
    f1[:-2] = o[2:] / o[1:-1] - 1.0
    f7[:n - 8] = o[8:] / o[1:n - 7] - 1.0
    d['fwd_1d'] = f1
    d['fwd_7d'] = f7
    d['past_7d'] = np.concatenate([[np.nan] * 7, c[7:] / c[:-7] - 1.0])
    return d


def half_ic(d, x, y):
    k = len(d) // 2
    a, _ = spearman(d[x].iloc[:k], d[y].iloc[:k])
    b, _ = spearman(d[x].iloc[k:], d[y].iloc[k:])
    return [a, b]


def bucket_forward(d, lo=25, hi=75, runs=2000, seed=4):
    """Mean forward 1d return (bps) in fear vs greed with bootstrap CIs."""
    rng = np.random.default_rng(seed)
    out = {}
    for name, mask in (('fear', d['fng'] <= lo), ('greed', d['fng'] >= hi)):
        y = d.loc[mask, 'fwd_1d'].dropna().to_numpy(float) * 1e4
        if y.size < 12:
            continue
        idx = stationary_bootstrap_indices(y.size, 5.0, runs, rng)
        m = y[idx].mean(axis=1)
        out[name] = {'n': int(y.size), 'mean_bps': float(y.mean()),
                     'ci_lo': float(np.quantile(m, .025)),
                     'ci_hi': float(np.quantile(m, .975))}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='/tmp/ve/sentiment.json')
    args = ap.parse_args(argv)
    d = build()
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'n_days': int(len(d)),
           'window': [str(d['day'].iloc[0].date()), str(d['day'].iloc[-1].date())],
           'tests': {}}
    for name, target in (('fng_1d', 'fwd_1d'), ('fng_7d', 'fwd_7d')):
        ic, n = spearman(d['fng'], d[target])
        pooled = pooled_ic([d[['fng', target]].rename(
            columns={'fng': 'x', target: 'y'})], 'x', 'y', runs=2000)
        halves = half_ic(d, 'fng', target)
        same = (np.isfinite(halves).all()
                and np.sign(halves[0]) == np.sign(halves[1]))
        out['tests'][name] = {
            'ic': ic, 'n': n, 'ci_lo': pooled['ci_lo'], 'ci_hi': pooled['ci_hi'],
            'halves': [float(x) for x in halves], 'same_sign': bool(same),
            'pass': bool(abs(ic) >= 0.05
                         and not (pooled['ci_lo'] <= 0 <= pooled['ci_hi'])
                         and same)}
    past_ic, _ = spearman(d['fng'], d['past_7d'])
    out['backward_looking_check'] = {
        'ic_fng_vs_past_7d': float(past_ic),
        'note': 'the index is built from recent price/volume: a high value here '
                'means forward IC cannot be read as predictive on its own'}
    out['buckets'] = bucket_forward(d)
    print(json.dumps(out, indent=2, default=float)[:1600])
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2, default=float)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
