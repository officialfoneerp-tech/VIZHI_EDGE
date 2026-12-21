#!/usr/bin/env python3
"""P23-REGIME main analysis: regime dependence, trade quality, statistics.

Reads only the pre-registered stream files under evidence/p23/trades and
writes aggregate evidence JSON/Markdown under evidence/p23/. No strategy,
config, risk, paper state or service is touched.
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
from tools import p23_common as pc  # noqa: E402
from tools import statistical_validation as sv  # noqa: E402

EVID = pc.EVID
TRADES = EVID / 'trades'
PRIMARY = ['c2_baseline', 'c2_funding_tailwind', 'vol_funding_tailwind',
           'adaptive_committed']
SECONDARY = ['c2_funding_short_only', 'vol_unfiltered', 'gold_oil_actual',
             'gold_oil_actual_estimated_funding', 'gold_oil_paxg',
             'legacy_supply_demand', 'legacy_supply_demand_v2',
             'legacy_supply_demand_unified', 'forward_mainnet']
ALL_STREAMS = PRIMARY + SECONDARY
DIMS = ['btc_trend', 'btc_vol', 'btc_reversal', 'pair_trend']


def load_stream(name):
    p = TRADES / f'trades_{name}.csv.gz'
    if not p.exists():
        return pd.DataFrame()
    d = pd.read_csv(p)
    for c in ('r', 'mfe_r', 'mae_r', 'giveback_r', 'capture_ratio',
              'giveback_share_mfe', 'time_to_mfe_bars', 'time_to_mae_bars',
              'bars_held', 'entry_gap_bp', 'entry_fill_delay_s',
              'entry_price_vs_bar_open_bp', 'exit_efficiency_tp',
              'btc_vol_rank', 'btc_ret_7d', 'btc_ret_30d',
              'pair_ret_7d', 'pair_ret_30d', 'pair_hold_return_pct',
              'btc_hold_return_pct', 'cost_r', 'funding_r', 'target_r'):
        if c in d.columns:
            d[c] = pd.to_numeric(d[c], errors='coerce')
    return d


def _stats(vals):
    r = [float(x) for x in vals if x is not None and math.isfinite(float(x))]
    st = pc.stats_summary(r)
    if len(r) >= 20:
        st['ci95'] = pc.bootstrap_ci(r)
        st['sufficient_n_ge_20'] = True
    else:
        st['ci95'] = None
        st['sufficient_n_ge_20'] = False
    return st


def group_stats(d, col, min_n=1):
    out = {}
    if col not in d.columns:
        return out
    for k, g in d.groupby(col, dropna=False):
        if len(g) < min_n:
            continue
        key = 'unknown' if (k is None or (isinstance(k, float) and math.isnan(k))) else str(k)
        out[key] = _stats(g['r'].tolist())
    return out


def group_by_side_stats(d, dim):
    out = {}
    if dim not in d.columns:
        return out
    for side in ('LONG', 'SHORT'):
        sub = d[d['side'] == side]
        if len(sub):
            out[side] = group_stats(sub, dim)
    return out


def trade_quality(d):
    def agg(g):
        n = len(g)
        if not n:
            return {'n': 0}
        mfe = pd.to_numeric(g.get('mfe_r'), errors='coerce').dropna()
        mae = pd.to_numeric(g.get('mae_r'), errors='coerce').dropna()
        gb = pd.to_numeric(g.get('giveback_r'), errors='coerce').dropna()
        cap = pd.to_numeric(g.get('capture_ratio'), errors='coerce').dropna()
        gbs = pd.to_numeric(g.get('giveback_share_mfe'), errors='coerce').dropna()
        out = {
            'n': int(n),
            'r_mean': round(float(g['r'].mean()), 4),
            'r_sum': round(float(g['r'].sum()), 4),
            'win_pct': round(float((g['r'] > 0).mean() * 100), 2),
            'mfe_n': int(len(mfe)),
            'mfe_mean_r': round(float(mfe.mean()), 4) if len(mfe) else None,
            'mfe_median_r': round(float(mfe.median()), 4) if len(mfe) else None,
            'mae_mean_r': round(float(mae.mean()), 4) if len(mae) else None,
            'mae_median_r': round(float(mae.median()), 4) if len(mae) else None,
            'giveback_mean_r': round(float(gb.mean()), 4) if len(gb) else None,
            'giveback_median_r': round(float(gb.median()), 4) if len(gb) else None,
            'capture_median': round(float(cap.median()), 4) if len(cap) else None,
            'giveback_share_median': round(float(gbs.median()), 4) if len(gbs) else None,
            'pct_mfe_ge_0p5r': round(float((mfe >= 0.5).mean() * 100), 2) if len(mfe) else None,
            'pct_mfe_ge_1r': round(float((mfe >= 1.0).mean() * 100), 2) if len(mfe) else None,
            'pct_mfe_ge_2r': round(float((mfe >= 2.0).mean() * 100), 2) if len(mfe) else None,
            'pct_mfe_positive_but_loss': round(float(g['mfe_positive_but_loss'].fillna(False).astype(bool).mean() * 100), 2),
            'mfe_ge_0p5r_but_loss_n': int(((pd.to_numeric(g.get('mfe_r'), errors='coerce') >= 0.5) & (g['r'] <= 0)).sum()),
            'pct_mfe_ge_0p5r_but_loss': round(float(((pd.to_numeric(g.get('mfe_r'), errors='coerce') >= 0.5) & (g['r'] <= 0)).mean() * 100), 2),
            'mfe_ge_1r_but_loss_n': int(((pd.to_numeric(g.get('mfe_r'), errors='coerce') >= 1.0) & (g['r'] <= 0)).sum()),
            'pct_mfe_ge_1r_but_loss': round(float(((pd.to_numeric(g.get('mfe_r'), errors='coerce') >= 1.0) & (g['r'] <= 0)).mean() * 100), 2),
            'pct_winner_with_mae_le_neg1r': round(float(g['winner_with_mae_le_neg1r'].fillna(False).astype(bool).mean() * 100), 2),
            'median_bars_held': round(float(pd.to_numeric(g['bars_held'], errors='coerce').median()), 2) if pd.to_numeric(g['bars_held'], errors='coerce').notna().any() else None,
            'median_time_to_mfe_bars': round(float(pd.to_numeric(g['time_to_mfe_bars'], errors='coerce').median()), 2) if pd.to_numeric(g['time_to_mfe_bars'], errors='coerce').notna().any() else None,
            'median_time_to_mae_bars': round(float(pd.to_numeric(g['time_to_mae_bars'], errors='coerce').median()), 2) if pd.to_numeric(g['time_to_mae_bars'], errors='coerce').notna().any() else None,
            'exit_reasons': dict(Counter(g['reason'].fillna('NA').astype(str))),
            'median_entry_gap_bp': round(float(pd.to_numeric(g['entry_gap_bp'], errors='coerce').median()), 3) if pd.to_numeric(g['entry_gap_bp'], errors='coerce').notna().any() else None,
            'tp_exit_efficiency_mean': round(float(pd.to_numeric(g['exit_efficiency_tp'], errors='coerce').mean()), 4) if pd.to_numeric(g['exit_efficiency_tp'], errors='coerce').notna().any() else None,
        }
        if 'entry_fill_delay_s' in g.columns and pd.to_numeric(g['entry_fill_delay_s'], errors='coerce').notna().any():
            out['entry_fill_delay_s_median'] = round(float(pd.to_numeric(g['entry_fill_delay_s'], errors='coerce').median()), 2)
            out['entry_vs_open_bp_median'] = round(float(pd.to_numeric(g['entry_price_vs_bar_open_bp'], errors='coerce').median()), 3)
        return out
    out = {'all': agg(d), 'by_side': {}, 'by_btc_trend': {},
           'winners': agg(d[d['r'] > 0]) if len(d[d['r'] > 0]) else {'n': 0},
           'losers': agg(d[d['r'] <= 0]) if len(d[d['r'] <= 0]) else {'n': 0}}
    for side in ('LONG', 'SHORT'):
        s = d[d['side'] == side]
        if len(s):
            out['by_side'][side] = agg(s)
    for k, g in d.groupby('btc_trend', dropna=False):
        if len(g):
            out['by_btc_trend'][str(k)] = agg(g)
    return out


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


def main():
    streams = {}
    for name in ALL_STREAMS:
        d = load_stream(name)
        if len(d):
            streams[name] = d
        print(f'loaded {name}: {len(d)} trades', flush=True)

    # 1. Regime summary
    regime = {'generated_utc': datetime.now(timezone.utc).isoformat(),
              'read_only': True, 'pre_registration_commit': '2665185',
              'streams': {}}
    for name, d in streams.items():
        out = {
            'n': int(len(d)),
            'overall': _stats(d['r'].tolist()),
            'by_side': {s: _stats(g['r'].tolist())
                        for s, g in d.groupby('side') if len(g)},
            'by_year': group_stats(d, 'year'),
            'by_quarter': group_stats(d, 'quarter'),
            'by_pair': group_stats(d, 'pair'),
            'by_btc_trend': group_stats(d, 'btc_trend'),
            'by_btc_vol': group_stats(d, 'btc_vol'),
            'by_btc_reversal': group_stats(d, 'btc_reversal'),
            'by_pair_trend': group_stats(d, 'pair_trend'),
        }
        if name in PRIMARY:
            out['by_regime_side'] = {dim: group_by_side_stats(d, dim) for dim in DIMS}
        # chronological halves by time midpoint
        if len(d):
            mid = (d['entry_ms'].min() + d['entry_ms'].max()) / 2.0
            out['halves'] = {
                'first': _stats(d[d['entry_ms'] <= mid]['r'].tolist()),
                'second': _stats(d[d['entry_ms'] > mid]['r'].tolist()),
            }
        regime['streams'][name] = out
    (EVID / 'regime_summary.json').write_text(json.dumps(_clean(regime), indent=2, default=str) + '\n')

    # 2. Trade quality summary
    tq = {'generated_utc': datetime.now(timezone.utc).isoformat(),
          'read_only': True, 'streams': {}}
    for name, d in streams.items():
        tq['streams'][name] = trade_quality(d)
    (EVID / 'trade_quality_summary.json').write_text(json.dumps(_clean(tq), indent=2, default=str) + '\n')

    # 3. Statistics: primary permutation family + side + exploratory secondary + DSR/cost stress
    stats = {'generated_utc': datetime.now(timezone.utc).isoformat(),
             'read_only': True, 'seed': pc.SEED,
             'n_perm': 10000, 'fdr_q': 0.10,
             'primary_family': {}, 'side_family': {}, 'secondary_bucket_family': {},
             'dsr_diagnostics': {}, 'cost_stress': {}}
    tests = []
    for name in PRIMARY:
        d = streams[name]
        for dim in DIMS:
            res = pc.permutation_anova_p(d['r'].tolist(), d[dim].tolist(),
                                         n_perm=10000, seed=pc.SEED)
            key = f'{name}::{dim}'
            stats['primary_family'][key] = res
            if res.get('p_value') is not None:
                tests.append((key, res['p_value']))
    if tests:
        bh = sv.benjamini_hochberg([p for _, p in tests], q=0.10)
        for i, (key, p) in enumerate(tests):
            stats['primary_family'][key]['p_adj_bh'] = bh['adjusted_pvalues'][i]
            stats['primary_family'][key]['rejected_bh_q10'] = bh['rejected'][i]
        stats['primary_family_summary'] = {
            'tests': len(tests), 'k_rejected': bh['k'],
            'q': 0.10, 'adjusted_pvalues': bh['adjusted_pvalues']}
    # side tests
    side_tests = []
    for name in PRIMARY:
        d = streams[name]
        res = pc.permutation_diff_means(d['r'].tolist(), d['side'].tolist(),
                                        'LONG', n_perm=10000, seed=pc.SEED)
        stats['side_family'][name] = res
        if res.get('p_value') is not None:
            side_tests.append((name, res['p_value']))
    if side_tests:
        bh2 = sv.benjamini_hochberg([p for _, p in side_tests], q=0.10)
        for i, (key, p) in enumerate(side_tests):
            stats['side_family'][key]['p_adj_bh'] = bh2['adjusted_pvalues'][i]
            stats['side_family'][key]['rejected_bh_q10'] = bh2['rejected'][i]
        stats['side_family_summary'] = {'tests': len(side_tests),
                                        'k_rejected': bh2['k'], 'q': 0.10}
    # secondary bucket-vs-rest family (pre-registered exploratory)
    sec_pairs = [('btc_trend', 'bull'), ('btc_trend', 'bear'),
                 ('btc_vol', 'high'), ('btc_vol', 'low'),
                 ('btc_reversal', 'reversal_up'), ('btc_reversal', 'reversal_down'),
                 ('pair_trend', 'bull'), ('pair_trend', 'bear')]
    sec_tests = []
    for name in PRIMARY:
        d = streams[name]
        for dim, bucket in sec_pairs:
            res = pc.permutation_diff_means(d['r'].tolist(), d[dim].tolist(),
                                            bucket, n_perm=10000, seed=pc.SEED)
            key = f'{name}::{dim}::{bucket}'
            stats['secondary_bucket_family'][key] = res
            if res.get('p_value') is not None:
                sec_tests.append((key, res['p_value']))
    if sec_tests:
        bh3 = sv.benjamini_hochberg([p for _, p in sec_tests], q=0.10)
        for i, (key, p) in enumerate(sec_tests):
            stats['secondary_bucket_family'][key]['p_adj_bh'] = bh3['adjusted_pvalues'][i]
            stats['secondary_bucket_family'][key]['rejected_bh_q10'] = bh3['rejected'][i]
        stats['secondary_bucket_family_summary'] = {
            'tests': len(sec_tests), 'k_rejected': bh3['k'], 'q': 0.10}
    # DSR diagnostic and cost stress
    for name, d in streams.items():
        rs = d['r'].dropna().astype(float).tolist()
        if len(rs) >= 10:
            try:
                dsr = sv.deflated_sharpe_ratio(rs, n_trials=103)
                stats['dsr_diagnostics'][name] = {
                    'n_trials': 103,
                    'dsr': round(float(dsr['dsr']), 4),
                    'psr_vs_zero': round(float(dsr['psr_vs_zero']), 4),
                    'sr_trade': round(float(dsr['sr']), 4),
                    'expected_max_sr': round(float(dsr['expected_max_sr']), 4),
                    'trial_sr_variance_source': dsr['trial_sr_variance_source'],
                    'note': 'diagnostic only; R-multiple trade sequence; conservative default variance'}
            except Exception as exc:
                stats['dsr_diagnostics'][name] = {'error': str(exc)}
        if 'cost_r' in d.columns and d['cost_r'].notna().any():
            sub = d[d['cost_r'].notna()].copy()
            stress = {}
            for mult in (1, 2, 3):
                stressed = sub['r'] - (mult - 1) * sub['cost_r']
                stress[f'{mult}x'] = {
                    'n': int(len(stressed)),
                    'expectancy_r': round(float(stressed.mean()), 4),
                    'total_r': round(float(stressed.sum()), 4),
                    'win_pct': round(float((stressed > 0).mean() * 100), 2),
                    'profit_factor': (round(float(stressed[stressed > 0].sum() /
                                                     -stressed[stressed < 0].sum()), 4)
                                      if (stressed < 0).any() and stressed[stressed < 0].sum() < 0
                                      else None),
                }
            stats['cost_stress'][name] = stress
    (EVID / 'statistics.json').write_text(json.dumps(_clean(stats), indent=2, default=str) + '\n')

    # 4. Markdown summaries
    write_regime_md(regime)
    write_tq_md(tq)
    write_stats_md(stats)
    print(json.dumps({'ok': True, 'streams': list(streams),
                      'primary_rejected': stats.get('primary_family_summary', {}).get('k_rejected'),
                      'side_rejected': stats.get('side_family_summary', {}).get('k_rejected'),
                      'secondary_rejected': stats.get('secondary_bucket_family_summary', {}).get('k_rejected')}, indent=2))


def write_regime_md(regime):
    lines = ['# P23-REGIME Regime Summary', '',
             f"Generated: {regime['generated_utc']}", '',
             'All regime labels are causal (closed 4h bars at entry). Buckets with '
             'n < 20 are marked insufficient for inference; CI is stationary bootstrap '
             '2,000 resamples, block length estimated per stream, seed 20261221.', '']
    for name, s in regime['streams'].items():
        lines += [f'## {name}', '']
        o = s['overall']
        lines.append(f"- Overall: n={o['n']}, win={o.get('win_pct')}%, exp={o.get('expectancy_r')}R, "
                     f"PF={o.get('profit_factor')}, total={o.get('total_r')}R, maxDD={o.get('max_drawdown_r')}R, "
                     f"CI95={o.get('ci95')}")
        for side in ('LONG', 'SHORT'):
            if side in s['by_side']:
                v = s['by_side'][side]
                lines.append(f"- {side}: n={v['n']}, win={v.get('win_pct')}%, exp={v.get('expectancy_r')}R, "
                             f"PF={v.get('profit_factor')}, total={v.get('total_r')}R")
        h = s.get('halves') or {}
        if h:
            lines.append(f"- halves: first n={h['first'].get('n')} exp={h['first'].get('expectancy_r')}R; "
                         f"second n={h['second'].get('n')} exp={h['second'].get('expectancy_r')}R")
        lines += ['', '| Dimension | Bucket | n | Win % | Exp R | PF | Total R | CI95 |', '|---|---|---:|---:|---:|---:|---:|---|']
        for dim in ('btc_trend', 'btc_vol', 'btc_reversal', 'pair_trend'):
            for b, v in (s.get(f'by_{dim}') or {}).items():
                ci = v.get('ci95')
                ci_s = f"{ci['ci95_low']}..{ci['ci95_high']}" if ci else ('insufficient' if v['n'] < 20 else '-')
                lines.append(f"| {dim} | {b} | {v['n']} | {v.get('win_pct')} | {v.get('expectancy_r')} | "
                             f"{v.get('profit_factor')} | {v.get('total_r')} | {ci_s} |")
        lines += ['', '| Year | n | Win % | Exp R | Total R |', '|---|---:|---:|---:|---:|']
        for y, v in (s.get('by_year') or {}).items():
            lines.append(f"| {y} | {v['n']} | {v.get('win_pct')} | {v.get('expectancy_r')} | {v.get('total_r')} |")
        lines.append('')
    (EVID / 'REGIME_SUMMARY_P23.md').write_text('\n'.join(lines) + '\n')


def write_tq_md(tq):
    lines = ['# P23-REGIME Trade-Quality Summary', '',
             f"Generated: {tq['generated_utc']}", '',
             'MFE/MAE in R; giveback = max(0, MFE - realised R); capture = realised R / MFE. '
             'Historical replays use unified 1h bars during hold; forward mainnet uses committed 1m replay; '
             'Gold/Oil uses 4h instrument bars. OHLC extremes do not claim intrabar order.', '',
             '| Stream | n | MFE med | MAE med | Giveback med | Capture med | %MFE>=1R | %MFE>0 but loss | %winner MAE<=-1R |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name, s in tq['streams'].items():
        a = s['all']
        lines.append(f"| {name} | {a['n']} | {a.get('mfe_median_r')} | {a.get('mae_median_r')} | "
                     f"{a.get('giveback_median_r')} | {a.get('capture_median')} | {a.get('pct_mfe_ge_1r')} | "
                     f"{a.get('pct_mfe_positive_but_loss')} | {a.get('pct_winner_with_mae_le_neg1r')} |")
    lines += ['', '## By side', '',
              '| Stream | Side | n | MFE med | MAE med | Giveback med | Capture med | %MFE>=1R | %MFE>0 but loss |',
              '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for name, s in tq['streams'].items():
        for side, a in (s.get('by_side') or {}).items():
            lines.append(f"| {name} | {side} | {a['n']} | {a.get('mfe_median_r')} | {a.get('mae_median_r')} | "
                         f"{a.get('giveback_median_r')} | {a.get('capture_median')} | {a.get('pct_mfe_ge_1r')} | "
                         f"{a.get('pct_mfe_positive_but_loss')} |")
    lines.append('')
    (EVID / 'TRADE_QUALITY_SUMMARY_P23.md').write_text('\n'.join(lines) + '\n')


def write_stats_md(stats):
    lines = ['# P23-REGIME Statistical Tests', '',
             f"Generated: {stats['generated_utc']}", '',
             f"Pre-registered permutation tests, 10,000 permutations, seed {stats['seed']}; "
             'BH-FDR q=0.10 within each fixed family. Primary family = 4 streams × 4 dimensions; '
             'secondary bucket-vs-rest family = pre-registered exploratory contrasts.', '',
             '## Primary regime-dependence family', '',
             '| Test | n | categories | raw p | BH-adjusted p | rejected q=0.10 |', '|---|---:|---|---:|---:|---|']
    for k, v in stats['primary_family'].items():
        lines.append(f"| {k} | {v.get('n')} | {v.get('categories')} | {v.get('p_value')} | "
                     f"{v.get('p_adj_bh')} | {v.get('rejected_bh_q10')} |")
    lines += ['', f"Family summary: {stats.get('primary_family_summary')}", '',
              '## Side/expectancy family', '',
              '| Stream | n | LONG mean | SHORT mean | diff | raw p | BH-adjusted p | rejected |', '|---|---:|---:|---:|---:|---:|---:|---|']
    for k, v in stats['side_family'].items():
        lines.append(f"| {k} | {v.get('n')} | {v.get('group_mean')} | {v.get('rest_mean')} | {v.get('diff')} | "
                     f"{v.get('p_value')} | {v.get('p_adj_bh')} | {v.get('rejected_bh_q10')} |")
    lines += ['', f"Family summary: {stats.get('side_family_summary')}", '',
              '## Secondary exploratory bucket-vs-rest contrasts', '',
              '| Test | n | group n | group mean | rest mean | diff | raw p | BH-adjusted p | rejected |', '|---|---:|---:|---:|---:|---:|---:|---:|---|']
    for k, v in stats['secondary_bucket_family'].items():
        lines.append(f"| {k} | {v.get('n')} | {v.get('group_n')} | {v.get('group_mean')} | {v.get('rest_mean')} | "
                     f"{v.get('diff')} | {v.get('p_value')} | {v.get('p_adj_bh')} | {v.get('rejected_bh_q10')} |")
    lines += ['', f"Secondary family summary: {stats.get('secondary_bucket_family_summary')}", '',
              '## DSR diagnostics (trials=103, conservative default variance; diagnostic only)', '',
              '| Stream | n | SR/trade | E[max SR] | PSR vs 0 | DSR |', '|---|---:|---:|---:|---:|---:|']
    for k, v in stats.get('dsr_diagnostics', {}).items():
        if 'error' in v:
            lines.append(f"| {k} | - | - | - | - | error: {v['error']} |")
        else:
            lines.append(f"| {k} | - | {v['sr_trade']} | {v['expected_max_sr']} | {v['psr_vs_zero']} | {v['dsr']} |")
    lines += ['', '## Cost stress (where fee/cost components exist)', '',
              '| Stream | 1x exp | 2x exp | 3x exp | 3x PF |', '|---|---:|---:|---:|---:|']
    for k, v in stats.get('cost_stress', {}).items():
        lines.append(f"| {k} | {v.get('1x',{}).get('expectancy_r')} | {v.get('2x',{}).get('expectancy_r')} | "
                     f"{v.get('3x',{}).get('expectancy_r')} | {v.get('3x',{}).get('profit_factor')} |")
    lines.append('')
    (EVID / 'STATISTICS_P23.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
