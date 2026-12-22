#!/usr/bin/env python3
"""V24-T4 fixed experiment runner (research-only).

Runs the single pre-registered evaluation on fresh public data mounted at
VIZHI_FRESH_DATA (/tmp/data/fresh), writes all evidence under
research/external_tech/evidence/v24/T4/, and never touches strategy/config/
risk/paper-state/production files.
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from tools import v24_t4_common as c          # noqa: E402
from tools import v24_t4_engine as eng        # noqa: E402
from tools import v24_t4_data_quality as dq   # noqa: E402
from tools import v24_t4_stats as st          # noqa: E402
from tools import v24_t4_causality as caus    # noqa: E402

EVID = c.EVID
EVID.mkdir(parents=True, exist_ok=True)


def _write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, default=str) + '\n')


def _trade_subset_audit(base: list[dict], cand: list[dict]) -> dict:
    fields = ('entry', 'exit', 'stop', 'target', 'r', 'r_gross', 'fee_r', 'funding_r')

    def key(t):
        return (str(t['pair']), str(t['side']), int(t['entry_ms']),
                int(t['exit_ms']), str(t['reason']))
    bmap = {}
    for t in base:
        bmap.setdefault(key(t), []).append(t)
    mismatches = []
    matched = 0
    for t in cand:
        cands = bmap.get(key(t), [])
        found = None
        for b in cands:
            if all(abs(float(t[f]) - float(b[f])) <= 1e-10 for f in fields):
                found = b
                break
        if found is None:
            mismatches.append({'candidate': {k: t.get(k) for k in
                                             ('pair', 'side', 'entry_dt', 'exit_dt', 'reason', 'r')}})
        else:
            matched += 1
    return {
        'test': 'T4-C1 candidate trade set exact subset of T4-BASE (same pair/side/entry/exit/stop/target/reason/R)',
        'baseline_n': len(base), 'candidate_n': len(cand),
        'matched': matched, 'mismatches': len(mismatches),
        'examples_mismatches': mismatches[:10],
        'ok': bool(len(mismatches) == 0),
    }


def _read_trades_csv(path: Path) -> list[dict]:
    df = pd.read_csv(path)
    out = []
    for r in df.to_dict('records'):
        r = dict(r)
        for k in ('entry_ms', 'exit_ms', 'entry_i', 'exit_i', 'signal_bar_ts',
                  'signal_bar_ts_ms', 'funding_settlements', 'bars'):
            if k in r and pd.notna(r[k]):
                r[k] = int(r[k])
        for k in ('entry', 'exit', 'stop', 'target', 'risk0', 'r', 'r_gross',
                  'fee_r', 'cost_r', 'funding_r', 'mfe_r', 'mae_r'):
            if k in r and pd.notna(r[k]):
                r[k] = float(r[k])
        if 'btc_vol_rank_at_decision' in r and pd.isna(r.get('btc_vol_rank_at_decision')):
            r['btc_vol_rank_at_decision'] = None
        if isinstance(r.get('funding_complete'), str):
            r['funding_complete'] = r['funding_complete'].lower() == 'true'
        for k in ('gapped_exit', 'gap_through_stop'):
            if k in r:
                if isinstance(r[k], str):
                    r[k] = r[k].lower() == 'true'
                elif pd.isna(r[k]):
                    r[k] = False
        out.append(r)
    return out


def _self_reproduction(bundle: dict, boot: dict, csv_path: Path) -> dict:
    trades = _read_trades_csv(csv_path)
    b2 = st.stream_bundle(trades)
    boot2 = st.bootstrap_portfolio(trades)
    checks = {
        'n': b2['overall']['n'] == bundle['overall']['n'],
        'expectancy_r': abs(float(b2['overall']['expectancy_r']) -
                            float(bundle['overall']['expectancy_r'])) <= 1e-9,
        'profit_factor': (b2['overall']['profit_factor'] is None and
                          bundle['overall']['profit_factor'] is None) or
                         abs(float(b2['overall']['profit_factor']) -
                             float(bundle['overall']['profit_factor'])) <= 1e-9,
        'max_drawdown_r': abs(float(b2['overall']['max_drawdown_r']) -
                              float(bundle['overall']['max_drawdown_r'])) <= 1e-9,
        'years': b2['calendar_years'] == bundle['calendar_years'],
        'halves': b2['halves'] == bundle['halves'],
        'bootstrap_p_dd_ge_0p15': abs(float(boot2['prob_dd_ge_0p15']) -
                                      float(boot['prob_dd_ge_0p15'])) <= 1e-9,
    }
    return {'csv': str(csv_path.relative_to(ROOT)), 'checks': checks,
            'ok': all(checks.values())}


def main():
    generated = datetime.now(timezone.utc).isoformat()
    command = ('VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python '
               'tools/v24_t4_run.py')
    prereg_path = EVID / 'T4_PREREGISTRATION.md'
    prereg_sha = c.sha256_file(prereg_path)
    commit_doc = json.loads((EVID / 'PREREGISTRATION_COMMIT.json').read_text())
    manifest_sha = c.sha256_file(c.MANIFEST_PATH)
    print('[T4] data-quality gate...', flush=True)
    gate = dq.run_gate()
    _write_json(EVID / 'data_quality_gate_t4.json', gate)
    if not gate.get('ok'):
        result = {
            'trial_id': c.TRIAL_ID, 'generated_utc': generated,
            'pre_registration_sha256': prereg_sha,
            'pre_registration_commit': commit_doc.get('pre_registration_commit'),
            'fresh_manifest_sha256': manifest_sha,
            'verdict': 'REJECT',
            'verdict_reason': 'K1 data-quality gate failed; trial aborted fail-closed',
            'gates': {'K1_data_quality': {'pass': False, 'values': gate.get('totals')}},
            'command': command,
        }
        _write_json(EVID / 'result.json', result)
        print('[T4] DATA QUALITY FAILED -> REJECT', flush=True)
        return 1
    manifest_verify = c.verify_fresh_manifest()
    print('[T4] loading fresh data and context...', flush=True)
    cfg = eng.make_config()
    ctx = c.btc_context()
    btc_ctx = ctx['btc4h']
    leader_raw = ctx['leader_raw1h']
    ldf = eng.prepare_df(leader_raw, cfg)
    lhtf = eng._htf_with_indicators(leader_raw, cfg)
    start_ms = int(pd.Timestamp(c.WINDOW_START_UTC).timestamp() * 1000)
    end_ms = int(pd.Timestamp(c.WINDOW_END_UTC).timestamp() * 1000)
    all_base, all_cand = [], []
    metas = {}
    vetoed_all = []
    prices = {}
    pair_frames = {}
    for pair in c.PAIRS:
        print(f'[T4] replay {pair} ...', flush=True)
        raw = c.load_klines(pair, '1h')
        fdf, frows = c.load_funding(pair)
        prices[pair] = pd.Series(
            raw['close'].astype(float).to_numpy(),
            index=pd.to_datetime(raw['ts'].astype('int64'), unit='ms', utc=True))
        df = eng.prepare_df(raw, cfg)
        htf = eng._htf_with_indicators(raw, cfg)
        model_tmp = eng.AdaptiveStrategy(cfg)
        fr = eng.FastFrame(df, htf, model_tmp.pivot_left, model_tmp.pivot_right,
                           model_tmp.trend_ema)
        pre = {'df': df, 'htf': htf, 'ldf': ldf, 'lhtf': lhtf, 'fr': fr}
        cache = {}
        base, meta_b = eng.replay_pair(
            pair, raw, fdf, frows, leader_raw, btc_ctx, cfg, start_ms, end_ms,
            gate=None, precomputed=pre, setup_cache=cache,
            model=eng.AdaptiveStrategy(cfg))
        cand, meta_c = eng.replay_pair(
            pair, raw, fdf, frows, leader_raw, btc_ctx, cfg, start_ms, end_ms,
            gate=eng.c1_gate(btc_ctx), precomputed=pre, setup_cache=cache,
            model=eng.AdaptiveStrategy(cfg))
        pt = c.pair_trend_frame(raw)
        for t in base + cand:
            t['pair_trend'] = c.context_at_4h(pt, t['entry_ms'], 'pair_trend')
        pair_frames[pair] = {'raw': raw, 'funding_df': fdf}
        all_base.extend(base)
        all_cand.extend(cand)
        vetoed_all.extend(meta_c.get('vetoed') or [])
        metas[pair] = {
            'baseline_n': meta_b['n'], 'candidate_n': meta_c['n'],
            'n_vetoed': meta_c['n_vetoed'],
            'excluded_incomplete_funding_base': meta_b['excluded_incomplete_funding'],
            'excluded_incomplete_funding_cand': meta_c['excluded_incomplete_funding'],
            'n_end_base': meta_b['n_end'], 'n_end_cand': meta_c['n_end'],
        }
        print(f'[T4]   {pair}: base n={meta_b["n"]} cand n={meta_c["n"]} '
              f'vetoed={meta_c["n_vetoed"]}', flush=True)
    all_base.sort(key=lambda x: (int(x['entry_ms']), x['pair'], x['side']))
    all_cand.sort(key=lambda x: (int(x['entry_ms']), x['pair'], x['side']))
    print(f'[T4] totals: base={len(all_base)} cand={len(all_cand)}', flush=True)
    # save per-trade evidence (CSV + JSON)
    for name, rows in (('T4-BASE', all_base), ('T4-C1', all_cand)):
        df_out = pd.DataFrame(rows)
        df_out.to_csv(EVID / f'trades_{name}.csv', index=False)
        _write_json(EVID / f'trades_{name}.json', {
            'trial_id': c.TRIAL_ID, 'stream': name,
            'generated_utc': generated, 'n': len(rows),
            'trades': rows})
    _write_json(EVID / 'vetoed_T4-C1.json', {
        'trial_id': c.TRIAL_ID, 'n_vetoed': len(vetoed_all),
        'rule': 'btc_vol at decision != high vetoes entry',
        'vetoed': vetoed_all})

    # metrics
    print('[T4] metrics / stress / bootstrap / MTM ...', flush=True)
    bundle_c = st.stream_bundle(all_cand)
    bundle_b = st.stream_bundle(all_base)
    stress_c = st.cost_stress(all_cand)
    stress_b = st.cost_stress(all_base)
    boot_c = st.bootstrap_portfolio(all_cand)
    boot_b = st.bootstrap_portfolio(all_base)
    mtm_c = st.mtm_stream(all_cand, prices)
    mtm_b = st.mtm_stream(all_base, prices)
    perm = st.permutation_gate_test(all_base)
    diag = st.multiple_testing(all_cand, all_base, perm.get('p_value'))
    stat_c = st.sv.summarize_r(
        [t['r'] for t in sorted(all_cand, key=lambda x: int(x['exit_ms']))],
        dates=[pd.Timestamp(int(t['entry_ms']), unit='ms', tz='UTC') for t in
               sorted(all_cand, key=lambda x: int(x['exit_ms']))],
        sides=[t['side'] for t in sorted(all_cand, key=lambda x: int(x['exit_ms']))],
        cost_r=[t['cost_r'] for t in sorted(all_cand, key=lambda x: int(x['exit_ms']))])
    stat_b = st.sv.summarize_r(
        [t['r'] for t in sorted(all_base, key=lambda x: int(x['exit_ms']))],
        dates=[pd.Timestamp(int(t['entry_ms']), unit='ms', tz='UTC') for t in
               sorted(all_base, key=lambda x: int(x['exit_ms']))],
        sides=[t['side'] for t in sorted(all_base, key=lambda x: int(x['exit_ms']))],
        cost_r=[t['cost_r'] for t in sorted(all_base, key=lambda x: int(x['exit_ms']))])
    _write_json(EVID / 'statistics_t4.json', {
        'trial_id': c.TRIAL_ID, 'generated_utc': generated,
        'seed': c.SEED, 'permutation': perm, 'multiple_testing': diag,
        'statistical_validation_summary_candidate': stat_c,
        'statistical_validation_summary_baseline': stat_b})
    _write_json(EVID / 'portfolio_bootstrap_t4.json', {
        'trial_id': c.TRIAL_ID, 'generated_utc': generated,
        'candidate': boot_c, 'baseline': boot_b})
    _write_json(EVID / 'portfolio_mtm_t4.json', {
        'trial_id': c.TRIAL_ID, 'generated_utc': generated,
        'candidate': mtm_c, 'baseline': mtm_b})

    # causality / parity
    print('[T4] causality + frozen parity checks ...', flush=True)
    syn = caus.synthetic_contemporaneous_test()
    labels = caus.label_alignment_checks()
    trunc = caus.truncation_and_perturbation_check()
    frozen = caus.frozen_engine_parity()
    subset = _trade_subset_audit(all_base, all_cand)
    print('[T4] causality summary:', syn['ok'], labels['ok'], trunc['ok'],
          frozen['ok'], subset['ok'], flush=True)
    _write_json(EVID / 'causality_t4.json', {
        'trial_id': c.TRIAL_ID, 'generated_utc': generated,
        'synthetic_contemporaneous': syn, 'label_alignment': labels,
        'truncation_and_perturbation': trunc, 'frozen_engine_parity': frozen,
        'candidate_subset_audit': subset})

    # self-reproduction from committed per-trade CSVs
    repro_c = _self_reproduction(bundle_c, boot_c, EVID / 'trades_T4-C1.csv')
    repro_b = _self_reproduction(bundle_b, boot_b, EVID / 'trades_T4-BASE.csv')
    repro_ok = bool(repro_c['ok'] and repro_b['ok'] and
                    prereg_sha == commit_doc.get('pre_registration_sha256') and
                    manifest_sha == gate.get('manifest_sha256'))

    # ---------------- pre-registered gates ----------------
    co, bo = bundle_c['overall'], bundle_b['overall']
    failed_funding_excluded = (sum(m['excluded_incomplete_funding_base'] for m in metas.values()) +
                               sum(m['excluded_incomplete_funding_cand'] for m in metas.values()))
    years_ge5 = {y: v for y, v in bundle_c['calendar_years'].items()
                 if int(v.get('n', 0)) >= 5}
    if len(years_ge5) >= 2:
        pos_years = sum(1 for v in years_ge5.values() if v.get('positive'))
        g6_frac = pos_years / len(years_ge5)
        g6_pass = bool(g6_frac >= 0.60 - 1e-12)
        g6_enforced = True
    else:
        pos_years = sum(1 for v in years_ge5.values() if v.get('positive'))
        g6_frac = None
        g6_pass = True
        g6_enforced = False
    # G9 sides
    side_checks = {}
    for side in ('LONG', 'SHORT'):
        m = bundle_c['by_side'].get(side) or {'n': 0}
        n_side = int(m.get('n', 0))
        if n_side >= 15:
            side_checks[side] = {'n': n_side, 'expectancy_r': m.get('expectancy_r'),
                                 'required': '>= 0', 'pass': bool((m.get('expectancy_r') or 0) >= 0)}
        else:
            side_checks[side] = {'n': n_side, 'expectancy_r': m.get('expectancy_r'),
                                 'required': 'insufficient n < 15 (no claim)', 'pass': True}
    g9_pass = all(v['pass'] for v in side_checks.values())
    # G11 concentration
    pair_tot = {}
    for t in all_cand:
        pair_tot[t['pair']] = pair_tot.get(t['pair'], 0.0) + float(t['r'])
    total_c = float(co.get('total_r') or 0.0)
    if total_c > 0:
        max_pair = max(pair_tot.items(), key=lambda kv: kv[1])
        max_share = max_pair[1] / total_c
        g11_pass = bool(max_share <= 0.50)
    else:
        max_pair = max(pair_tot.items(), key=lambda kv: kv[1]) if pair_tot else (None, None)
        max_share = None
        g11_pass = True
    pf_c = co.get('profit_factor')
    pf_b = bo.get('profit_factor')
    gates = {
        'G1_net_expectancy': {
            'pass': bool((co.get('expectancy_r') or -1) > 0),
            'value': co.get('expectancy_r'), 'threshold': '> 0 R per trade'},
        'G2_profit_factor': {
            'pass': bool(pf_c is not None and pf_c >= 1.10),
            'value': pf_c, 'threshold': '>= 1.10'},
        'G3_improvement_vs_baseline': {
            'pass': bool((co.get('expectancy_r') is not None and bo.get('expectancy_r') is not None and
                          co['expectancy_r'] > bo['expectancy_r']) and
                         (pf_c is not None and pf_b is not None and pf_c > pf_b)),
            'value': {'candidate_expectancy_r': co.get('expectancy_r'),
                      'baseline_expectancy_r': bo.get('expectancy_r'),
                      'candidate_profit_factor': pf_c,
                      'baseline_profit_factor': pf_b},
            'threshold': 'candidate expectancy > baseline AND candidate PF > baseline'},
        'G4_drawdown': {
            'pass': bool((co.get('max_drawdown_r') is not None and bo.get('max_drawdown_r') is not None and
                          co['max_drawdown_r'] <= bo['max_drawdown_r'])),
            'value': {'candidate_max_drawdown_r': co.get('max_drawdown_r'),
                      'baseline_max_drawdown_r': bo.get('max_drawdown_r'),
                      'definition': 'cumulative net R in chronological realised (exit) order',
                      'candidate_max_drawdown_r_entry_order': co.get('max_drawdown_r_entry_order'),
                      'baseline_max_drawdown_r_entry_order': bo.get('max_drawdown_r_entry_order')},
            'threshold': 'candidate <= baseline (no worse)'},
        'G5_sample_adequacy': {
            'pass': bool(int(co.get('n') or 0) >= 40 and
                         int(co.get('n') or 0) >= 0.60 * max(1, int(bo.get('n') or 0))),
            'value': {'candidate_n': co.get('n'), 'baseline_n': bo.get('n'),
                      'candidate_share_of_baseline': (co.get('n') / bo.get('n')) if bo.get('n') else None,
                      'broad_comparison_claim': bool(bo.get('n') and
                                                     (co.get('n') or 0) >= 0.60 * bo.get('n'))},
            'threshold': 'n >= 40 AND n >= 60% of baseline trades'},
        'G6_calendar_year_buckets': {
            'pass': g6_pass,
            'value': {'enforced': g6_enforced, 'buckets_n_ge_5': years_ge5,
                      'positive_buckets': pos_years,
                      'positive_fraction': g6_frac},
            'threshold': '>= 60% of calendar-year buckets with n>=5 positive (when >=2 such buckets)'},
        'G7_chronological_halves': {
            'pass': bool((bundle_c['halves']['early'].get('expectancy_r') or -1) > 0 and
                         (bundle_c['halves']['late'].get('expectancy_r') or -1) > 0),
            'value': {'early': bundle_c['halves']['early'],
                      'late': bundle_c['halves']['late']},
            'threshold': 'candidate expectancy > 0 in both fixed halves'},
        'G8_cost_stress': {
            'pass': bool((stress_c['2x'].get('expectancy_r') or -1) > 0 and
                         (stress_c['3x'].get('expectancy_r') or -1) > 0),
            'value': stress_c,
            'threshold': 'candidate net expectancy > 0 at 2x and 3x fees'},
        'G9_sides': {
            'pass': g9_pass, 'value': side_checks,
            'threshold': 'each side with n >= 15 has candidate expectancy >= 0'},
        'G10_funding_integrity': {
            'pass': bool(not failed_funding_excluded and
                         int(co.get('funding_complete_trades') or 0) == int(co.get('n') or 0) and
                         int(bo.get('funding_complete_trades') or 0) == int(bo.get('n') or 0)),
            'value': {'candidate_funding_complete_pct': co.get('funding_complete_pct'),
                      'baseline_funding_complete_pct': bo.get('funding_complete_pct'),
                      'excluded_incomplete_funding_total': int(failed_funding_excluded),
                      'per_pair_excluded': {p: {'base': m['excluded_incomplete_funding_base'],
                                                'cand': m['excluded_incomplete_funding_cand']}
                                            for p, m in metas.items()}},
            'threshold': '100% counted trades complete settled-funding coverage; missing-settlement trades excluded fail-closed'},
        'G11_concentration': {
            'pass': g11_pass,
            'value': {'candidate_total_r': total_c,
                      'max_pair': max_pair[0] if max_pair else None,
                      'max_pair_total_r': max_pair[1] if max_pair else None,
                      'max_pair_share': max_share,
                      'by_pair_total_r': {k: round(v, 6) for k, v in sorted(pair_tot.items())}},
            'threshold': 'no single pair > 50% of candidate total R when total R > 0'},
        'G12_portfolio_bootstrap': {
            'pass': bool(boot_c.get('prob_dd_ge_0p15', 1.0) <= 0.10 and
                         boot_c.get('prob_dd_ge_0p15', 1.0) <= boot_b.get('prob_dd_ge_0p15', 1.0)),
            'value': {'candidate': boot_c, 'baseline': boot_b},
            'threshold': 'candidate P(DD>=15% at 1% risk) <= 0.10 AND <= baseline; P(DD>=10%) reported'},
        'G13_mtm_cross_check': {
            'pass': bool(mtm_c.get('max_dd_mtm', 1.0) <= mtm_b.get('max_dd_mtm', 0.0)),
            'value': {'candidate': mtm_c, 'baseline': mtm_b},
            'threshold': 'candidate MTM max drawdown <= baseline MTM max drawdown at matched 1% risk'},
        'G14_parity_causality': {
            'pass': bool(syn['ok'] and labels['ok'] and trunc['ok'] and
                         frozen['ok'] and subset['ok']),
            'value': {'synthetic_contemporaneous': syn, 'label_alignment': labels,
                      'truncation_and_perturbation': trunc,
                      'frozen_engine_parity': frozen,
                      'candidate_subset_audit': subset,
                      'leader_causality': frozen.get('leader_causality_assert')},
            'threshold': 'baseline parity + candidate subset + all four causality proofs pass'},
        'G15_independent_reproduction': {
            'pass': bool(repro_ok),
            'value': {'candidate_csv_reproduction': repro_c,
                      'baseline_csv_reproduction': repro_b,
                      'pre_registration_sha256': prereg_sha,
                      'pre_registration_sha256_expected': commit_doc.get('pre_registration_sha256'),
                      'fresh_manifest_sha256': manifest_sha,
                      'fresh_manifest_sha256_expected': gate.get('manifest_sha256'),
                      'artifacts': ['trades_T4-BASE.csv', 'trades_T4-BASE.json',
                                    'trades_T4-C1.csv', 'trades_T4-C1.json',
                                    'statistics_t4.json', 'portfolio_bootstrap_t4.json',
                                    'portfolio_mtm_t4.json', 'causality_t4.json',
                                    'data_quality_gate_t4.json', 'REPRODUCE.md'],
                      'independent_reviewer_reproduction_status':
                          'PENDING_INDEPENDENT_REVIEWER (deterministic self-reproduction from committed per-trade CSVs passes; reviewer must independently re-run per REPRODUCE.md)'},
            'threshold': 'committed per-trade evidence reproduces expectancy/PF/max-DD/buckets/bootstrap to deterministic tolerance; independent reviewer re-run required before promotion'}
    }
    all_pass = all(bool(g['pass']) for g in gates.values())
    k5 = bool(int(co.get('n') or 0) < 40)
    verdict = 'PASS' if all_pass else 'REJECT'
    verdict_reason = ('ALL_PRE_REGISTERED_GATES_PASS' if all_pass else
                      ('K5 INCONCLUSIVE - candidate n < 40' if k5 else
                       'ONE_OR_MORE_PRE_REGISTERED_GATES_FAILED'))
    result = {
        'trial_id': c.TRIAL_ID,
        'generated_utc': generated,
        'pre_registration_sha256': prereg_sha,
        'pre_registration_commit': commit_doc.get('pre_registration_commit'),
        'fresh_manifest_sha256': manifest_sha,
        'fresh_data_dir': str(c.fresh_dir()),
        'seed': c.SEED,
        'evaluation_window': {'start_utc': c.WINDOW_START_UTC,
                              'end_utc': c.WINDOW_END_UTC},
        'costs': {'fee_per_side_bps': c.FEE_PER_SIDE_BPS,
                  'funding': 'all settled settlements strictly after entry through exit; fail closed on missing hold settlement'},
        'verdict': verdict,
        'verdict_reason': verdict_reason,
        'gates': gates,
        'metrics': {
            'definitions': {
                'expectancy_r': 'mean net R per trade at 1x 7 bps/side fee + settled funding',
                'profit_factor': 'sum positive net R / abs(sum negative net R)',
                'max_drawdown_r': 'max peak-to-trough of cumulative net R ordered by exit time (realised order)',
                'max_drawdown_r_entry_order': 'same in entry-time trade sequence (reported for transparency)',
                'halves': 'early entries < 2025-12-15T00:00:00Z; late >= 2025-12-15T00:00:00Z',
                'regimes': 'descriptive only; btc_vol causal decision-time label; btc_trend/btc_reversal on BTC 4h; pair_trend on pair 4h',
            },
            'candidate_T4-C1': bundle_c,
            'baseline_T4-BASE': bundle_b,
            'cost_stress_candidate': stress_c,
            'cost_stress_baseline': stress_b,
        },
        'n': {'candidate': co.get('n'), 'baseline': bo.get('n'),
              'candidate_share_of_baseline': (co.get('n') / bo.get('n')) if bo.get('n') else None},
        'expectancy_r': {'candidate': co.get('expectancy_r'), 'baseline': bo.get('expectancy_r')},
        'profit_factor': {'candidate': pf_c, 'baseline': pf_b},
        'max_drawdown_r': {'candidate': co.get('max_drawdown_r'),
                           'baseline': bo.get('max_drawdown_r')},
        'cost_stress': {'candidate': stress_c, 'baseline': stress_b},
        'statistics': {
            'permutation_test': perm,
            'deflated_sharpe': {'candidate': diag.get('dsr_candidate'),
                                'baseline': diag.get('dsr_baseline'),
                                'n_trials': diag.get('n_trials_accounting'),
                                'trial_count_note': diag.get('trial_count_note')},
            'pbo': diag.get('pbo'),
            'bh_fdr': diag.get('bh_fdr'),
            'summary_candidate': stat_c,
            'summary_baseline': stat_b,
            'multiple_testing_full': diag,
        },
        'portfolio_bootstrap': {'candidate': boot_c, 'baseline': boot_b},
        'mtm': {'candidate': mtm_c, 'baseline': mtm_b},
        'per_pair': metas,
        'causality': {
            'synthetic_contemporaneous': syn, 'label_alignment': labels,
            'truncation_and_perturbation': trunc,
            'frozen_engine_parity': frozen,
            'candidate_subset_audit': subset,
            'leader_causality': frozen.get('leader_causality_assert'),
            'manifest_verify': manifest_verify,
        },
        'kill_criteria': {
            'K1_data_quality_abort': bool(gate.get('k1_abort')),
            'K2_funding_incomplete': bool(failed_funding_excluded > 0),
            'K3_causality_failed': bool(not (syn['ok'] and labels['ok'] and trunc['ok'])),
            'K4_parity_subset_failed': bool(not (frozen['ok'] and subset['ok'])),
            'K5_candidate_n_lt_40': k5,
            'K6_gate_or_parameter_change_after_results': False,
            'K7_independent_reproduction_pending': True,
        },
        'data_quality_gate': {'ok': gate.get('ok'), 'totals': gate.get('totals'),
                              'path': 'research/external_tech/evidence/v24/T4/data_quality_gate_t4.json'},
        'fresh_manifest_verify': {'ok': manifest_verify.get('ok'),
                                  'errors': manifest_verify.get('errors'),
                                  'errors_count': len(manifest_verify.get('errors') or [])},
        'verdict_note': ('PASS requires ALL pre-registered gates to pass; independent '
                         'reviewer reproduction (G15) remains a separate binding step '
                         'before any promotion decision. No strategy/config/risk/paper-state/'
                         'production change; research-only; no promotion approval.'),
        'command': command,
        'test_command': ('VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python '
                         '-m pytest -q tests/test_v24_t4.py'),
    }
    _write_json(EVID / 'result.json', result)
    print(f'[T4] verdict={verdict} reason={verdict_reason}', flush=True)
    for gid, g in gates.items():
        print(f'[T4] {gid}: {g["pass"]}  {g.get("value") if gid in ("G1_net_expectancy", "G2_profit_factor", "G4_drawdown", "G5_sample_adequacy") else ""}', flush=True)
    return 0 if verdict == 'PASS' else 2


if __name__ == '__main__':
    raise SystemExit(main())
