#!/usr/bin/env python3
"""V24-T3 fixed-experiment tests (research only).

Run with:
  VIZHI_FRESH_DATA=/tmp/data/fresh PYTHONDONTWRITEBYTECODE=1 \
  /home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v24_t3.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from tools import v24_t3_checks as ck  # noqa: E402
from tools import v24_t3_core as core  # noqa: E402
from tools import v24_t3_stats as st  # noqa: E402

DATA_DIR = Path(os.environ.get('VIZHI_FRESH_DATA', '/tmp/data/fresh'))
MANIFEST = ROOT / core.MANIFEST_REL
T3_DIR = ROOT / 'research/external_tech/evidence/v24/T3'
EXPECTED_PREREG_SHA = '3c0b1126706752b135a8828f1e91c6959acdb85b28755bcb931c1700cdd192b4'
EXPECTED_MANIFEST_FIELD_SHA = '884aa03b3c20cf99a638bfc29c8afd57d41206b0820e1538a4c01057c058fcaf'

GATE_NAMES = [
    'data_quality', 'baseline_parity', 'causality_truncation', 'adequacy',
    'net_expectancy', 'profit_factor', 'vs_baseline_return',
    'drawdown_no_worse', 'year_bucket_stability', 'chronological_halves',
    'cost_stress', 'side_metrics', 'regime_context', 'ci_positive',
    'multiple_testing', 'portfolio_risk', 'mtm_cross_check',
    'independent_reproduction',
]


@pytest.fixture(scope='session')
def fresh():
    if not DATA_DIR.exists() or not MANIFEST.exists():
        pytest.skip(f'fresh data/manifest absent ({DATA_DIR})')
    gate, data = core.load_fresh_data(DATA_DIR, MANIFEST)
    baseline = core.replay_all(data, 'baseline')
    candidate = core.replay_all(data, 'candidate')
    ctx = core.build_context(data)
    core.attach_context(baseline, ctx)
    core.attach_context(candidate, ctx)
    base_by, cand_by = {}, {}
    for t in baseline:
        base_by.setdefault(t['pair'], []).append(t)
    for t in candidate:
        cand_by.setdefault(t['pair'], []).append(t)
    for p in core.PAIRS:
        base_by.setdefault(p, [])
        cand_by.setdefault(p, [])
    return {'gate': gate, 'data': data, 'baseline': baseline,
            'candidate': candidate, 'base_by_pair': base_by,
            'cand_by_pair': cand_by}


def test_preregistration_hash_locked():
    sha = core.sha256_file(ROOT / core.PRE_REG_REL)
    assert sha == EXPECTED_PREREG_SHA
    rec = json.loads((ROOT / core.COMMIT_REL).read_text())
    assert rec['pre_registration_sha256'] == sha
    assert rec['pre_registration_commit']


def test_manifest_identities_and_spec():
    m = json.loads(MANIFEST.read_text())
    assert m['ok'] is True and m['failures'] == []
    assert m['manifest_sha256'] == EXPECTED_MANIFEST_FIELD_SHA
    assert core.sha256_file(MANIFEST) == (
        '2a9e6b86275d8df20a53f8f555fdcbf5dbf0a80eb4137487e6093c8a2727a020')
    assert list(m['pairs'].keys()) == core.PAIRS
    assert m['totals']['pairs_ok'] == m['totals']['pairs_requested'] == 8
    assert m['totals']['context_ok'] == m['totals']['context_requested'] == 1
    spec = json.loads((ROOT / core.SPEC_REL).read_text())
    assert spec['tasks']['T3']['pairs'] == core.PAIRS
    assert spec['tasks']['T3']['cutoff_utc'] == core.CUTOFF_UTC


def test_data_quality_gate_fresh(fresh):
    g = fresh['gate']
    assert g['data_quality_ok'] is True
    assert g['errors'] == []
    assert g['pairs_ok'] == 8 and g['pairs_requested'] == 8
    assert g['context_ok'] == 1 and g['context_requested'] == 1
    for p in core.PAIRS:
        r = g['pairs'][p]
        assert r['errors'] == []
        for v in (r['validation_1h'], r['validation_4h']):
            assert v['ok'] is True
            for k in ('missing_bars', 'duplicates', 'misaligned',
                      'ohlc_violations', 'nan_rows', 'nonpositive_prices'):
                assert v[k] == 0
        fv = r['funding_validation']
        assert fv['ok'] is True
        for k in ('missing_8h_grid', 'misaligned', 'nonfinite', 'duplicates'):
            assert fv[k] == 0
        rs = r['resample']
        assert rs['complete_buckets_ok'] is True
        assert rs['complete_bucket_mismatches'] == 0
        # listing-edge incomplete bucket(s) are leading only and dropped by
        # the frozen complete-bucket resampler before the 210-bar warm-up
        assert rs['nonleading_incomplete_buckets'] == []
        assert rs['incomplete_buckets_1h_count'] <= 1
    assert g['context_only']['validation_4h']['ok'] is True
    assert g['context_only']['errors'] == []


def test_synthetic_known_cases():
    res = core.synthetic_known_cases()
    assert res['all_ok'] is True
    for k, v in res.items():
        if k != 'all_ok':
            assert v is True, k


def test_leg_accounting_closed_form():
    funding = [(1000, 0.001), (2000, 0.001), (3000, 0.002), (4000, 0.5)]
    acc = core.leg_accounting('LONG', 100.0, 10.0, 110.0, 90.0,
                              1000, 2000, 3000, funding, fee=core.FEE)
    exp_fee = core.FEE * (100 + 0.5 * 110 + 0.5 * 90) / 10
    exp_f1 = 100 * 0.001 / 10
    exp_f2 = 100 * (0.001 + 0.002) / 10
    exp_fund = 0.5 * exp_f1 + 0.5 * exp_f2
    assert abs(acc['r_gross'] - 0.0) < 1e-12
    assert abs(acc['fee_r'] - exp_fee) < 1e-12
    assert abs(acc['funding_r'] - exp_fund) < 1e-12
    assert abs(acc['r'] - (-exp_fee - exp_fund)) < 1e-12
    assert abs(acc['leg1_r'] + acc['leg2_r'] - acc['r']) < 1e-12
    # baseline equivalence when px1=px2 and t1=t2
    b = core.leg_accounting('SHORT', 100.0, 10.0, 90.0, 90.0,
                            1000, 3000, 3000, funding, fee=core.FEE)
    exp_gross = -1 * (90 - 100) / 10
    exp_fee_b = core.FEE * (100 + 90) / 10
    exp_fund_b = -1 * 100 * (0.001 + 0.002) / 10
    assert abs(b['r_gross'] - exp_gross) < 1e-12
    assert abs(b['fee_r'] - exp_fee_b) < 1e-12
    assert abs(b['funding_r'] - exp_fund_b) < 1e-12


def test_funding_causality(fresh):
    res = ck.funding_causality_check(fresh['data'], fresh['candidate'][:50])
    assert res['ok'] is True
    assert res['synthetic_ok'] is True
    assert res['actual_max_abs_funding_diff_after_exit_perturbation'] < 1e-12
    assert res['actual_entry_rate_unchanged'] is True


def test_future_return_ic_zero():
    res = ck.future_return_ic_check()
    assert res['ok'] is True
    assert res['max_abs_ic'] <= 0.05


def test_baseline_parity_frozen(fresh):
    par = core.baseline_parity(fresh['data'], fresh['base_by_pair'])
    assert par['parity_all_ok'] is True
    for p, v in par['pairs'].items():
        assert v['ok'] is True
        assert v['missing_in_harness'] == 0
        assert v['extra_in_harness'] == 0
        assert v['value_diffs'] == 0
        assert v['max_abs_diff'] == 0.0
        assert v['frozen_n'] == v['harness_n'] == v['matched']


def test_identical_entries_and_next_open(fresh):
    ident = ck.identical_entries_check(fresh['baseline'], fresh['candidate'])
    assert ident['ok'] is True
    assert ident['matched_keys'] == len(fresh['baseline']) == len(fresh['candidate'])
    for arm in ('candidate', 'baseline'):
        rows = fresh['candidate'] if arm == 'candidate' else fresh['baseline']
        nxt = ck.next_open_entry_check(rows)
        assert nxt['all_next_open'] is True and nxt['bad'] == 0 and nxt['n'] > 0
    # residual exit bar/reason is identical to the frozen baseline for every trade
    bmap = {(t['pair'], t['side'], t['entry_ms']): t for t in fresh['baseline']}
    for c in fresh['candidate']:
        b = bmap[(c['pair'], c['side'], c['entry_ms'])]
        assert c['exit_available_dt'] == b['exit_available_dt']
        assert c['reason'] == b['reason']
        assert abs(c['risk0'] - b['risk0']) < 1e-12
        assert abs(c['px2'] - b['px2']) < 1e-12


def test_hold_funding_complete(fresh):
    fbp = {p: fresh['data']['pairs'][p]['funding_list'] for p in core.PAIRS}
    missing, details = core.hold_missing_settlements(fresh['candidate'], fbp)
    assert missing == 0, details[:5]
    assert core.entry_funding_missing(fresh['candidate']) == 0
    assert core.entry_funding_missing(fresh['baseline']) == 0


def test_truncation_parity(fresh):
    res = ck.truncation_parity(
        fresh['data'], fresh['base_by_pair'], fresh['cand_by_pair'],
        fractions=(0.7, 0.8, 0.9), pairs=[core.PAIRS[0]])
    assert res['all_ok'] is True
    assert res['n_checks'] == 3
    for c in res['checks']:
        for arm, a in c['arms'].items():
            assert a['ok'] is True, (c['pair'], c['fraction'], arm, a)
            assert a['missing'] == 0 and a['value_diffs'] == 0
            assert a['extra_nonboundary'] == 0
            assert a['max_abs_diff'] < 1e-9


def test_future_bar_perturbation(fresh):
    res = ck.future_bar_perturbation(
        fresh['data'], fresh['base_by_pair'], fresh['cand_by_pair'],
        frac=0.7, pairs=[core.PAIRS[0]])
    assert res['all_ok'] is True
    c = res['checks'][0]
    assert c['features_identical'] is True
    assert c['features_nan_mismatch'] == 0
    for arm in ('baseline', 'candidate'):
        assert c['arms'][arm]['ok'] is True
        assert c['arms'][arm]['value_diffs'] == 0
        assert c['arms'][arm]['compared_trades_exit_bar_le_k'] > 0


def test_result_json_contract_and_reproduction():
    rp = T3_DIR / 'result.json'
    assert rp.exists(), 'result.json missing (run the fixed experiment first)'
    doc = json.loads(rp.read_text())
    assert doc['trial_id'] == 'V24-T3'
    assert doc['pre_registration_sha256'] == EXPECTED_PREREG_SHA
    manifest = json.loads(MANIFEST.read_text())
    assert doc['fresh_manifest_sha256'] == manifest['manifest_sha256']
    assert doc['verdict'] in ('PASS', 'REJECT')
    assert doc['reproduction_command']
    assert doc['command'] == doc['reproduction_command']
    assert list(doc['gates'].keys()) == GATE_NAMES
    for name, g in doc['gates'].items():
        assert isinstance(g, dict) and isinstance(g.get('passed'), bool), name
        assert 'value' in g
    all_pass = all(g['passed'] for g in doc['gates'].values())
    assert (doc['verdict'] == 'PASS') == all_pass
    assert (doc['decision'] == 'PASSED_DEV') == all_pass
    for arm in ('candidate', 'baseline'):
        assert arm in doc['metrics']
        for key in ('overall', 'by_side', 'by_year', 'halves', 'by_regime'):
            assert key in doc['metrics'][arm]
    # gate thresholds must be exactly the pre-registered ones (not weakened)
    assert doc['gates']['profit_factor']['value']['threshold'] == 1.10
    assert doc['gates']['cost_stress']['value']['rule'].find('2x and 3x') >= 0
    assert doc['gates']['adequacy']['value']['n_candidate'] >= 40
    assert doc['gates']['adequacy']['value']['n_baseline'] >= 40
    assert doc['multiple_testing']['n_trials'] == 106
    # independent recomputation from committed per-trade CSVs
    for arm, fname in (('baseline', 'TRADES_BASELINE_T3.csv.gz'),
                       ('candidate', 'TRADES_CANDIDATE_T3.csv.gz')):
        path = T3_DIR / fname
        assert path.exists(), fname
        back = pd.read_csv(path).to_dict('records')
        m = st.arm_metrics(back)
        for k in ('n', 'expectancy_r', 'profit_factor', 'total_r',
                  'max_drawdown_r', 'win_pct'):
            a = doc['metrics'][arm]['overall'][k]
            b = m[k]
            assert abs(float(a) - float(b)) <= 1e-9, (arm, k, a, b)
