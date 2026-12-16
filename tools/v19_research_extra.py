#!/usr/bin/env python3
"""V19 advanced research: E2 regime cuts, monthly consistency, fixed IMP trials.

No grids/sweeps. Candidate variants are exactly the three pre-registered in
V19_PREREGISTRATION.md (carry_10bp, short_only, atr_cross_80). A candidate
must pass its development gate before holdout/unseen are evaluated; otherwise
it is REJECTED at development and no out-of-sample numbers are reported.

    /home/ubuntu/edge-v14/.venv/bin/python tools/v19_research_extra.py \
      --unseen-manifest research/external_tech/evidence/v19/unseen_data_manifest.json \
      --json research/external_tech/evidence/v19/advanced_research.json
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
                             load_730d, HOLD_START)
from v19_unseen_validation import (load_unseen, add_context)  # noqa: E402

HOLD_MS = int(HOLD_START.timestamp() * 1000)


def monthly_stats(rows):
    if not rows:
        return {'months': 0, 'active_months': 0, 'positive_active': 0,
                'positive_share_active': None, 'positive_share_calendar': None,
                'worst_month_r': None, 'best_month_r': None, 'monthly': {}}
    df = pd.DataFrame(rows)
    df['exit'] = pd.to_datetime(df['exit_dt'], utc=True)
    df['entry'] = pd.to_datetime(df['entry_dt'], utc=True)
    by = df.groupby(df['exit'].dt.strftime('%Y-%m'))['r'].agg(['sum', 'count'])
    by['sum'] = by['sum'].astype(float)
    start = pd.Timestamp(df['exit'].min()).normalize().replace(day=1)
    end = pd.Timestamp(df['exit'].max()).normalize().replace(day=1)
    all_months = pd.period_range(start, end, freq='M').astype(str)
    sums = by['sum'].reindex(all_months, fill_value=0.0)
    active = by[by['count'] > 0]
    return {
        'months': int(len(all_months)),
        'active_months': int(len(active)),
        'positive_active': int((active['sum'] > 0).sum()),
        'positive_share_active': round(float((active['sum'] > 0).mean()), 3) if len(active) else None,
        'positive_share_calendar': round(float((sums > 0).mean()), 3) if len(sums) else None,
        'worst_month_r': round(float(active['sum'].min()), 3) if len(active) else None,
        'best_month_r': round(float(active['sum'].max()), 3) if len(active) else None,
        'monthly': {m: {'r': round(float(v['sum']), 3), 'n': int(v['count'])}
                    for m, v in by.iterrows()},
    }


def year_positive_share(rows):
    g = defaultdict(list)
    for r in rows:
        g[int(pd.Timestamp(r['entry_dt']).year)].append(r['r'])
    out = {str(y): stats([{'r': x} for x in rs]) for y, rs in sorted(g.items())}
    valid = {y: v for y, v in out.items() if v.get('n', 0) >= 5}
    pos = sum(1 for v in valid.values() if (v.get('exp') or 0) > 0)
    return out, (round(pos / len(valid), 3) if valid else None), len(valid)


def split_dev_hold(rows):
    dev = [r for r in rows if int(r['entry_ms']) < HOLD_MS]
    hold = [r for r in rows if int(r['entry_ms']) >= HOLD_MS]
    return dev, hold


def group_stats(rows, keyfn):
    g = defaultdict(list)
    for r in rows:
        g[str(keyfn(r))].append(r)
    return {k: stats(v) for k, v in sorted(g.items())}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--unseen-manifest', required=True)
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    from strategy_replay import DEFAULT_PAIRS
    import v18_mechanisms as vm

    # ---- V18 730-day data, 20 pairs ----
    pairs20 = DEFAULT_PAIRS[:20]
    data, funding, fval = load_730d(pairs20)
    core_rows = []
    base_rows = []
    for p in sorted(data):
        core_rows.extend(replay_pair_gate_first(p, data[p], funding[p]))
        base_rows.extend(replay_pair_gate_first(p, data[p], funding[p], threshold=None))
    core_rows.sort(key=lambda r: (r['entry_ms'], r['pair']))
    base_rows.sort(key=lambda r: (r['entry_ms'], r['pair']))
    committed = int(len(json.load(open(
        ROOT / 'research/external_tech/evidence/v19/vol_funding_gate_first.json'))['trades']))
    if len(core_rows) != committed:
        raise SystemExit(f'core replay mismatch {len(core_rows)} != committed {committed}')

    # ---- unseen data, 8 core pairs ----
    man = json.load(open(args.unseen_manifest))
    if not man.get('all_funding_ok'):
        raise SystemExit('unseen manifest not ok')
    un_data, un_funding = {}, {}
    for e in man['pairs']:
        p = e['pair']
        tag = p.replace('/', '_').replace(':', '-')
        _raw, d, f = load_unseen(p, tag)
        un_data[p] = d
        un_funding[p] = {'rows': f}
    un_core = []
    for p in sorted(un_data):
        un_core.extend(replay_pair_gate_first(p, un_data[p], un_funding[p]))
    un_core.sort(key=lambda r: (r['entry_ms'], r['pair']))

    # ---- E2 regimes on V18 gate-first and unfiltered baseline ----
    btc18 = data['BTC/USDT:USDT']
    core_ctx = add_context(core_rows, btc18)
    base_ctx = add_context(base_rows, btc18)
    dev_core, hold_core = split_dev_hold(core_rows)
    e2 = {
        'gate_first': {
            'all': stats(core_rows),
            'development': stats(dev_core), 'holdout': stats(hold_core),
            'by_btc_trend': group_stats(core_ctx, lambda r: r['btc_trend']),
            'by_btc_vol': group_stats(core_ctx, lambda r: r['btc_vol']),
            'by_side': group_stats(core_ctx, lambda r: r['side']),
            'by_pair': group_stats(core_ctx, lambda r: r['pair']),
            'by_entry_year': group_stats(core_ctx, lambda r: r['calendar_year']),
            'monthly_by_exit': monthly_stats(core_rows),
            'development_monthly': monthly_stats(dev_core),
            'holdout_monthly': monthly_stats(hold_core),
        },
        'baseline_unfiltered': {
            'all': stats(base_rows),
            'by_btc_trend': group_stats(base_ctx, lambda r: r['btc_trend']),
            'by_btc_vol': group_stats(base_ctx, lambda r: r['btc_vol']),
            'by_side': group_stats(base_ctx, lambda r: r['side']),
            'monthly_by_exit': monthly_stats(base_rows),
        },
        'unseen_gate_first': {
            'all': stats(un_core),
            'monthly_by_exit': monthly_stats(un_core),
            'by_year': year_positive_share(un_core)[0],
            'positive_year_share': year_positive_share(un_core)[1],
        },
    }

    # ---- fixed improvement candidates, pre-registered gate ----
    core_dev_s = stats(dev_core)
    core_hold_s = stats(hold_core)
    core_un_s = stats(un_core)
    core_un_year_share = year_positive_share(un_core)[1]
    candidates = {
        'IMP-1_carry_1bp': {'threshold': 0.00010, 'rank_threshold': 0.70,
                             'short_only': False},
        'IMP-2_short_only': {'threshold': 0.00005, 'rank_threshold': 0.70,
                             'short_only': True},
        'IMP-3_atr_cross_80': {'threshold': 0.00005, 'rank_threshold': 0.80,
                               'short_only': False},
    }
    trials = {}

    def _run(data_map, funding_map, spec):
        out = []
        for p in sorted(data_map):
            out.extend(replay_pair_gate_first(
                p, data_map[p], funding_map[p], threshold=spec['threshold'],
                rank_threshold=spec['rank_threshold'],
                short_only=spec['short_only']))
        out.sort(key=lambda r: (r['entry_ms'], r['pair']))
        return out

    for name, spec in candidates.items():
        rows = _run(data, funding, spec)
        dev, hold = split_dev_hold(rows)
        dev_s = stats(dev)
        gate = {
            'dev_exp_gt_core': (dev_s.get('exp') or 0) > (core_dev_s.get('exp') or 0),
            'dev_pf_ge_core': (dev_s.get('pf') or 0) >= (core_dev_s.get('pf') or 0),
            'dev_n_ge_half_core': (dev_s.get('n') or 0) >= 0.5 * (core_dev_s.get('n') or 0),
        }
        item = {
            'spec': spec, 'dev': dev_s, 'dev_gate': gate,
            'dev_monthly': monthly_stats(dev),
            'dev_drawdown_r': dev_s.get('maxdd_r'),
            'holdout': None, 'unseen': None,
        }
        if not all(gate.values()):
            item['verdict'] = 'REJECTED_AT_DEV'
            trials[name] = item
            continue
        hold_s = stats(hold)
        item['holdout'] = hold_s
        item['holdout_monthly'] = monthly_stats(hold)
        un_rows = _run(un_data, un_funding, spec)
        un_s = stats(un_rows)
        un_year = year_positive_share(un_rows)
        ho_gate = {
            'hold_exp_gt_core': (hold_s.get('exp') or 0) > (core_hold_s.get('exp') or 0),
            'hold_pf_ge_core': (hold_s.get('pf') or 0) >= (core_hold_s.get('pf') or 0),
            'hold_n_ge_half_core': (hold_s.get('n') or 0) >= 0.5 * (core_hold_s.get('n') or 0),
            'unseen_exp_gt_core': (un_s.get('exp') or 0) > (core_un_s.get('exp') or 0),
            'unseen_pf_ge_core': (un_s.get('pf') or 0) >= (core_un_s.get('pf') or 0),
            'unseen_n_ge_half_core': (un_s.get('n') or 0) >= 0.5 * (core_un_s.get('n') or 0),
            'unseen_year_share_ge_core': (un_year[1] or 0) >= (core_un_year_share or 0),
        }
        item['unseen'] = un_s
        item['unseen_monthly'] = monthly_stats(un_rows)
        item['unseen_by_year'] = un_year[0]
        item['unseen_positive_year_share'] = un_year[1]
        item['oos_gate'] = ho_gate
        item['verdict'] = ('CANDIDATE_IMPROVEMENT_EXPLORATORY'
                           if all(ho_gate.values())
                           else 'REJECTED_OUT_OF_SAMPLE')
        trials[name] = item

    out = {
        'tool': 'tools/v19_research_extra.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'trial_ids': ['V19-E2', 'V19-IMP'],
        'core_gate_first': {
            'development': core_dev_s, 'holdout': core_hold_s,
            'unseen': core_un_s,
            'unseen_positive_year_share': core_un_year_share,
        },
        'regime_e2': e2,
        'improvement_trials': trials,
        'unseen_manifest': args.unseen_manifest,
    }
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print(json.dumps({
        'core_dev': core_dev_s, 'core_hold': core_hold_s,
        'core_unseen': core_un_s,
        'core_months': {k: e2['gate_first'][k]['positive_share_active']
                        for k in ('monthly_by_exit', 'development_monthly',
                                  'holdout_monthly')},
        'regimes': {
            'trend': {k: [v.get('n'), v.get('exp')]
                      for k, v in e2['gate_first']['by_btc_trend'].items()},
            'vol': {k: [v.get('n'), v.get('exp')]
                    for k, v in e2['gate_first']['by_btc_vol'].items()},
            'side': {k: [v.get('n'), v.get('exp')]
                     for k, v in e2['gate_first']['by_side'].items()},
        },
        'trials': {n: {'verdict': t['verdict'], 'dev': t['dev'],
                       'dev_gate': t['dev_gate']}
                   for n, t in trials.items()},
    }, indent=2)[:5000])
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
