#!/usr/bin/env python3
"""V19-E1 — validate the frozen Volatility Expansion + Funding Tailwind rule
on genuinely unseen Binance USD-M data (pre-2024-12-14) and additional market
regimes. No threshold or parameter tuning: the fixed V19-CORR1 rule is used.

    /home/ubuntu/edge-v14/.venv/bin/python tools/v19_unseen_validation.py \
      --manifest research/external_tech/evidence/v19/unseen_data_manifest.json \
      --json research/external_tech/evidence/v19/unseen_validation.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from v19_vol_funding import (THRESHOLD, stats, replay_pair_gate_first,  # noqa: E402
                             TF_MS)
import v18_mechanisms as vm  # noqa: E402

CACHE = '/tmp/ve-v19'
V18_CACHE = '/tmp/ve-qual/binance'
GATE_MIN_N = 40
GATE_MIN_PF = 1.10
GATE_MIN_POSITIVE_YEAR_SHARE = 0.60


def prepare_unseen(raw):
    """Resample 1h candles to aligned complete 4h bars + frozen indicators."""
    d = raw.rename(columns={str(c).lower(): str(c).lower() for c in raw.columns})
    if 'close' not in d.columns and 'c' in d.columns:
        d = d.rename(columns={'o': 'open', 'h': 'high', 'l': 'low',
                              'c': 'close', 'v': 'volume'})
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.set_index('dt').resample('4h').agg({
        'ts': 'first', 'open': 'first', 'high': 'max', 'low': 'min',
        'close': 'last', 'volume': 'sum'}).dropna().reset_index(names='bucket')
    # Drop a partial first bucket when the raw listing time is not on the 4h
    # grid (and any non-aligned bucket).
    d = d[(d['ts'].astype('int64') % TF_MS) == 0].reset_index(drop=True)
    c = d['close'].astype(float)
    h, l = d['high'].astype(float), d['low'].astype(float)
    d['ema20'] = c.ewm(span=20, adjust=False).mean()
    d['ema50'] = c.ewm(span=50, adjust=False).mean()
    d['ema200'] = c.ewm(span=200, adjust=False).mean()
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()],
                   axis=1).max(axis=1)
    d['atr'] = tr.rolling(14).mean()
    d['atr_pct'] = d['atr'] / c
    vals = d['atr_pct'].to_numpy(dtype=float)
    pct = np.full(len(d), np.nan, dtype=float)
    for i in range(len(d)):
        lo = max(0, i - 100)
        win = vals[lo:i]
        if len(win) >= 20 and not np.isnan(vals[i]):
            pct[i] = float((win <= vals[i]).mean())
    d['atr_pct_rank'] = pct
    return d


def load_unseen(pair, tag):
    cpath = f'{CACHE}/binance/{tag}_1h.csv.gz'
    fpath = f'{CACHE}/funding/binance_{tag}.csv'
    raw = pd.read_csv(cpath)
    raw.columns = [str(c).lower() for c in raw.columns]
    d = prepare_unseen(raw)
    f = pd.read_csv(fpath).sort_values('ts')
    funding = sorted((int(ts), float(rate)) for ts, rate in
                     zip(f['ts'], f['rate']))
    first_funding = int(funding[0][0])
    d = d[d['ts'].astype('int64') >= first_funding].reset_index(drop=True)
    return raw, d, funding


def _stats_group(rows, keyfn):
    g = defaultdict(list)
    for r in rows:
        g[str(keyfn(r))].append(r)
    return {k: stats(v) for k, v in sorted(g.items())}


def add_context(rows, btc):
    btc_ts = btc['ts'].astype('int64').to_numpy()
    btc_c = btc['close'].astype(float).to_numpy()
    btc_e50 = btc['ema50'].astype(float).to_numpy()
    btc_e200 = btc['ema200'].astype(float).to_numpy()
    btc_av = (btc['atr'] / btc['close']).astype(float).to_numpy()
    out = []
    for r in rows:
        sig_ts = int(r['entry_ms']) - TF_MS
        idx = int(np.searchsorted(btc_ts, sig_ts, side='left'))
        if idx >= len(btc_ts) or btc_ts[idx] != sig_ts:
            idx = int(np.searchsorted(btc_ts, sig_ts, side='right')) - 1
        j = idx
        c, e50, e200 = btc_c[j], btc_e50[j], btc_e200[j]
        prev = btc_e50[max(0, j - 6)]
        slope = e50 - prev
        if c > e50 > e200 and slope > 0:
            trend = 'bull'
        elif c < e50 < e200 and slope < 0:
            trend = 'bear'
        else:
            trend = 'range'
        win = btc_av[max(0, j - 199):j + 1]
        pct = float((win <= win[-1]).mean()) if len(win) > 20 else None
        vol = 'high' if pct is not None and pct >= 0.70 else (
            'low' if pct is not None and pct <= 0.30 else 'mid')
        item = dict(r)
        item['btc_trend'] = trend
        item['btc_vol'] = vol
        item['calendar_year'] = int(pd.Timestamp(r['entry_dt'], tz='UTC').year)
        item['carry_entry'] = (None if r.get('carry_entry') is None
                               else round(float(r['carry_entry']), 8))
        out.append(item)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--json', required=True)
    ap.add_argument('--threshold', type=float, default=THRESHOLD)
    args = ap.parse_args(argv)
    man = json.load(open(args.manifest))
    if not man.get('all_funding_ok'):
        raise SystemExit('unseen funding manifest is not all ok; refusing')
    pairs = [e['pair'] for e in man['pairs']]
    frames, funding_by, raw_meta = {}, {}, {}
    max_unseen_ts, min_v18_ts = 0, 10**30
    v18_path = Path(V18_CACHE) / f"{pairs[0].replace('/', '_').replace(':', '-')}_1h_17520.csv"
    if v18_path.exists():
        min_v18_ts = int(pd.read_csv(v18_path, usecols=['ts'])['ts'].min())
    for e in man['pairs']:
        p = e['pair']
        tag = p.replace('/', '_').replace(':', '-')
        raw, d, funding = load_unseen(p, tag)
        frames[p] = d
        funding_by[p] = {'rows': funding}
        max_unseen_ts = max(max_unseen_ts,
                            int(raw['ts'].max()))
        raw_meta[p] = {
            'raw_candles': len(raw), 'analysis_bars_4h': len(d),
            'analysis_first': str(pd.Timestamp(int(d['ts'].iloc[0]), unit='ms', tz='UTC')),
            'analysis_last': str(pd.Timestamp(int(d['ts'].iloc[-1]), unit='ms', tz='UTC')),
            'funding_rows': len(funding),
        }
    if max_unseen_ts >= min_v18_ts:
        raise SystemExit(f'data overlap! unseen max {max_unseen_ts} >= V18 min {min_v18_ts}')

    filtered_rows, base_rows = [], []
    for p in pairs:
        d = frames[p]
        f = funding_by[p]
        filtered_rows.extend(replay_pair_gate_first(p, d, f, threshold=args.threshold))
        base_rows.extend(replay_pair_gate_first(p, d, f, threshold=None))
    filtered_rows.sort(key=lambda r: (r['entry_ms'], r['pair']))
    base_rows.sort(key=lambda r: (r['entry_ms'], r['pair']))
    btc = frames['BTC/USDT:USDT']
    fctx = add_context(filtered_rows, btc)
    bctx = add_context(base_rows, btc)

    years = _stats_group(fctx, lambda r: r['calendar_year'])
    year_rows = {k: v for k, v in years.items() if v.get('n', 0) >= 5}
    positive_years = sum(1 for v in year_rows.values() if (v.get('exp') or 0) > 0)
    positive_share = (positive_years / len(year_rows)) if year_rows else 0.0
    f_all = stats(fctx)
    b_all = stats(bctx)
    gate = {
        'n_ge_40': (f_all.get('n') or 0) >= GATE_MIN_N,
        'positive_expectancy': (f_all.get('exp') or 0) > 0,
        'pf_ge_1_10': (f_all.get('pf') or 0) >= GATE_MIN_PF,
        'year_positive_share_ge_60pct': positive_share >= GATE_MIN_POSITIVE_YEAR_SHARE,
        'beats_unfiltered_baseline_expectancy': (f_all.get('exp') or 0) > (b_all.get('exp') or 0),
    }
    verdict = 'PASS' if all(gate.values()) else (
        'INSUFFICIENT' if (f_all.get('n') or 0) < GATE_MIN_N else 'FAIL')
    out = {
        'tool': 'tools/v19_unseen_validation.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'trial_id': 'V19-E1',
        'threshold': args.threshold,
        'data': {
            'manifest': args.manifest,
            'period_end_exclusive': man['period_end_exclusive'],
            'max_unseen_candle_ms': max_unseen_ts,
            'v18_min_candle_ms': min_v18_ts if min_v18_ts < 10**30 else None,
            'overlap_bars': 0 if max_unseen_ts < min_v18_ts else 1,
            'pairs': raw_meta,
            'funding_coverage': {e['pair']: e['funding_coverage']
                                 for e in man['pairs']},
        },
        'gate_first': {
            'all': f_all,
            'by_year': years,
            'year_buckets_n_ge_5': len(year_rows),
            'positive_year_buckets': positive_years,
            'positive_year_share': round(positive_share, 3),
            'by_btc_trend': _stats_group(fctx, lambda r: r['btc_trend']),
            'by_btc_vol': _stats_group(fctx, lambda r: r['btc_vol']),
            'by_side': _stats_group(fctx, lambda r: r['side']),
            'by_pair': _stats_group(fctx, lambda r: r['pair']),
            'by_reason': _stats_group(fctx, lambda r: r['reason']),
        },
        'baseline_unfiltered': {
            'all': b_all,
            'by_year': _stats_group(bctx, lambda r: r['calendar_year']),
            'by_btc_trend': _stats_group(bctx, lambda r: r['btc_trend']),
            'by_btc_vol': _stats_group(bctx, lambda r: r['btc_vol']),
            'by_side': _stats_group(bctx, lambda r: r['side']),
        },
        'acceptance_gate': gate,
        'verdict': verdict,
        'trades': filtered_rows,
    }
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print(json.dumps({k: out[k] for k in ('gate_first', 'baseline_unfiltered',
                                          'acceptance_gate', 'verdict')},
                     indent=1)[:7000])
    print('written', args.json, 'unseen trades', len(filtered_rows))
    return 0


if __name__ == '__main__':
    sys.exit(main())
