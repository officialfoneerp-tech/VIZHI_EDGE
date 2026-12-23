"""Independent V25-H2 audit evidence tests (no retry / no promotion)."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
AUD = ROOT / 'research/external_tech/evidence/v25_h2_audit'
V25 = ROOT / 'research/external_tech/evidence/v25'


def load():
    return json.loads((AUD / 'RAW_RECHECK_V25_H2_AUDIT.json').read_text())


def test_h2_audit_reproduction_checks_all_pass():
    a = load()
    assert a['all_reproduction_checks_ok'] is True
    assert all(a['checks'].values())
    assert a['raw_quality']['ok'] is True
    assert a['raw_quality']['rows_1h'] == 391256
    assert a['raw_quality']['funding_rows'] == 71051
    assert a['funding_completeness']['ok'] is True
    assert a['funding_completeness']['signal_missing_count'] == 0
    assert a['funding_completeness']['hold_missing_count'] == 0
    assert a['leakage_timing']['timing_checks_ok'] is True
    assert a['leakage_timing']['future_funding_perturbation_invariant'] is True
    # G5 halves are the daily-bucket split; weekly-index split is explicitly labeled.
    assert abs(a['daily_buckets']['halves']['early'] - 0.787849844) < 1e-8
    assert abs(a['daily_buckets']['halves']['late'] - 0.643057032) < 1e-8
    assert 'halves_weekly_index_split_early_net' in a['reconstruction']
    assert 'NOT protocol G5' in a['reconstruction']['halves_note']


def test_reported_h2_return_and_accounting_are_exact():
    a = load()
    r = a['reconstruction']
    assert abs(r['total_net_additive'] - 1.4309068765447241) < 1e-12
    assert abs(r['total_price'] - 1.324276171544724) < 1e-12
    assert abs(r['total_funding'] - 0.168230705) < 1e-12
    assert abs(r['total_fees'] - 0.0616) < 1e-12
    assert r['abs_diff_reported_total_net'] < 1e-8  # 8-dp report rounding
    assert r['max_abs_diff_vs_committed_csv']['net'] < 1e-12
    assert r['pair_attribution_max_abs_diff'] < 1e-12
    assert r['weight_mismatch_weeks'] == 0
    assert abs(r['profit_factor_weekly'] - 2.260030406) < 1e-8
    assert r['positive_weeks'] == 62
    # The reported number is the locked linear fixed-base PnL, not compounding.
    assert abs(r['compounded_weekly_total_return'] - 2.693792894) < 1e-8
    assert r['compounded_weekly_maxdd'] > r['additive_realized_maxdd']
    assert r['compounded_daily_maxdd'] > 0.24
    assert abs(a['daily_recheck']['max_abs_diff_vs_daily_csv']) < 1e-12


def test_pre_registered_failures_reproduce():
    a = load()
    b = a['risk_bootstrap']
    assert b['independent']['block'] == 1.0
    assert abs(b['independent']['prob_dd_ge_15'] - 0.4636) < 1e-12
    assert abs(b['independent']['prob_dd_ge_10'] - 0.844) < 1e-12
    assert b['independent']['prob_dd_ge_15'] > 0.10
    # Even longer stationary blocks stay far above the 0.10 gate.
    for entry in b['block_length_sensitivity_diagnostic'].values():
        assert entry['prob_dd_ge_15'] > 0.35
    d = a['dsr_recheck']
    assert d['n_trials'] == 110
    assert abs(d['dsr'] - 7.609607388658901e-11) < 1e-15
    assert d['dsr'] < 0.95
    assert d['diagnostic_dsr_by_n_trials']['2'] < 0.95
    assert abs(d['candidate_daily_sharpe'] - 0.11326848) < 1e-8
    assert abs(d['expected_max_daily_sharpe'] - 0.34426548) < 1e-8
    bh = a['bh_fdr_recheck']
    assert bh['bh_adjusted']['V25-H2-XS-FUNDING-CARRY'] < 0.10
    assert abs(bh['p_values']['V25-H2-XS-FUNDING-CARRY']['p_one_sided'] - 0.00159984) < 1e-10
    pbo = a['pbo_recheck']['independent']
    assert pbo['blocks'] == 8 and pbo['splits'] == 70
    assert pbo['failures'] == 0 and pbo['pbo'] == 0.0
    assert pbo['is_best_counts'] == {'V25-H2-XS-FUNDING-CARRY': 70}


def test_price_dominance_and_schedule_confound_are_recorded():
    a = load()
    p = a['provenance_mix']
    assert abs(p['price_share_of_net'] - 0.925480332) < 1e-8
    assert abs(p['funding_share_of_net'] - 0.117569290) < 1e-8
    s = a['schedule_bias']
    assert s['selection_counts'] == {'long4': 216, 'short4': 53,
                                     'long8': 90, 'short8': 253}
    assert abs(s['schedule_aligned_share'] - 0.766339869) < 1e-8
    assert s['expected_random_aligned_share'] == 0.5
    assert abs(s['aligned_legs_share_of_gross'] - 0.775185904) < 1e-8
    # dynamic funding schedules exist in the raw data
    meta = a['pair_metadata']
    assert meta['MEME/USDT:USDT']['eval_interval_histogram']['1'] == 334
    assert meta['CKB/USDT:USDT']['dominant_funding_interval_h'] == '8h'
    # top 5 weeks account for about half the net PnL
    assert abs(a['reconstruction']['top5_weeks_share'] - 0.504724876) < 1e-8
    assert a['reconstruction']['ex_top5_weeks_total'] > 0


def test_liquidity_and_binding_rejection_unchanged():
    a = load()
    lc = a['liquidity_costs']
    assert abs(lc['turnover_units_gross'] - 88.0) < 1e-9
    assert abs(lc['total_fee_cost'] - 0.0616) < 1e-12
    assert lc['fee_stress']['2x']['total_net'] > 0
    assert lc['fee_stress']['3x']['total_net'] > 0
    assert lc['book_size_scenarios']['1000000']['share_over_5pct_24h_volume'] > 0.10
    assert lc['book_size_scenarios']['10000000']['share_over_10pct_24h_volume'] > 0.40
    # The audit must not change the binding V25 verdict/gates.
    result = json.loads((V25 / 'RESULT_V25.json').read_text())
    h2 = result['hypotheses']['V25-H2-XS-FUNDING-CARRY']
    assert h2['verdict'] == 'REJECT'
    assert h2['decision'] == 'REJECTED_AT_DEV'
    assert h2['failed_gates'] == ['G7_benchmarks_risk', 'G8_multiple_testing']
    assert result['stop_new_experiments'] is True


def test_weekly_and_daily_evidence_shapes_match():
    weekly = pd.read_csv(AUD / 'weekly_recheck_V25_H2.csv')
    daily = pd.read_csv(AUD / 'daily_recheck_V25_H2.csv')
    pairs = pd.read_csv(AUD / 'pair_recheck_V25_H2.csv')
    assert len(weekly) == 102
    assert len(daily) == 715
    assert len(pairs) == 12
    assert abs(weekly['net_pnl'].sum() - 1.4309068765447241) < 1e-12
    assert abs(daily['V25-H2-XS-FUNDING-CARRY'].sum() - 1.4309068765447241) < 1e-12
    assert abs(pairs['net_pnl'].sum() - 1.4309068765447241) < 1e-12
    assert abs(daily['price_pnl'].sum() - 1.324276171544724) < 1e-10
    assert abs(daily['funding_pnl'].sum() - 0.168230705) < 1e-10
    assert abs(daily['fee_pnl'].sum() - 0.0616) < 1e-10
