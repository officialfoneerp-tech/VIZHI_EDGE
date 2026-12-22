#!/usr/bin/env python3
"""V24-T3 fixed experiment: implement and run the pre-registered trial once.

RESEARCH ONLY. Uses only the fresh unseen Binance USD-M panel mounted read-only
at /tmp/data/fresh (or VIZHI_FRESH_DATA) and the committed manifest. Writes
only under the T3 evidence directory. No network, no credentials, no orders,
no strategy/config/risk/paper-state or production change.
"""
from __future__ import annotations

import argparse
import json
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

from tools import v24_t3_checks as ck  # noqa: E402
from tools import v24_t3_core as core  # noqa: E402
from tools import v24_t3_report as report  # noqa: E402
from tools import v24_t3_stats as st  # noqa: E402

DIMENSIONS = ('btc_trend', 'btc_vol', 'btc_reversal', 'pair_trend')


def _regime_table(trades, dim):
    buckets = {}
    for t in trades:
        buckets.setdefault(str(t.get(dim) or 'unknown'), []).append(t)
    return {k: st.arm_metrics(v) for k, v in sorted(buckets.items())}


def _half_split(trades, median_ms):
    first = [t for t in trades if int(t['entry_ms']) <= median_ms]
    second = [t for t in trades if int(t['entry_ms']) > median_ms]
    return first, second


def _own_median_diag(trades):
    med = float(np.median([int(t['entry_ms']) for t in trades]))
    a, b = _half_split(trades, med)
    return {'median_entry_ms': med, 'first': st.arm_metrics(a),
            'second': st.arm_metrics(b)}


def _stress_ok(m):
    exp = m.get('expectancy_r')
    pf = m.get('profit_factor')
    return bool(exp is not None and exp > 0
                and pf is not None and pf > 1.0)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default=os.environ.get('VIZHI_FRESH_DATA', '/tmp/data/fresh'))
    ap.add_argument('--manifest', default=str(ROOT / core.MANIFEST_REL))
    ap.add_argument('--out', default=str(ROOT / 'research/external_tech/evidence/v24/T3'))
    args = ap.parse_args(argv)
    data_dir = Path(args.data)
    manifest_path = Path(args.manifest)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    generated = datetime.now(timezone.utc).isoformat()

    # ---- locked pre-registration hash check -------------------------------
    prereg_path = ROOT / core.PRE_REG_REL
    prereg_sha = core.sha256_file(prereg_path)
    commit_record = json.loads((ROOT / core.COMMIT_REL).read_text())
    prereg_commit_ok = (commit_record.get('pre_registration_sha256') == prereg_sha)
    expected_prereg_sha = '3c0b1126706752b135a8828f1e91c6959acdb85b28755bcb931c1700cdd192b4'
    prereg_matches_expected = (prereg_sha == expected_prereg_sha)

    # ---- gate 1: data quality (fail-closed) ------------------------------
    gate1_pre, data = core.load_fresh_data(data_dir, manifest_path)
    manifest = data['manifest']
    manifest_sha = manifest.get('manifest_sha256')
    manifest_file_sha = data['manifest_file_sha256']

    # ---- replay both fixed arms on the fresh panel -----------------------
    baseline = core.replay_all(data, 'baseline')
    candidate = core.replay_all(data, 'candidate')
    base_by_pair, cand_by_pair = {}, {}
    for t in baseline:
        base_by_pair.setdefault(t['pair'], []).append(t)
    for t in candidate:
        cand_by_pair.setdefault(t['pair'], []).append(t)
    for p in core.PAIRS:
        base_by_pair.setdefault(p, [])
        cand_by_pair.setdefault(p, [])
    ctx = core.build_context(data)
    core.attach_context(baseline, ctx)
    core.attach_context(candidate, ctx)

    funding_by_pair = {p: data['pairs'][p]['funding_list'] for p in core.PAIRS}
    hold_missing, hold_missing_examples = core.hold_missing_settlements(
        candidate, funding_by_pair)
    missing_entry_funding = core.entry_funding_missing(candidate)
    gate1_value = dict(gate1_pre)
    gate1_value['hold_window_missing_settlements'] = int(hold_missing)
    gate1_value['hold_window_missing_settlement_examples'] = hold_missing_examples
    gate1_value['missing_entry_funding'] = int(missing_entry_funding)
    gate1_value['funding_fail_closed_ok'] = bool(
        hold_missing == 0 and missing_entry_funding == 0)
    gate1_passed = bool(gate1_pre.get('data_quality_ok')
                        and hold_missing == 0 and missing_entry_funding == 0)
    gate1_value['passed'] = gate1_passed
    gates = {'data_quality': {'passed': gate1_passed, 'value': gate1_value}}

    # ---- gate 2: baseline parity with frozen simulate_pair_variant -------
    parity = core.baseline_parity(data, base_by_pair)
    identical_entries = ck.identical_entries_check(baseline, candidate)
    gate2_value = {
        'parity_all_ok': parity['parity_all_ok'],
        'pairs': parity['pairs'],
        'arms_identical_entries': identical_entries,
        'cost_model_note': (
            'frozen simulate_pair_variant net r uses execution_costs '
            '(Binance fee+spread+impact); the harness recomputes net R for '
            'both arms under the pre-registered uniform 7 bps/side model. '
            'Entry, exit, risk0, r_gross and all structural keys match '
            'trade-for-trade; cost-model difference documented per pair.'),
    }
    gate2_passed = bool(parity['parity_all_ok'] and identical_entries['ok'])
    gate2_value['passed'] = gate2_passed
    gates['baseline_parity'] = {'passed': gate2_passed, 'value': gate2_value}

    # ---- gate 3: causality / truncation / synthetic checks ---------------
    synthetic = core.synthetic_known_cases()
    next_open = {
        'candidate': ck.next_open_entry_check(candidate),
        'baseline': ck.next_open_entry_check(baseline),
    }
    truncation = ck.truncation_parity(data, base_by_pair, cand_by_pair,
                                      fractions=(0.7, 0.8, 0.9))
    future_pert = ck.future_bar_perturbation(data, base_by_pair, cand_by_pair)
    future_ic = ck.future_return_ic_check()
    funding_caus = ck.funding_causality_check(data, candidate)
    gate3_passed = bool(
        synthetic['all_ok']
        and next_open['candidate']['all_next_open']
        and next_open['baseline']['all_next_open']
        and truncation['all_ok']
        and future_pert['all_ok']
        and future_ic['ok']
        and funding_caus['ok'])
    causality = {
        'synthetic_known_cases': synthetic,
        'next_open': next_open,
        'truncation': truncation,
        'future_bar_perturbation': future_pert,
        'future_return_ic': future_ic,
        'funding': funding_caus,
    }
    gate3_value = {
        'synthetic_known_cases_all_ok': synthetic['all_ok'],
        'next_open_candidate_all': next_open['candidate']['all_next_open'],
        'next_open_baseline_all': next_open['baseline']['all_next_open'],
        'truncation_all_ok': truncation['all_ok'],
        'truncation_n_checks': truncation['n_checks'],
        'truncation_value_diffs': sum(
            a['value_diffs'] for c in truncation['checks']
            for a in c['arms'].values()),
        'truncation_missing': sum(
            a['missing'] for c in truncation['checks']
            for a in c['arms'].values()),
        'future_bar_perturbation_all_ok': future_pert['all_ok'],
        'future_return_ic_ok': future_ic['ok'],
        'future_return_ic_max_abs': future_ic['max_abs_ic'],
        'funding_causality_ok': funding_caus['ok'],
        'unit_test_suite': 'tests/test_v24_t3.py (run separately; same checks)',
    }
    gate3_value['passed'] = gate3_passed
    gates['causality_truncation'] = {'passed': gate3_passed, 'value': gate3_value}

    # ---- metrics ---------------------------------------------------------
    overall = {'candidate': st.arm_metrics(candidate),
               'baseline': st.arm_metrics(baseline)}
    by_side = {
        'candidate': st.group_metrics(candidate, st.side_key),
        'baseline': st.group_metrics(baseline, st.side_key),
    }
    by_year = {
        'candidate': st.group_metrics(candidate, st.year_key),
        'baseline': st.group_metrics(baseline, st.year_key),
    }
    by_regime = {
        arm: {dim: _regime_table(rows, dim) for dim in DIMENSIONS}
        for arm, rows in (('candidate', candidate), ('baseline', baseline))
    }

    # Chronological halves: common pooled median entry timestamp
    pooled_entry_ms = ([int(t['entry_ms']) for t in candidate]
                       + [int(t['entry_ms']) for t in baseline])
    common_median_ms = float(np.median(pooled_entry_ms))
    halves = {}
    for arm, rows in (('candidate', candidate), ('baseline', baseline)):
        a, b = _half_split(rows, common_median_ms)
        halves[arm] = {'first': st.arm_metrics(a), 'second': st.arm_metrics(b)}
    own_median_diag = {
        'candidate': _own_median_diag(candidate),
        'baseline': _own_median_diag(baseline),
        'note': ('entries are identical across arms, so own-median splits are '
                 'diagnostics only; the gate uses the common pooled median'),
    }

    # ---- gate 4: adequacy -------------------------------------------------
    cand_years_ge5 = {y: v for y, v in by_year['candidate'].items()
                      if (v.get('n') or 0) >= 5}
    gate4_passed = bool(overall['candidate']['n'] >= 40
                        and overall['baseline']['n'] >= 40
                        and len(cand_years_ge5) >= 2)
    gate4_value = {
        'n_candidate': overall['candidate']['n'],
        'n_baseline': overall['baseline']['n'],
        'n_year_buckets_candidate_ge5': len(cand_years_ge5),
        'year_buckets_ge5': sorted(cand_years_ge5),
        'year_buckets_all_candidate': {y: v['n'] for y, v in by_year['candidate'].items()},
        'sufficient_side_cells': {s: (v['n'] >= 20)
                                  for s, v in by_side['candidate'].items()},
        'note': 'per-side/per-regime cells with n<20 are marked insufficient',
    }
    gate4_value['passed'] = gate4_passed
    gates['adequacy'] = {'passed': gate4_passed, 'value': gate4_value}

    # ---- gates 5/6/7: return / PF / vs baseline --------------------------
    c_over, b_over = overall['candidate'], overall['baseline']
    g5 = bool(c_over['expectancy_r'] is not None and c_over['expectancy_r'] > 0)
    gates['net_expectancy'] = {
        'passed': g5,
        'value': {'candidate_expectancy_r': c_over['expectancy_r'],
                  'rule': 'candidate net expectancy > 0 (strict)'}}
    g6 = bool(c_over['profit_factor'] is not None and c_over['profit_factor'] >= 1.10)
    gates['profit_factor'] = {
        'passed': g6,
        'value': {'candidate_pf': c_over['profit_factor'],
                  'threshold': 1.10, 'rule': 'candidate PF >= 1.10'}}
    g7 = bool(c_over['expectancy_r'] > b_over['expectancy_r']
              and c_over['profit_factor'] > b_over['profit_factor'])
    gates['vs_baseline_return'] = {
        'passed': g7,
        'value': {
            'candidate_expectancy_r': c_over['expectancy_r'],
            'baseline_expectancy_r': b_over['expectancy_r'],
            'candidate_pf': c_over['profit_factor'],
            'baseline_pf': b_over['profit_factor'],
            'conditions': {
                'expectancy_gt_baseline': bool(c_over['expectancy_r'] > b_over['expectancy_r']),
                'pf_gt_baseline_strict': bool(c_over['profit_factor'] > b_over['profit_factor']),
            }}}

    # ---- cost stress -----------------------------------------------------
    cost_stress = st.cost_stress_all({'candidate': candidate, 'baseline': baseline})
    stress_checks = {
        'cand_2x': _stress_ok(cost_stress['candidate']['2x']),
        'cand_3x': _stress_ok(cost_stress['candidate']['3x']),
    }
    g11 = all(stress_checks.values())
    gates['cost_stress'] = {
        'passed': bool(g11),
        'value': {'checks': stress_checks, 'stress': cost_stress,
                  'rule': ('at 2x and 3x fees candidate expectancy > 0 and '
                           'candidate PF > 1.0; both arms reported at 1x/2x/3x')}}

    # ---- gate 9: year-bucket stability -----------------------------------
    total_b = len(cand_years_ge5)
    pos_b = sum(1 for v in cand_years_ge5.values()
                if v.get('expectancy_r') is not None and v['expectancy_r'] > 0)
    share = (pos_b / total_b) if total_b else None
    g9 = bool(total_b >= 2 and share is not None and share >= 0.60)
    gates['year_bucket_stability'] = {
        'passed': g9,
        'value': {'n_buckets_n_ge_5': total_b, 'positive_buckets': pos_b,
                  'positive_share': share, 'threshold': 0.60,
                  'buckets': {y: {'n': v['n'], 'expectancy_r': v['expectancy_r'],
                                  'pf': v['profit_factor']}
                              for y, v in cand_years_ge5.items()}}}

    # ---- gate 10: chronological halves -----------------------------------
    h_ok_pos = all(halves['candidate'][h]['expectancy_r'] > 0
                   for h in ('first', 'second'))
    h_ok_vs = all(
        halves['candidate'][h]['expectancy_r'] >= halves['baseline'][h]['expectancy_r']
        for h in ('first', 'second'))
    g10 = bool(h_ok_pos and h_ok_vs)
    gates['chronological_halves'] = {
        'passed': g10,
        'value': {
            'common_pooled_median_entry_ms': common_median_ms,
            'common_pooled_median_utc': core.ms_to_iso(common_median_ms),
            'halves': halves,
            'candidate_positive_both_halves': bool(h_ok_pos),
            'candidate_ge_baseline_both_halves': bool(h_ok_vs),
            'own_median_splits_diagnostic': own_median_diag,
        }}

    # ---- gate 12: side metrics -------------------------------------------
    side_checks = {}
    for side, v in by_side['candidate'].items():
        if (v.get('n') or 0) >= 20:
            side_checks[side] = bool(v['expectancy_r'] is not None
                                     and v['expectancy_r'] > 0)
    g12 = all(side_checks.values()) if side_checks else False
    gates['side_metrics'] = {
        'passed': bool(g12),
        'value': {'gated_sides_n_ge_20': side_checks,
                  'candidate_by_side': by_side['candidate'],
                  'baseline_by_side': by_side['baseline'],
                  'rule': ('every side with n>=20 in the candidate arm has '
                           'candidate expectancy > 0; all sides reported')}}

    # ---- gate 13: regime context -----------------------------------------
    regime_checks = {}
    insufficient = []
    for dim in DIMENSIONS:
        ct = by_regime['candidate'][dim]
        bt = by_regime['baseline'][dim]
        for bucket, cv in ct.items():
            n = cv.get('n') or 0
            if n < 20:
                insufficient.append({'dim': dim, 'bucket': bucket, 'n': n})
                continue
            bv = bt.get(bucket)
            ce = cv.get('expectancy_r')
            be = None if bv is None else bv.get('expectancy_r')
            c_ok = bool(ce is not None and ce >= 0)
            v_ok = bool(ce is not None and be is not None and ce >= be - 0.05)
            regime_checks[f'{dim}::{bucket}'] = {
                'n_candidate': n,
                'candidate_expectancy_r': ce,
                'baseline_expectancy_r': be,
                'n_baseline': None if bv is None else bv.get('n'),
                'expectancy_non_negative': c_ok,
                'not_worse_than_baseline_by_0p05': v_ok,
                'gated': True,
                'ok': bool(c_ok and v_ok),
            }
    g13 = bool(regime_checks and all(v['ok'] for v in regime_checks.values()))
    gates['regime_context'] = {
        'passed': g13,
        'value': {'gated_buckets': regime_checks,
                  'insufficient_buckets_n_lt_20': insufficient,
                  'candidate_table': by_regime['candidate'],
                  'baseline_table': by_regime['baseline'],
                  'rule': ('every candidate bucket with n>=20 has expectancy '
                           '>= 0 and is no worse than the same baseline bucket '
                           'by more than 0.05R')}}

    # ---- gate 14: trade-level bootstrap CI -------------------------------
    ordered_cand = st.sort_for_drawdown(candidate)
    ordered_base = st.sort_for_drawdown(baseline)
    ci_cand = st.trade_level_ci([t['r'] for t in ordered_cand])
    ci_base = st.trade_level_ci([t['r'] for t in ordered_base])
    g14 = bool(ci_cand.get('ci95_low') is not None and ci_cand['ci95_low'] > 0)
    ci_block = {'candidate': ci_cand, 'baseline': ci_base}
    gates['ci_positive'] = {
        'passed': g14,
        'value': {'candidate': ci_cand, 'baseline': ci_base,
                  'rule': ('trade-level stationary-bootstrap 95% CI lower '
                           'bound of candidate mean net R > 0; 2,000 '
                           'resamples, seed 20261221, Politis-White block')}}

    # ---- gate 15: multiple testing ---------------------------------------
    mt = st.multiple_testing(
        [t['r'] for t in ordered_cand], [t['r'] for t in ordered_base],
        candidate, baseline)
    g15 = bool(mt['bh']['adj_p_le_0p10'] and mt['dsr_gt_0p50'])
    gates['multiple_testing'] = {
        'passed': g15,
        'value': {
            'bh_q': 0.10, 'bh_m': 1,
            'bh_adjusted_p': mt['bh']['adjusted_pvalues'][0],
            'bh_rejected': mt['bh']['rejected'][0],
            'p_raw': mt['paired_permutation']['p_one_sided'],
            'permutation': mt['paired_permutation'],
            'dsr_n_trials': mt['n_trials'],
            'trial_sharpes_order': mt['trial_sharpes_order'],
            'trial_sharpes': mt['trial_sharpes'],
            'dsr': mt['dsr'],
            'dsr_conservative_default_variance': mt['dsr_conservative_default_variance'],
            'psr_vs_zero_informational': mt['psr_vs_zero_informational'],
            'pbo_diagnostic': mt['pbo_diagnostic'],
            'gates': {'bh_adjusted_p_le_0p10': bool(mt['bh']['adj_p_le_0p10']),
                      'dsr_gt_0p50': bool(mt['dsr_gt_0p50'])},
            'rule': ('paired one-sided sign-flip permutation 10,000, seed '
                     '20261221, BH-FDR q=0.10 single primary contrast; DSR > '
                     '0.50 at n_trials=106 (two-arm trial-SR variance); PBO '
                     'reported as diagnostic only')}}

    # ---- gates 16/17: portfolio bootstrap + MTM cross-check --------------
    legs_cand = st.build_leg_rows(candidate)
    legs_base = st.build_leg_rows(baseline)
    pb_cand = st.portfolio_bootstrap(legs_cand)
    pb_base = st.portfolio_bootstrap(legs_base)
    tl_cand = st.trade_level_bootstrap_compare(candidate)
    tl_base = st.trade_level_bootstrap_compare(baseline)
    hc = pb_cand['levels']['0.0050']
    hb = pb_base['levels']['0.0050']
    pr_conds = {
        'prob_dd_ge_10_candidate_le_baseline': bool(hc['prob_dd_ge_10'] <= hb['prob_dd_ge_10']),
        'prob_dd_ge_15_candidate_le_0p15': bool(hc['prob_dd_ge_15'] <= 0.15),
        'dd_p95_candidate_le_baseline': bool(hc['dd_p95'] <= hb['dd_p95']),
    }
    g16 = all(pr_conds.values())
    gates['portfolio_risk'] = {
        'passed': bool(g16),
        'value': {
            'headline_risk_frac': 0.005,
            'headline': {'candidate': hc, 'baseline': hb},
            'conditions': pr_conds,
            'bootstrap': {'candidate': pb_cand, 'baseline': pb_base},
            'trade_level_bootstrap': {'candidate': tl_cand, 'baseline': tl_base},
            'ruin_reported': {'candidate': hc['ruin'], 'baseline': hb['ruin']},
            'rule': ('0.5% risk/trade: P(DD>=10%) cand <= base, P(DD>=15%) '
                     'cand <= 0.15, cand dd_p95 <= base dd_p95; report risk '
                     'grid 0.25/0.5/1.0% and trade-level bootstrap')}}

    mtm_cand = st.run_mtm(candidate, data_dir, 'candidate')
    mtm_base = st.run_mtm(baseline, data_dir, 'baseline')
    def _cons(mtm_arm, bs_arm):
        bs_dd = bs_arm['levels']['0.0050']['dd_p95']
        ratio = (mtm_arm['max_dd_mtm'] / bs_dd) if bs_dd and bs_dd > 0 else None
        return {'mtm_max_dd': mtm_arm['max_dd_mtm'],
                'bootstrap_dd_p95_0p005': bs_dd,
                'ratio_mtm_over_bootstrap_dd_p95': ratio,
                'disagree_over_2x': bool(ratio is not None and (ratio > 2.0 or ratio < 0.5))}
    cons_c = _cons(mtm_cand, pb_cand)
    cons_b = _cons(mtm_base, pb_base)
    disagree = bool(cons_c['disagree_over_2x'] or cons_b['disagree_over_2x'])
    mtm_consistency = {
        'candidate': cons_c, 'baseline': cons_b,
        'disagree_over_2x': disagree,
        'trusted_source_note': (
            'MTM is a single historical path (1h mark-to-market, margin, '
            'liquidation) and the calendar-day bootstrap is the resampled tail '
            'estimate. Where they differ by >2x the bootstrap is trusted for '
            'tail probability and the MTM path for liquidation/margin/path '
            'shape; both are reported and neither is used to lower a risk '
            'number.' if disagree else
            'No >2x disagreement between the MTM path and the calendar-day '
            'bootstrap dd_p95 at 0.5% risk; the bootstrap remains the tail '
            'estimate and MTM the path/margin/liquidation cross-check.'),
    }
    mtm_conds = {
        'candidate_mtm_dd_le_baseline': bool(mtm_cand['max_dd_mtm'] <= mtm_base['max_dd_mtm']),
        'candidate_not_liquidated': bool(not mtm_cand['liquidated']),
        'baseline_not_liquidated': bool(not mtm_base['liquidated']),
    }
    g17 = all(mtm_conds.values())
    gates['mtm_cross_check'] = {
        'passed': bool(g17),
        'value': {'conditions': mtm_conds,
                  'candidate': mtm_cand, 'baseline': mtm_base,
                  'consistency': mtm_consistency,
                  'rule': ('candidate MTM max_dd_mtm <= baseline max_dd_mtm, '
                           'liquidated == false; report max_dd_realized, '
                           'mtm_over_realised, exits worse than -1R, '
                           'gap_losses, peak open positions, skipped capacity')}}

    # ---- gate 8: drawdown no worse (headline R + MTM) --------------------
    dd_cond_r = bool(c_over['max_drawdown_r'] >= b_over['max_drawdown_r'])
    g8 = bool(dd_cond_r and mtm_conds['candidate_mtm_dd_le_baseline']
              and mtm_conds['candidate_not_liquidated']
              and mtm_conds['baseline_not_liquidated'])
    gates['drawdown_no_worse'] = {
        'passed': g8,
        'value': {
            'candidate_max_drawdown_r': c_over['max_drawdown_r'],
            'baseline_max_drawdown_r': b_over['max_drawdown_r'],
            'candidate_maxdd_signed_ge_baseline': dd_cond_r,
            'mtm_conditions': mtm_conds,
            'candidate_max_dd_mtm': mtm_cand['max_dd_mtm'],
            'baseline_max_dd_mtm': mtm_base['max_dd_mtm'],
            'rule': ('maxDD_cand >= maxDD_base signed (|maxDD_cand| <= '
                     '|maxDD_base|) and candidate MTM max DD <= baseline MTM '
                     'max DD with no liquidation in either arm')}}

    # ---- gate 18: independent reproduction from committed evidence -------
    trades_dir = out_dir
    for arm_name, rows in (('BASELINE', baseline), ('CANDIDATE', candidate)):
        df = pd.DataFrame(rows)
        df.to_csv(trades_dir / f'TRADES_{arm_name}_T3.csv.gz', index=False,
                  compression='gzip')
    reproduction = {}
    max_diff = 0.0
    diffs = []
    for arm, fname in (('baseline', 'TRADES_BASELINE_T3.csv.gz'),
                       ('candidate', 'TRADES_CANDIDATE_T3.csv.gz')):
        back = pd.read_csv(trades_dir / fname)
        rows_back = back.to_dict('records')
        m_back = st.arm_metrics(rows_back)
        for k in ('n', 'expectancy_r', 'profit_factor', 'total_r',
                  'max_drawdown_r', 'win_pct'):
            a = overall[arm].get(k)
            b = m_back.get(k)
            d = abs(float(a) - float(b)) if a is not None and b is not None else 0.0
            max_diff = max(max_diff, d)
            if d > 1e-9:
                diffs.append({'arm': arm, 'metric': k, 'result': a,
                              'recomputed': b, 'diff': d})
    repro_ok = bool(
        not diffs
        and prereg_commit_ok and prereg_matches_expected
        and bool(core.REPRODUCTION_COMMAND))
    gates['independent_reproduction'] = {
        'passed': repro_ok,
        'value': {
            'scope': ('local recomputation of headline metrics from the '
                      'committed per-trade CSVs and confirmation that the '
                      'pre-registration SHA-256 is unchanged; the reviewer '
                      'rerun is a separate step'),
            'metrics_recomputed_from_evidence': True,
            'max_abs_diff': max_diff,
            'diffs': diffs,
            'pre_registration_sha256': prereg_sha,
            'pre_registration_sha256_unchanged': bool(prereg_commit_ok and prereg_matches_expected),
            'pre_registration_commit_record': commit_record.get('pre_registration_commit'),
            'reproduction_command_present': bool(core.REPRODUCTION_COMMAND),
            'evidence_files': ['TRADES_BASELINE_T3.csv.gz',
                               'TRADES_CANDIDATE_T3.csv.gz'],
        }}

    # ---- order gates exactly as pre-registered ---------------------------
    gate_order = [
        'data_quality', 'baseline_parity', 'causality_truncation', 'adequacy',
        'net_expectancy', 'profit_factor', 'vs_baseline_return',
        'drawdown_no_worse', 'year_bucket_stability', 'chronological_halves',
        'cost_stress', 'side_metrics', 'regime_context', 'ci_positive',
        'multiple_testing', 'portfolio_risk', 'mtm_cross_check',
        'independent_reproduction',
    ]
    gates = {k: gates[k] for k in gate_order}

    # ---- verdict / result.json -------------------------------------------
    all_passed = all(bool(g.get('passed')) for g in gates.values())
    verdict = 'PASS' if all_passed else 'REJECT'
    decision = 'PASSED_DEV' if all_passed else 'REJECTED_AT_DEV'
    metrics = {
        'candidate': {
            'overall': overall['candidate'],
            'by_side': by_side['candidate'],
            'by_year': by_year['candidate'],
            'halves': halves['candidate'],
            'by_regime': by_regime['candidate'],
        },
        'baseline': {
            'overall': overall['baseline'],
            'by_side': by_side['baseline'],
            'by_year': by_year['baseline'],
            'halves': halves['baseline'],
            'by_regime': by_regime['baseline'],
        },
    }
    result = {
        'trial_id': 'V24-T3',
        'generated_utc': generated,
        'verdict': verdict,
        'decision': decision,
        'research_only': True,
        'no_strategy_config_risk_paper_change': True,
        'pre_registration_sha256': prereg_sha,
        'pre_registration_commit': commit_record.get('pre_registration_commit'),
        'pre_registration_commit_record': commit_record,
        'fresh_manifest_sha256': manifest_sha,
        'fresh_manifest_file_sha256': manifest_file_sha,
        'fresh_manifest_path': str(manifest_path),
        'fresh_data_dir': str(data_dir),
        'cutoff_utc': core.CUTOFF_UTC,
        'evaluation_window': core.EVAL_WINDOW,
        'pairs': list(core.PAIRS),
        'seed': core.SEED,
        'n_trials': core.N_TRIALS,
        'candidate_rule': {
            'partial_fraction': core.PARTIAL_FRAC,
            'partial_level_r': core.PARTIAL_R,
            'stop_atr': core.RISK_STOP_ATR,
            'target_r': core.TARGET_R,
            'max_bars': core.MAX_BARS,
            'warmup_bars': core.WARMUP,
            'fee_per_side_bps': 7.0,
            'note': ('identical C2 trend_pullback entries; 50% resting limit '
                     'at +1.0R, residual keeps original stop (never moved), '
                     '3R target and 30-bar cap; no trail/breakeven')},
        'verdict_source': ('all 18 pre-registered gates passed'
                           if all_passed else
                           'failed pre-registered gates: '
                           + ', '.join(k for k, g in gates.items() if not g.get('passed'))),
        'gates': gates,
        'n': {'candidate': overall['candidate']['n'],
              'baseline': overall['baseline']['n']},
        'expectancy_r': {'candidate': overall['candidate']['expectancy_r'],
                         'baseline': overall['baseline']['expectancy_r']},
        'profit_factor': {'candidate': overall['candidate']['profit_factor'],
                          'baseline': overall['baseline']['profit_factor']},
        'max_drawdown_r': {'candidate': overall['candidate']['max_drawdown_r'],
                           'baseline': overall['baseline']['max_drawdown_r']},
        'metrics': metrics,
        'cost_stress': cost_stress,
        'multiple_testing': mt,
        'ci': ci_block,
        'portfolio_bootstrap': {
            'candidate': pb_cand, 'baseline': pb_base,
            'trade_level_bootstrap': {'candidate': tl_cand, 'baseline': tl_base}},
        'mtm': {'candidate': mtm_cand, 'baseline': mtm_base},
        'mtm_consistency': mtm_consistency,
        'causality': causality,
        'baseline_parity': parity,
        'data_quality': gate1_value,
        'reproduction_command': core.REPRODUCTION_COMMAND,
        'command': core.REPRODUCTION_COMMAND,
        'reproduction_env': core.REPRODUCTION_ENV,
        'evidence_files': ['result.json', 'T3_RESULT.md', 'REPRODUCE.md',
                           'T3_DIAGNOSTICS.json',
                           'TRADES_BASELINE_T3.csv.gz',
                           'TRADES_CANDIDATE_T3.csv.gz'],
    }
    result = st.clean_json(result)
    (out_dir / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    diagnostics = st.clean_json({
        'trial_id': 'V24-T3',
        'generated_utc': generated,
        'data_quality': gate1_value,
        'baseline_parity': parity,
        'causality': causality,
        'metrics_by_side_year_halves_regimes': metrics,
        'portfolio_bootstrap': result['portfolio_bootstrap'],
        'mtm': result['mtm'],
        'mtm_consistency': mtm_consistency,
        'multiple_testing': mt,
        'cost_stress': cost_stress,
    })
    (out_dir / 'T3_DIAGNOSTICS.json').write_text(
        json.dumps(diagnostics, indent=2) + '\n')
    report.write_result_md(result, out_dir)
    report.write_reproduce_md(out_dir)
    print(json.dumps({
        'trial_id': 'V24-T3', 'verdict': verdict, 'decision': decision,
        'failed_gates': [k for k, g in gates.items() if not g.get('passed')],
        'candidate': {k: overall['candidate'][k] for k in
                      ('n', 'win_pct', 'expectancy_r', 'profit_factor',
                       'total_r', 'max_drawdown_r')},
        'baseline': {k: overall['baseline'][k] for k in
                     ('n', 'win_pct', 'expectancy_r', 'profit_factor',
                      'total_r', 'max_drawdown_r')},
        'output_dir': str(out_dir),
    }, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
