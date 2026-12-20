#!/usr/bin/env python3
"""V21 reference-book comparison, monthly/cost-stress and correlation evidence.

Read-only research helper. Computes the pre-registered reporting fields for the
existing reference streams, the V21 dev entry-rule candidates/baselines, the
V19 portfolio cases and a daily-R correlation matrix. It does not evaluate any
rejected candidate on holdout or unseen data.

    /home/ubuntu/edge/.venv/bin/python tools/v21_reference.py \
      --json research/external_tech/evidence/v21/reference_comparison.json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT))

import v21_breadth as vb  # noqa: E402

E = ROOT / 'research/external_tech/evidence'
S = E / 'strategy'
V19 = E / 'v19'
WINDOW_START = pd.Timestamp('2025-12-15', tz='UTC')


def _norm_side(side):
    s = str(side).upper()
    if s in ('1', '1.0'):
        return 'LONG'
    if s in ('-1', '-1.0'):
        return 'SHORT'
    return s


def _fee_r_for_c2(t):
    from tools.research_v4.replay import FEE
    fees = FEE['binance']
    entry = float(t['entry'])
    exit_px = float(t['exit'])
    risk0 = float(t['risk0'])
    exit_fee = fees['maker'] if str(t.get('reason')) == 'Take Profit' else fees['taker']
    return (entry * fees['taker'] + exit_px * exit_fee) / risk0


def _fee_r_flat(t, fee=0.0007):
    return (float(t['entry']) + float(t['exit'])) * fee / float(t['risk0'])


def _enrich(rows, kind):
    out = []
    for t in rows:
        item = dict(t)
        item['side'] = _norm_side(item.get('side'))
        if 'fee_r' not in item or item.get('fee_r') is None:
            if kind == 'c2':
                item['fee_r'] = _fee_r_for_c2(item)
            elif kind in ('flat7', 'vol'):
                item['fee_r'] = item.get('fee_r') if kind == 'vol' else _fee_r_flat(item)
            else:
                item['fee_r'] = 0.0
        if 'entry_ms' not in item and 'entry_dt' in item:
            item['entry_ms'] = int(pd.Timestamp(item['entry_dt']).timestamp() * 1000)
        out.append(item)
    return out


def _group(rows, fn):
    g = {}
    for r in rows:
        k = str(fn(r))
        g.setdefault(k, []).append(r)
    return {k: vb.stats(v) for k, v in sorted(g.items())}


def _entry_ts(r):
    ts = pd.Timestamp(r['entry_dt'])
    return ts.tz_localize('UTC') if ts.tzinfo is None else ts.tz_convert('UTC')


def summarize(rows, window_start=None):
    rows = list(rows)
    if window_start is not None:
        rows = [r for r in rows if _entry_ts(r) >= window_start]
    if not rows:
        return {'n': 0}
    ext = vb.extended(rows)
    ext['by_side'] = _group(rows, lambda r: r['side'])
    ext['by_pair'] = _group(rows, lambda r: r['pair'])
    ext['by_reason'] = _group(rows, lambda r: r.get('reason', 'unknown'))
    long_n = sum(1 for r in rows if r['side'] == 'LONG')
    ext['directional'] = {
        'long_n': long_n, 'short_n': len(rows) - long_n,
        'long_share': round(long_n / len(rows), 3),
        'short_share': round((len(rows) - long_n) / len(rows), 3),
    }
    ext['entry_first'] = str(min(pd.Timestamp(r['entry_dt']) for r in rows))
    ext['entry_last'] = str(max(pd.Timestamp(r['entry_dt']) for r in rows))
    return ext


def load_existing():
    cv = json.loads((S / 'c2_variants.json').read_text())['variants']
    short = json.loads((S / 'c2_short_only.json').read_text())['variants']
    adp = json.loads((S / 'adaptive_variants_365.json').read_text())['variants']['baseline']['trades']
    vol = json.loads((V19 / 'vol_funding_gate_first.json').read_text())['trades']
    gold = json.loads((S / 'gold_executable_funded.json').read_text())['trades']
    return {
        'c2_base': _enrich(cv['baseline']['trades'], 'c2'),
        'c2_funding_tailwind': _enrich(cv['funding_tailwind']['trades'], 'c2'),
        'c2_short_only': _enrich(short['funding_short_only']['trades'], 'c2'),
        'vol_funding_v19': _enrich(vol, 'vol'),
        'adaptive_365': _enrich(adp, 'flat7'),
        'gold_executable_funded': _enrich(gold, 'flat7'),
    }


def daily_r_series(rows):
    by_day = {}
    for t in rows:
        ts = t.get('exit_available_dt', t.get('dt'))
        if ts is None:
            ts = t['entry_dt']
        dt = pd.Timestamp(ts)
        dt = dt.tz_localize('UTC') if dt.tzinfo is None else dt.tz_convert('UTC')
        day = dt.normalize()
        by_day[day] = by_day.get(day, 0.0) + float(t['r'])
    return pd.Series(by_day, dtype=float).sort_index()


def correlation_block(series_by_book):
    df = pd.concat(series_by_book, axis=1).fillna(0.0)
    active = df[(df != 0).any(axis=1)]
    corr = active.corr().round(3) if len(active) > 1 else pd.DataFrame()
    overlap = {}
    keys = list(series_by_book)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = series_by_book[keys[i]], series_by_book[keys[j]]
            overlap[f'{keys[i]}|{keys[j]}'] = int(len(set(a.index) & set(b.index)))
    return {
        'active_days': int(len(active)),
        'by_exit_day': corr.to_dict(),
        'both_active_days': overlap,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)

    existing = load_existing()
    ref = {
        'tool': 'tools/v21_reference.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'window_start_365d': str(WINDOW_START),
        'existing_books': {},
    }
    for name, rows in existing.items():
        ref['existing_books'][name] = {
            'full': summarize(rows),
            'window_365d': summarize(rows, WINDOW_START),
        }

    # Existing V19 portfolio cases (committed, unchanged).
    v19p = json.loads((V19 / 'portfolio.json').read_text())
    ref['v19_portfolio_cases'] = {
        k: {kk: v.get(kk) for kk in (
            'books', 'trades', 'final_equity', 'return_pct', 'max_dd_pct',
            'mtm', 'positive_months', 'losing_months', 'worst_month_pct',
            'best_month_pct', 'validation_ok', 'rejected')}
        for k, v in v19p['cases'].items()
    }

    # V21 dev streams (entry-rule candidates/baselines, no holdout/unseen).
    c730 = vb.load_730d_context(vb.PAIRS20)
    b730 = vb.build_breadth_map(c730['aligned'])
    c2_base = vb._run_stream(c730['c2_frames'], c730['funding'], vb.PAIRS20,
                             vb.replay_c2_pair, variant='baseline')
    c2_br = vb._run_stream(c730['c2_frames'], c730['funding'], vb.PAIRS20,
                           vb.replay_c2_pair, variant='baseline',
                           breadth_map=b730, include_breadth=True)
    c2_ft = vb._run_stream(c730['c2_frames'], c730['funding'], vb.PAIRS20,
                           vb.replay_c2_pair, variant='funding_tailwind')
    vol_base = vb._run_stream(c730['vol_frames'], c730['vol_funding'],
                              vb.PAIRS20, vb.replay_vol_pair, variant=None)
    vol_br = vb._run_stream(c730['vol_frames'], c730['vol_funding'],
                            vb.PAIRS20, vb.replay_vol_pair, variant=None,
                            breadth_map=b730, include_breadth=True)

    def dev(rows):
        return [r for r in rows
                if vb.DEV_START <= pd.Timestamp(r['entry_dt']) < vb.HOLD_START]

    dev_streams = {
        'T1_c2_baseline_dev': _enrich(dev(c2_base), 'c2'),
        'T1_c2_breadth_dev': _enrich(dev(c2_br), 'c2'),
        'T2_vol_funding_baseline_dev': _enrich(dev(vol_base), 'vol'),
        'T2_vol_funding_breadth_dev': _enrich(dev(vol_br), 'vol'),
        'T3T4_combined_c2_ft_plus_vol_funding_dev':
            _enrich(dev(c2_ft) + dev(vol_base), 'c2'),
    }
    ref['v21_dev_books'] = {
        k: summarize(v) for k, v in dev_streams.items()
    }

    # Daily realized-R correlation on the common 365d window (entries since
    # 2025-12-15). Existing books use their full committed streams filtered to
    # that window; V21 columns are dev-only so no rejected candidate holdout
    # or unseen result is inspected.
    series = {}
    for name, rows in existing.items():
        win = [r for r in rows if _entry_ts(r) >= WINDOW_START]
        series[name] = daily_r_series(win)
    for label, key in (
            ('v21_c2_breadth_dev', 'T1_c2_breadth_dev'),
            ('v21_vol_breadth_dev', 'T2_vol_funding_breadth_dev'),
            ('v21_combined_dev', 'T3T4_combined_c2_ft_plus_vol_funding_dev')):
        rows = [r for r in dev_streams[key] if _entry_ts(r) >= WINDOW_START]
        series[label] = daily_r_series(rows)
    ref['correlation_365d'] = correlation_block(series)

    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(ref, indent=2, default=str) + '\n')
    print('written', args.json)
    for name, item in ref['existing_books'].items():
        s = item['full']
        print(f"{name:26} n={s.get('n')} exp={s.get('exp')} pf={s.get('pf')} "
              f"maxdd={s.get('maxdd_r')} streak={s.get('max_losing_streak')}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
