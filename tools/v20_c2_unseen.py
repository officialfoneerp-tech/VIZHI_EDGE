#!/usr/bin/env python3
"""V20 pre-registered C2 validation on genuinely unseen pre-2024 data.

Uses the frozen C2 rule from `/home/ubuntu/edge-research-v4` and the V19
unseen Binance USD-M cache (`/tmp/ve-v19`, ends 2024-12-14 exclusive). No
parameter is tuned; gates are fixed in V20_PREREGISTRATION.md.

    /home/ubuntu/edge/.venv/bin/python tools/v20_c2_unseen.py \
      --manifest research/external_tech/evidence/v19/unseen_data_manifest.json \
      --json research/external_tech/evidence/v20/c2_unseen_validation.json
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
sys.path.insert(0, '/home/ubuntu/edge-research-v4')
sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')

CACHE = '/tmp/ve-v19'
TF_MS = 4 * 3600_000
MIN_N = 40
MIN_PF = 1.10
MIN_YEAR_SHARE = 0.60
HOLD_START = pd.Timestamp('2026-06-14', tz='UTC')


def stats(rows):
    if not rows:
        return {'n': 0}
    r = np.asarray([x['r'] for x in rows], dtype=float)
    wins, losses = r[r > 0], -r[r < 0]
    eq = np.cumsum(r)
    dd = float((eq - np.maximum.accumulate(eq)).min()) if len(eq) else 0.0
    return {
        'n': int(len(r)),
        'win': round(float((r > 0).mean() * 100), 1),
        'exp': round(float(r.mean()), 4),
        'pf': round(float(wins.sum() / losses.sum()), 3)
        if losses.sum() > 0 else None,
        'tot': round(float(r.sum()), 2),
        'maxdd_r': round(dd, 2),
    }


def by_group(rows, keyfn):
    g = defaultdict(list)
    for r in rows:
        g[str(keyfn(r))].append(r)
    return {k: stats(v) for k, v in sorted(g.items())}


def year_stats(rows):
    def yr(r):
        return int(pd.Timestamp(r['entry_dt']).year)
    out = by_group(rows, yr)
    valid = {y: s for y, s in out.items() if s.get('n', 0) >= 5}
    pos = sum(1 for s in valid.values() if (s.get('exp') or 0) > 0)
    return {
        'by_year': out,
        'year_buckets_n_ge_5': len(valid),
        'positive_year_buckets': pos,
        'positive_year_share': round(pos / len(valid), 3) if valid else None,
    }


def prepare_unseen_state(pair):
    """Mirror regime_framework._state() on the V19 unseen 1h cache."""
    from tools.gold_oil_lab import indicators
    from tools.research_v4.crypto_trend import _atr, resample_4h
    import ta

    tag = pair.replace('/', '_').replace(':', '-')
    raw = pd.read_csv(f'{CACHE}/binance/{tag}_1h.csv.gz')
    raw.columns = [str(c).lower() for c in raw.columns]
    d = resample_4h(raw)
    d = indicators(d)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    f = pd.read_csv(f'{CACHE}/funding/binance_{tag}.csv').sort_values('ts')
    funding = sorted((int(ts), float(rate))
                     for ts, rate in zip(f['ts'], f['rate']))
    first_funding = int(funding[0][0])
    d = d[d['ts'].astype('int64') >= first_funding].reset_index(drop=True)
    return raw, d, funding


def add_context(rows, btc):
    """Attach causal BTC trend/vol context at the signal bar (V18 definition)."""
    bts = btc['ts'].astype('int64').to_numpy()
    bc = btc['c'].astype(float).to_numpy()
    be50 = btc['ema50'].astype(float).to_numpy()
    be200 = btc['ema200'].astype(float).to_numpy()
    bav = (btc['atr'] / btc['c']).astype(float).to_numpy()
    out = []
    for r in rows:
        entry_ms = int(pd.Timestamp(r['entry_dt']).timestamp() * 1000)
        sig_ts = entry_ms - TF_MS
        idx = int(np.searchsorted(bts, sig_ts, side='left'))
        if idx >= len(bts) or bts[idx] != sig_ts:
            idx = int(np.searchsorted(bts, sig_ts, side='right')) - 1
        j = max(0, min(idx, len(bts) - 1))
        slope = be50[j] - be50[max(0, j - 6)]
        if bc[j] > be50[j] > be200[j] and slope > 0:
            trend = 'bull'
        elif bc[j] < be50[j] < be200[j] and slope < 0:
            trend = 'bear'
        else:
            trend = 'range'
        win = bav[max(0, j - 199):j + 1]
        pct = float((win <= win[-1]).mean()) if len(win) > 20 else None
        vol = 'high' if pct is not None and pct >= 0.70 else (
            'low' if pct is not None and pct <= 0.30 else 'mid')
        item = dict(r)
        item['btc_trend'] = trend
        item['btc_vol'] = vol
        item['calendar_year'] = int(pd.Timestamp(r['entry_dt']).year)
        out.append(item)
    return out


def gate_e1(s):
    return {
        'n_ge_40': (s.get('n') or 0) >= MIN_N,
        'positive_expectancy': (s.get('exp') or 0) > 0,
        'pf_ge_1_10': (s.get('pf') or 0) >= MIN_PF,
        'year_positive_share_ge_60pct':
            (s.get('positive_year_share') or 0) >= MIN_YEAR_SHARE,
    }


def gate_filter(s, base_exp):
    g = gate_e1(s)
    g['beats_unseen_baseline_expectancy'] = (s.get('exp') or 0) > base_exp
    return g


def verdict(gate, n):
    if (n or 0) < MIN_N:
        return 'INSUFFICIENT'
    return 'PASS' if all(gate.values()) else 'FAIL'


def compact_trades(rows):
    keys = ('pair', 'side', 'entry', 'exit', 'risk0', 'r', 'r_gross',
            'cost_r', 'funding_r', 'reason', 'regime', 'bars', 'entry_dt',
            'exit_available_dt', 'dt', 'btc_trend', 'btc_vol')
    return [{k: r.get(k) for k in keys if k in r} for r in rows]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    from tools.research_v4 import regime_framework as rf
    from tools.strategy_replay import DEFAULT_PAIRS
    from tools.c2_variants import simulate_pair_variant

    man = json.load(open(args.manifest))
    if not man.get('all_funding_ok'):
        raise SystemExit('unseen manifest is not all funding_ok; refusing')
    pairs = [e['pair'] for e in man['pairs']]
    tags = {e['pair']: e['pair'].replace('/', '_').replace(':', '-')
            for e in man['pairs']}

    # ---- adapter validation: reproduce the committed 730d baseline ----
    committed = json.load(open(
        ROOT / 'research/external_tech/evidence/strategy/c2_variants.json'
    ))['variants']['baseline']['trades']
    core_pairs = DEFAULT_PAIRS[:8]
    states_v18 = {p: rf._state(p) for p in core_pairs}
    v18_rows = []
    for p in core_pairs:
        v18_rows.extend(simulate_pair_variant(p, variant='baseline',
                                              state=states_v18[p]))
    v18_rows.sort(key=lambda r: (str(r['entry_dt']), r['pair']))
    c_sorted = sorted(committed, key=lambda r: (str(r['entry_dt']), r['pair']))
    mismatches = 0
    if len(v18_rows) != len(c_sorted):
        mismatches += abs(len(v18_rows) - len(c_sorted))
    else:
        for a, b in zip(v18_rows, c_sorted):
            if (a['pair'] != b['pair'] or a['entry_dt'] != b['entry_dt']
                    or a['side'] != b['side']
                    or abs(float(a['r']) - float(b['r'])) > 1e-9):
                mismatches += 1
    adapter = {
        'v18_baseline_recomputed': len(v18_rows),
        'v18_baseline_committed': len(c_sorted),
        'mismatches': mismatches,
        'ok': mismatches == 0,
    }
    if mismatches:
        raise SystemExit(f'adapter validation failed: {adapter}')

    # ---- unseen states ----
    frames, funding_by, raw_meta = {}, {}, {}
    max_unseen_ts = 0
    for p in pairs:
        raw, d, funding = prepare_unseen_state(p)
        frames[p] = d
        funding_by[p] = funding
        max_unseen_ts = max(max_unseen_ts, int(raw['ts'].max()))
        raw_meta[p] = {
            'raw_candles': len(raw),
            'analysis_bars_4h': len(d),
            'analysis_first': str(pd.Timestamp(int(d['ts'].iloc[0]), unit='ms', tz='UTC')),
            'analysis_last': str(pd.Timestamp(int(d['ts'].iloc[-1]), unit='ms', tz='UTC')),
            'funding_rows': len(funding),
        }
    v18_path = Path('/tmp/ve-qual/binance') / f"{tags[pairs[0]]}_1h_17520.csv"
    min_v18_ts = int(pd.read_csv(v18_path, usecols=['ts'])['ts'].min()) \
        if v18_path.exists() else None
    overlap = (max_unseen_ts >= min_v18_ts) if min_v18_ts is not None else None
    if overlap:
        raise SystemExit('unseen data overlaps V18 window; refusing')

    # ---- unseen replays ----
    streams = {'baseline': [], 'funding_tailwind': [], 'funding_short_only': []}
    for p in pairs:
        state = (None, frames[p], funding_by[p])
        for variant in streams:
            streams[variant].extend(simulate_pair_variant(
                p, variant=variant, threshold=0.00005, state=state))
    for v in streams:
        streams[v].sort(key=lambda r: (str(r['entry_dt']), r['pair']))
    btc = frames['BTC/USDT:USDT']
    for v in streams:
        streams[v] = add_context(streams[v], btc)

    baseline = streams['baseline']
    base_stats = stats(baseline)
    base_year = year_stats(baseline)
    e1_s = {**base_stats, 'positive_year_share': base_year['positive_year_share']}
    e1_gate = gate_e1(e1_s)

    trials = {
        'V20-C2-E1': {
            'rule': 'frozen C2 trend_pullback baseline on unseen pre-2024 data',
            'gate': e1_gate,
            'verdict': verdict(e1_gate, base_stats.get('n')),
            'stats': base_stats,
            'years': base_year,
            'by_btc_trend': by_group(baseline, lambda r: r['btc_trend']),
            'by_btc_vol': by_group(baseline, lambda r: r['btc_vol']),
            'by_side': by_group(baseline, lambda r: r['side']),
            'by_pair': by_group(baseline, lambda r: r['pair']),
            'by_reason': by_group(baseline, lambda r: r['reason']),
            'trades': compact_trades(baseline),
        }
    }

    for tid, variant in (('V20-C2-E2', 'funding_tailwind'),
                         ('V20-C2-E3', 'funding_short_only')):
        rows = streams[variant]
        s = stats(rows)
        ys = year_stats(rows)
        sf = {**s, 'positive_year_share': ys['positive_year_share']}
        g = gate_filter(sf, base_stats.get('exp') or 0.0)
        trials[tid] = {
            'rule': f'frozen C2 + {variant} filter (carry >= +0.00005) on unseen data',
            'gate': g,
            'verdict': verdict(g, s.get('n')),
            'stats': s,
            'years': ys,
            'by_btc_trend': by_group(rows, lambda r: r['btc_trend']),
            'by_btc_vol': by_group(rows, lambda r: r['btc_vol']),
            'by_side': by_group(rows, lambda r: r['side']),
            'by_pair': by_group(rows, lambda r: r['pair']),
            'by_reason': by_group(rows, lambda r: r['reason']),
            'trades': compact_trades(rows),
        }

    # E4: range-only BTC regime filter (exploratory, unseen OOS)
    range_rows = [r for r in baseline if r['btc_trend'] == 'range']
    s4 = stats(range_rows)
    ys4 = year_stats(range_rows)
    sf4 = {**s4, 'positive_year_share': ys4['positive_year_share']}
    g4 = gate_filter(sf4, base_stats.get('exp') or 0.0)
    trials['V20-C2-E4'] = {
        'rule': 'frozen C2 + take only when causal BTC context is range',
        'gate': g4,
        'verdict': ('PASS_EXPLORATORY'
                    if verdict(g4, s4.get('n')) == 'PASS'
                    else verdict(g4, s4.get('n'))),
        'stats': s4,
        'years': ys4,
        'by_btc_trend': by_group(range_rows, lambda r: r['btc_trend']),
        'by_btc_vol': by_group(range_rows, lambda r: r['btc_vol']),
        'by_side': by_group(range_rows, lambda r: r['side']),
        'by_pair': by_group(range_rows, lambda r: r['pair']),
        'by_reason': by_group(range_rows, lambda r: r['reason']),
        'in_sample_730d_reference': {
            'note': 'V18 descriptive baseline cuts, in-sample, not OOS',
            'all': {'n': 850, 'exp': 0.0634, 'pf': 1.101},
            'range': {'n': 247, 'exp': 0.1935, 'pf': 1.342},
        },
        'trades': compact_trades(range_rows),
    }

    out = {
        'tool': 'tools/v20_c2_unseen.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'preregistration': 'research/external_tech/evidence/v20/V20_PREREGISTRATION.md',
        'data': {
            'manifest': args.manifest,
            'period_end_exclusive': man['period_end_exclusive'],
            'max_unseen_candle_ms': max_unseen_ts,
            'v18_min_candle_ms': min_v18_ts,
            'overlap_bars': 0,
            'pairs': raw_meta,
            'funding_coverage': {e['pair']: e['funding_coverage']
                                 for e in man['pairs']},
        },
        'adapter_validation': adapter,
        'trials': trials,
    }
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    for tid, t in trials.items():
        s = t['stats']
        print(f"{tid}: verdict={t['verdict']} n={s.get('n')} exp={s.get('exp')} "
              f"pf={s.get('pf')} maxdd_r={s.get('maxdd_r')} gate={t['gate']}")
    print('written', args.json)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
