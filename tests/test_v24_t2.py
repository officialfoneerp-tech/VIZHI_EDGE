"""V24-T2 tests: causality unit checks (i-vi), evidence integrity, costs,
entry timing, manifest/preregistration hashes and data-quality gate.

Run: /home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v24_t2.py
Read-only: no strategy, config, risk, paper state or service is touched.
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), '/home/ubuntu/edge-research-v4',
           '/home/ubuntu/edge-research-v4/tools'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools import v24_t2_data as d24  # noqa: E402
from tools import v24_t2_engine as e24  # noqa: E402
from tools import v24_t2_stats as s24  # noqa: E402
from tools import v24_t2_causality as c24  # noqa: E402

EVID = ROOT / 'research/external_tech/evidence/v24/T2'
STREAMS = ('t2_c2_baseline', 't2_vol_baseline', 't2_c2_candidate',
           't2_vol_candidate')
GATE_NAMES = {
    'data_quality', 'baseline_parity', 'adequacy', 'arm_c2_return',
    'arm_vol_return', 'pooled_return', 'year_stability',
    'chronological_halves', 'regime_context', 'side_metrics',
    'mechanism_short_share_reduced', 'cost_stress', 'ci_positive',
    'multiple_testing', 'pbo_diagnostic', 'portfolio_risk',
    'independent_reproduction',
}


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


# ---- §2.3 causality unit tests (i)-(vi) ----
def test_causality_i_bar_perturbation_invariance():
    res = c24.check_bar_perturbation_invariance()
    assert res['ok'] is True, res
    assert res['c2_signal'] is not None and res['vol_signal'] is not None


def test_causality_ii_funding_perturbation_invariance():
    res = c24.check_funding_perturbation_invariance()
    assert res['ok'] is True, res


def test_causality_iii_median_excludes_current_settlement():
    res = c24.check_median_excludes_current()
    assert res['ok'] is True, res
    assert res['searchsorted_left_slice_ok'] is True
    assert res['median_unchanged_after_perturbing_current'] is True


def test_causality_iv_synthetic_decisions():
    res = c24.check_synthetic_decisions()
    assert res['ok'] is True, res
    assert res['constant_dev_zero_reject_both'] is True
    assert res['seq_1_1_2_short_admitted_long_rejected'] is True
    assert res['mirror_sequence_long_admitted_short_rejected'] is True
    assert res['k_star_lt_90_reject_both'] is True


def test_causality_v_future_return_ic_zero():
    res = c24.check_future_return_ic_zero()
    assert res['ok'] is True, res
    assert abs(res['ic_dev_future_return']) < 0.12
    assert abs(res['ic_gate_indicator_future_return']) < 0.12


def test_causality_vi_next_open_entry_timestamp():
    res = c24.check_next_open_entry_timestamp()
    assert res['ok'] is True, res
    assert res['c2_n'] > 0 and res['vol_n'] > 0


# ---- frozen parity targets (structural, not data-dependent) ----
def test_gate_names_and_cofg_semantics():
    start = c24._base_ts()
    frows = [(start + k * c24.FUNDING_MS, 1.0 if k < 95 else 2.0)
             for k in range(120)]
    gate = e24.Gate(e24.CANDIDATE_GATE, frows)
    # strictly above the trailing median -> SHORT only
    D = start + 95 * c24.FUNDING_MS
    assert gate.decide(-1, D)[0] is True
    assert gate.decide(1, D)[0] is False
    # frozen baseline gate: carry = -side*rate >= +5e-5 inclusive
    gate_b = e24.Gate(e24.BASELINE_GATE, frows)
    assert gate_b.decide(1, start + 0 * c24.FUNDING_MS)[0] is False  # rate 1.0
    rows = [(start, 5e-5)]
    gate_c = e24.Gate(e24.BASELINE_GATE, rows)
    assert gate_c.decide(-1, start)[0] is True   # inclusive boundary
    assert gate_c.decide(1, start)[0] is False


# ---- evidence / result integrity (requires the fixed run to have been run) ----
@pytest.mark.skipif(not (EVID / 'result.json').exists(),
                    reason='fixed experiment has not been run')
def test_result_schema_and_gate_coverage():
    r = json.loads((EVID / 'result.json').read_text())
    assert r['trial_id'] == 'V24-T2'
    assert r['verdict'] in ('PASS', 'REJECT')
    assert set(r['gates']) == GATE_NAMES
    for k, g in r['gates'].items():
        assert isinstance(g['passed'], bool), k
        assert 'value' in g, k
    for key in ('pre_registration_sha256', 'fresh_manifest_sha256',
                'gates', 'metrics', 'n', 'expectancy', 'pf',
                'max_drawdown_R', 'cost_stress', 'dsr_pbo_bh',
                'bootstrap_mtm', 'command'):
        assert key in r, key
    assert r['seed'] == 20261221
    # verdict is PASS only when every pre-registered gate passed
    all_pass = all(g['passed'] for g in r['gates'].values())
    assert r['verdict'] == ('PASS' if all_pass else 'REJECT')
    assert r['gates']['independent_reproduction']['passed'] is True


@pytest.mark.skipif(not (EVID / 'result.json').exists(),
                    reason='fixed experiment has not been run')
def test_prereg_and_manifest_hashes_unchanged():
    commit = json.loads((EVID / 'PREREGISTRATION_COMMIT.json').read_text())
    prereg_sha = _sha256(EVID / 'T2_PREREGISTRATION.md')
    assert prereg_sha == commit['pre_registration_sha256']
    manifest = json.loads((EVID / 'DATA_MANIFEST_T2.json').read_text())
    body = {k: v for k, v in manifest.items() if k != 'manifest_sha256'}
    recomputed = hashlib.sha256(
        json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
    assert recomputed == manifest['manifest_sha256']
    r = json.loads((EVID / 'result.json').read_text())
    assert r['pre_registration_sha256'] == prereg_sha
    assert r['fresh_manifest_sha256'] == manifest['manifest_sha256']


@pytest.mark.skipif(not (EVID / 'trades').exists(),
                    reason='fixed experiment has not been run')
def test_trade_files_cost_convention_and_entry_timing():
    r = json.loads((EVID / 'result.json').read_text())
    n_expected = r['n']
    for stream in STREAMS:
        p = EVID / 'trades' / f'trades_{stream}.csv.gz'
        assert p.exists(), p
        df = pd.read_csv(p)
        assert len(df) > 0
        # costs: 7 bps per side + settled funding; r = gross - fee - funding
        fee = ((df['entry'] + df['exit']) * 0.0007 / df['risk0'])
        assert np.max(np.abs(df['fee_r'] - fee)) < 1e-12
        resid = df['r_gross'] - df['fee_r'] - df['funding_r'] - df['r']
        assert np.max(np.abs(resid)) < 1e-10
        # next-open entry timestamp equals signal bar ts + 4h for every trade
        assert bool((df['entry_ms'] == df['signal_bar_ts'] + d24.TF4_MS).all())
        # no trade has entry strictly before signal close
        assert bool((df['exit_ms'] > df['entry_ms']).all())
    assert (n_expected['baseline']['arm_c2']
            == len(pd.read_csv(EVID / 'trades' / 'trades_t2_c2_baseline.csv.gz')))
    assert (n_expected['candidate']['arm_vol']
            == len(pd.read_csv(EVID / 'trades' / 'trades_t2_vol_candidate.csv.gz')))


@pytest.mark.skipif(not (EVID / 'trades').exists(),
                    reason='fixed experiment has not been run')
def test_headline_metrics_recomputed_from_committed_csv():
    r = json.loads((EVID / 'result.json').read_text())
    loaded = {s: pd.read_csv(EVID / 'trades' / f'trades_{s}.csv.gz'
                             ).to_dict('records') for s in STREAMS}
    pools = {
        'pooled_baseline': loaded['t2_c2_baseline'] + loaded['t2_vol_baseline'],
        'pooled_candidate': loaded['t2_c2_candidate'] + loaded['t2_vol_candidate'],
    }
    checks = {
        'arm_c2_baseline': loaded['t2_c2_baseline'],
        'arm_vol_baseline': loaded['t2_vol_baseline'],
        'arm_c2_candidate': loaded['t2_c2_candidate'],
        'arm_vol_candidate': loaded['t2_vol_candidate'],
        **pools,
    }
    for label, rows in checks.items():
        s = s24.summary(rows)
        side = label.split('_')[-1]
        if label.startswith('pooled'):
            arm = 'pooled'
        else:
            arm = 'arm_c2' if label.startswith('arm_c2') else 'arm_vol'
        key = 'pooled' if arm == 'pooled' else arm
        exp_n = r['n']['baseline'][key] if side == 'baseline' else r['n']['candidate'][key]
        exp = r['expectancy']['baseline'][key] if side == 'baseline' else r['expectancy']['candidate'][key]
        assert s['n'] == exp_n
        assert abs(s['expectancy_r'] - exp) < 1e-8


@pytest.mark.skipif(not Path('/tmp/data/fresh').exists(),
                    reason='/tmp/data/fresh not mounted')
def test_data_quality_gate_on_fresh_mount():
    dq = d24.data_quality_gate(EVID / 'DATA_MANIFEST_T2.json', '/tmp/data/fresh')
    assert dq['ok'] is True, dq['errors']
    assert dq['totals']['pairs_ok'] == 8
    assert dq['totals']['context_ok'] == 1
    for pair in d24.PAIRS:
        assert dq['pairs'][pair]['ok'] is True
        vf = dq['pairs'][pair]['funding_validation']
        assert vf['ok'] is True
        assert vf['misaligned'] == 0 and vf['missing_8h_grid'] == 0
        assert vf['nonfinite'] == 0 and vf['duplicates'] == 0
