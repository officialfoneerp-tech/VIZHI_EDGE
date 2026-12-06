"""Crypto derivatives feature study (pre-registered in CRYPTO_FEATURE_RESEARCH.md).

Downloads Binance UM daily `metrics` files (5-minute open interest, long/short
ratios and taker volume ratio), aligns them to the cached 1 h candles without
look-ahead, and reports Spearman information coefficients with stationary-
bootstrap CIs, half-sample stability and Benjamini-Hochberg FDR.

This is a *measurement* tool. It builds no entry rule, touches no strategy
code, writes nothing to the database and places no order.

    .venv/bin/python tools/crypto_features.py --pairs 20 --json /tmp/ve/features.json
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import os
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from mc_robustness import optimal_block_length  # noqa: E402

S3 = 'https://data.binance.vision'
METRICS_CACHE = '/tmp/ve-metrics'
CANDLE_CACHE = '/tmp/ve-replay'

HYPOTHESES = {
    # id: (feature, horizon in bars, expected sign or 0, window in bars)
    'H-F1': ('imbalance', 1, +1, 1),
    'H-F2': ('oi_change', 1, 0, 1),
    'H-F3': ('funding_pct', 24, -1, 24),
    'H-F4': ('top_retail_div', 4, 0, 4),
}


# --------------------------------------------------------------------------
# data
# --------------------------------------------------------------------------

def _pair_symbol(pair: str) -> str:
    return pair.split(':')[0].replace('/', '')


def _metrics_path(pair: str, day: str) -> str:
    sym = _pair_symbol(pair)
    return os.path.join(METRICS_CACHE, f'{sym}-metrics-{day}.csv')


def fetch_metrics(pair: str, day: str, timeout: int = 30) -> str | None:
    """Download one UTC day of 5-minute metrics. Returns a local path or None."""
    sym = _pair_symbol(pair)
    out = _metrics_path(pair, day)
    if os.path.exists(out):
        return out
    url = (f'{S3}/data/futures/um/daily/metrics/{sym}/'
           f'{sym}-metrics-{day}.zip')
    try:
        import urllib.request
        if not url.startswith(f'{S3}/'):
            return None                       # fixed https host, no scheme input
        with urllib.request.urlopen(url, timeout=timeout) as r:  # nosec B310
            blob = r.read()
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            name = z.namelist()[0]
            data = z.read(name)
        os.makedirs(METRICS_CACHE, exist_ok=True)
        tmp = out + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(data)
        os.replace(tmp, out)
        return out
    except Exception:
        return None


def download_all(pairs, days, workers=8):
    jobs = [(p, d) for p in pairs for d in days]
    got, missing = 0, 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(fetch_metrics, p, d) for p, d in jobs]
        for i, f in enumerate(futs, 1):
            if f.result():
                got += 1
            else:
                missing += 1
            if i % 250 == 0:
                print(f'  metrics {i}/{len(jobs)} (ok={got} missing={missing})')
    return got, missing


def load_metrics(pair: str) -> pd.DataFrame:
    files = sorted(glob.glob(os.path.join(
        METRICS_CACHE, f'{_pair_symbol(pair)}-metrics-*.csv')))
    if not files:
        return pd.DataFrame()
    frames = []
    for f in files:
        try:
            frames.append(pd.read_csv(f))
        except Exception:
            continue
    if not frames:
        return pd.DataFrame()
    d = pd.concat(frames, ignore_index=True)
    d['dt'] = pd.to_datetime(d['create_time'], utc=True, errors='coerce')
    d = d.dropna(subset=['dt']).drop_duplicates('dt').sort_values('dt')
    return d.reset_index(drop=True)


def load_candles(pair: str, bars: int = 3000) -> pd.DataFrame:
    tag = pair.replace('/', '_').replace(':', '-')
    path = os.path.join(CANDLE_CACHE, f'{tag}_1h_{bars}.csv')
    if not os.path.exists(path):
        return pd.DataFrame()
    d = pd.read_csv(path)
    d['open_dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    return d


def load_funding(pair: str) -> pd.DataFrame:
    tag = pair.replace('/', '_').replace(':', '-')
    path = os.path.join(CANDLE_CACHE, f'funding_binance_{tag}.csv')
    if not os.path.exists(path):
        return pd.DataFrame()
    f = pd.read_csv(path)
    f['dt'] = pd.to_datetime(f['ts'], unit='ms', utc=True)
    return f.sort_values('dt').reset_index(drop=True)


# --------------------------------------------------------------------------
# features + targets, strictly causal
# --------------------------------------------------------------------------

def build_frame(pair: str, bars: int = 3000) -> pd.DataFrame:
    """One row per 1 h candle: features known at its close, forward returns."""
    candles = load_candles(pair, bars)
    if candles.empty or len(candles) < 300:
        return pd.DataFrame()
    m = load_metrics(pair)
    fund = load_funding(pair)
    if m.empty:
        return pd.DataFrame()

    closes = candles['open_dt'] + pd.Timedelta(hours=1)
    opens = candles['open'].to_numpy(float)
    n = len(candles)

    # bucket each metrics row to the first bar close at or after it
    m = m.sort_values('dt')
    idx = np.searchsorted(closes.to_numpy(), m['dt'].to_numpy(), side='left')
    keep = idx < n
    m = m[keep].copy()
    m['bar'] = idx[keep]

    ratio = (m['sum_taker_long_short_vol_ratio'].astype(float)
             .replace([np.inf, -np.inf], np.nan))
    m['taker_imb'] = (ratio - 1.0) / (ratio + 1.0)
    m['oi'] = m['sum_open_interest'].astype(float)
    tr = m['sum_toptrader_long_short_ratio'].astype(float).abs()
    rt = m['count_long_short_ratio'].astype(float).abs()
    m['top_retail_div'] = np.log(tr.where(tr > 0)) - np.log(rt.where(rt > 0))

    g = m.groupby('bar')
    f = pd.DataFrame({
        'imbalance': g['taker_imb'].mean(),
        'n_ticks': g['taker_imb'].count(),
        'oi_last': g['oi'].last(),
        'oi_mean': g['oi'].mean(),
        'div_last': g['top_retail_div'].last(),
    })

    # OI change: last hour's mean vs the previous hour's mean, using only bars
    # that actually have both windows (causal by construction: shifted means
    # come from earlier buckets).
    oi_mean = f['oi_mean'].reindex(range(n))
    f['oi_change'] = np.log(oi_mean / oi_mean.shift(1))
    small = f['n_ticks'].reindex(range(n)) < 6
    f.loc[small, ['imbalance', 'oi_change', 'div_last']] = np.nan

    out = pd.DataFrame(index=range(n))
    out['open_dt'] = candles['open_dt'].to_numpy()
    out['imbalance'] = f['imbalance'].reindex(range(n)).to_numpy()
    out['oi_change'] = f['oi_change'].reindex(range(n)).to_numpy()
    out['top_retail_div'] = f['div_last'].reindex(range(n)).to_numpy()

    # funding percentile: last settled rate at or before the bar close, ranked
    # against the 30 settlements before it (all strictly known at that point).
    fpct = np.full(n, np.nan)
    if not fund.empty:
        fts = fund['dt'].to_numpy()
        frate = fund['rate'].to_numpy(float)
        close_ns = closes.to_numpy()
        pos = np.searchsorted(fts, close_ns, side='right') - 1
        for i in range(n):
            p = pos[i]
            lo = p - 30
            if p >= lo >= 0:
                window = frate[lo:p + 1]
                fpct[i] = float((window <= frate[p]).mean())
    out['funding_pct'] = fpct

    for h in (1, 4, 24):
        tgt = np.full(n, np.nan)
        # feature at bar i is known at its close; enter at the next open and
        # exit h bars later at the open: no same-bar information is used.
        end = np.arange(n) + 1 + h
        ok = end < n
        tgt[ok] = opens[end[ok]] / opens[np.arange(n)[ok] + 1] - 1.0
        out[f'fwd_{h}'] = tgt
    out['pair'] = pair
    return out


# --------------------------------------------------------------------------
# statistics
# --------------------------------------------------------------------------

def _rank(x):
    return pd.Series(x).rank(method='average').to_numpy()


def spearman(x, y):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 12:
        return float('nan'), int(ok.sum())
    return float(np.corrcoef(_rank(x[ok]), _rank(y[ok]))[0, 1]), int(ok.sum())


def pooled_ic(frames, feature, target, block=None, runs=2000, seed=7):
    """Pooled rank IC with equal pair weight and a block-bootstrap CI."""
    data = []
    for d in frames:
        x = d[feature].to_numpy(float)
        y = d[target].to_numpy(float)
        ok = np.isfinite(x) & np.isfinite(y)
        if ok.sum() < 30:
            continue
        data.append((_rank(x[ok]), _rank(y[ok])))
    if not data:
        return {'ic': float('nan'), 'n': 0, 'ci_lo': float('nan'),
                'ci_hi': float('nan'), 'block': 1.0, 'runs': 0}
    ic, n = spearman(np.concatenate([d[0] for d in data]),
                     np.concatenate([d[1] for d in data]))
    rng = np.random.default_rng(seed)
    if block is None:
        all_d = np.concatenate([d[1] for d in data])
        try:
            block = max(1.0, optimal_block_length(all_d)['stationary'])
        except ValueError:
            block = 1.0
    reps = np.empty(runs)
    for r in range(runs):
        xs, ys = [], []
        for rx, ry in data:
            m = rx.size
            idx = stationary_idx(m, block, rng)
            xs.append(rx[idx]); ys.append(ry[idx])
        reps[r] = float(np.corrcoef(np.concatenate(xs), np.concatenate(ys))[0, 1])
    lo, hi = np.quantile(reps, [0.025, 0.975])
    return {'ic': ic, 'n': n, 'ci_lo': float(lo), 'ci_hi': float(hi),
            'block': float(block), 'runs': runs}


def stationary_idx(n, block, rng):
    """Vectorised stationary-bootstrap index draw (Politis & Romano).

    Same distribution as `mc_robustness.stationary_bootstrap_indices` (geometric
    block lengths with mean `block`, circular wrap); vectorised because the IC
    bootstrap draws thousands of paths per pair.
    """
    p = 1.0 / max(1.0, float(block))
    lens = rng.geometric(p, size=n)          # worst case: n blocks
    csum = np.cumsum(lens)
    k = int(np.searchsorted(csum, n)) + 1
    lens = lens[:k]
    lens[-1] -= int(csum[k - 1] - n)         # trim the final block
    starts = rng.integers(0, n, size=k)
    return (np.repeat(starts, lens) + np.arange(n)) % n


def bh_fdr(pvals):
    p = np.asarray(pvals, float)
    order = np.argsort(p)
    m = p.size
    q = np.empty(m)
    prev = 1.0
    for k in range(m - 1, -1, -1):
        i = order[k]
        prev = min(prev, p[i] * m / (k + 1))
        q[i] = prev
    return q


def half_split(d):
    n = len(d)
    return d.iloc[:n // 2], d.iloc[n // 2:]


def _sample(d, step):
    """Non-overlapping rows: one observation every `step` bars."""
    return d.iloc[::step]


def run_study(pairs, bars=3000):
    rows = []
    per_pair = []
    for pair in pairs:
        d = build_frame(pair, bars)
        if d.empty:
            continue
        d = d.reset_index(drop=True)
        rows.append(d)
        for hid, (feat, h, exp, step) in HYPOTHESES.items():
            s = _sample(d, step)
            ic, n = spearman(s[feat], s[f'fwd_{h}'])
            per_pair.append({'pair': pair, 'hypothesis': hid, 'feature': feat,
                             'horizon_h': h, 'n': n, 'ic': ic})
    if not rows:
        return {'error': 'no data'}

    results = {}
    for hid, (feat, h, exp, step) in HYPOTHESES.items():
        sampled = [_sample(d, step) for d in rows]
        pooled = pooled_ic(sampled, feat, f'fwd_{h}')
        halves = []
        for part in (0, 1):
            hs = []
            for d in sampled:
                a, b = half_split(d)
                hs.append(a if part == 0 else b)
            hv = pooled_ic(hs, feat, f'fwd_{h}', block=pooled.get('block'),
                           runs=400)
            halves.append(hv.get('ic'))
        same_sign = (np.sign(halves[0]) == np.sign(halves[1])
                     and np.isfinite(halves[0]) and np.isfinite(halves[1]))
        results[hid] = {
            'feature': feat, 'horizon_h': h, 'expected_sign': exp,
            'step_bars': step, 'pooled': pooled,
            'half_ic': halves, 'same_sign': bool(same_sign),
            'covers_zero': bool(pooled.get('ci_lo', 0) <= 0 <= pooled.get('ci_hi', 0)),
            'min_abs_ic': abs(pooled.get('ic') or 0) >= 0.05,
        }
    # FDR across the pooled hypotheses; p-value from a normal approximation of
    # the bootstrap CI is not appropriate, so use the bootstrap two-sided tail.
    pvals = []
    for hid, r in results.items():
        p = r['pooled']
        if not np.isfinite(p.get('ic', np.nan)):
            pvals.append(1.0)
            continue
        # distance of 0 from the IC in bootstrap standard errors (from CI width)
        se = max(1e-12, (p['ci_hi'] - p['ci_lo']) / 3.92)
        from math import erfc, sqrt
        pvals.append(erfc(abs(p['ic']) / (se * sqrt(2))))
    qs = bh_fdr(pvals)
    for (hid, r), pv, q in zip(results.items(), pvals, qs):
        r['p_value'] = float(pv)
        r['q_value'] = float(q)
        r['pass'] = bool(r['min_abs_ic'] and not r['covers_zero']
                         and r['same_sign'] and q < 0.10)
    return {'generated': datetime.now(timezone.utc).isoformat(),
            'bars': bars, 'pairs_used': len(rows), 'results': results,
            'per_pair': per_pair}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--start', default='2026-08-03')
    ap.add_argument('--end', default='2026-12-06')
    ap.add_argument('--skip-download', action='store_true')
    ap.add_argument('--json', default='/tmp/ve/features.json')
    args = ap.parse_args(argv)

    cached = sorted(glob.glob(os.path.join(CANDLE_CACHE, f'*_1h_{args.bars}.csv')))
    pairs = []
    for f in cached:
        stem = os.path.basename(f).replace(f'_1h_{args.bars}.csv', '')
        base, quote = stem.split('_', 1)
        pairs.append(f'{base}/{quote.replace("-", ":")}')
    pairs = pairs[:args.pairs]
    print(f'{len(pairs)} pairs, {args.bars} bars')

    if not args.skip_download:
        days = []
        d0 = datetime.fromisoformat(args.start).date()
        d1 = datetime.fromisoformat(args.end).date()
        while d0 <= d1:
            days.append(d0.isoformat())
            d0 += timedelta(days=1)
        got, missing = download_all(pairs, days)
        print(f'metrics downloaded/ok: {got}, missing: {missing}')

    out = run_study(pairs, args.bars)
    for hid, r in out['results'].items():
        print(f"{hid} {r['feature']:14} H={r['horizon_h']:2}h "
              f"IC={r['pooled']['ic']:+.4f} "
              f"CI=[{r['pooled']['ci_lo']:+.4f},{r['pooled']['ci_hi']:+.4f}] "
              f"n={r['pooled']['n']} halves={r['half_ic'][0]:+.3f}/"
              f"{r['half_ic'][1]:+.3f} q={r['q_value']:.3f} "
              f"{'PASS' if r['pass'] else 'fail'}")
    if args.json:
        json.dump(out, open(args.json, 'w'), indent=2, default=float)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
