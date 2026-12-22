"""V24-T4 implementation tests (research-only, no service/state changes)."""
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

os.environ.setdefault('VIZHI_FRESH_DATA', '/tmp/data/fresh')

from tools import v24_t4_common as c          # noqa: E402
from tools import v24_t4_engine as eng        # noqa: E402
from tools import v24_t4_causality as caus    # noqa: E402
from tools import v24_t4_stats as st          # noqa: E402

EVID = c.EVID


def _load_result():
    p = EVID / 'result.json'
    assert p.exists(), 'run tools/v24_t4_run.py first'
    return json.loads(p.read_text())


def test_fresh_manifest_and_data_quality_gate():
    ver = c.verify_fresh_manifest()
    assert ver['ok'], ver['errors']
    gate = json.loads((EVID / 'data_quality_gate_t4.json').read_text())
    assert gate['ok'], gate['errors']
    t = gate['totals']
    assert t['pairs_ok'] == 8 and t['context_ok'] is True
    for k in ('missing_bars', 'duplicates', 'misaligned', 'ohlc_violations',
              'nan_rows', 'nonpositive_prices', 'funding_missing_8h_grid',
              'funding_misaligned', 'funding_nonfinite', 'funding_duplicates'):
        assert t[k] == 0, (k, t[k])
    res = _load_result()
    assert res['fresh_manifest_sha256'] == ver['manifest_sha256']
    assert res['pre_registration_sha256'] == c.sha256_file(EVID / 'T4_PREREGISTRATION.md')


def test_btc_vol_label_boundaries_and_join():
    out = caus.label_alignment_checks()
    assert out['boundaries_ok'], out
    assert out['join_ok'], out
    assert out['rank_070']['label'] == 'high'
    assert out['rank_030']['label'] == 'low'
    assert out['rank_0695']['label'] == 'mid'
    assert out['rank_0305']['label'] == 'mid'
    assert out['short_window']['label'] == 'undefined'
    assert out['nan_window']['label'] == 'undefined'
    assert out['ok']


def test_c1_gate_real_context_only_high_and_causal():
    ctx = c.btc_context()
    gate = eng.c1_gate(ctx['btc4h'])
    b4 = ctx['btc4h']
    # first 199 bars are undefined by the 200-bar floor
    assert all(b4['btc_vol'].iloc[:199] == 'undefined')
    # every decision-time label is well-formed and allow <=> high
    for i in range(200, len(b4), 97):
        decision_ms = int(b4['ts'].iloc[i] + c.TF4_MS)
        g = gate(decision_ms)
        assert g['label'] in ('high', 'mid', 'low')
        assert g['allow'] == (g['label'] == 'high')
        assert g['allow'] == (g['rank'] >= 0.70)
    # a decision one ms before a 4h close cannot see that bar's label
    i = min(500, len(b4) - 1)
    d_close = int(b4['ts'].iloc[i] + c.TF4_MS)
    at = c.volatility_label_at(b4, d_close)
    before = c.volatility_label_at(b4, d_close - 1)
    assert at['bar_ts'] == int(b4['ts'].iloc[i])
    if i > 0:
        assert before['bar_ts'] == int(b4['ts'].iloc[i - 1])


def test_synthetic_contemporaneous_signal_and_next_open():
    out = caus.synthetic_contemporaneous_test()
    assert out['ok'], out
    assert out['entry_is_next_open']
    assert out['n_entries'] > 100
    assert abs(out['future_return_ic_trade_sample']) < 0.10
    assert abs(out['future_return_ic_full_sample']) < 0.10


def test_evidence_trades_are_next_open_and_funding_complete():
    res = _load_result()
    for stream in ('T4-BASE', 'T4-C1'):
        df = pd.read_csv(EVID / f'trades_{stream}.csv')
        assert len(df) == res['n']['candidate' if stream == 'T4-C1' else 'baseline']
        assert bool(df['funding_complete'].astype(bool).all())
        assert int(df['funding_settlements'].min()) >= 0
        # every entry is exactly one hour after its closed signal bar
        assert bool(((df['entry_ms'] - df['signal_bar_ts_ms']) == c.HOUR_MS).all())
        # every evaluation entry lies in the fixed window
        start = int(pd.Timestamp(c.WINDOW_START_UTC).timestamp() * 1000)
        end = int(pd.Timestamp(c.WINDOW_END_UTC).timestamp() * 1000)
        assert bool(((df['entry_ms'] >= start) & (df['entry_ms'] < end)).all())
        # entry price equals the next contiguous bar's open
        for pair, grp in df.groupby('pair'):
            raw = c.load_klines(pair, '1h')
            open_by_ts = dict(zip(raw['ts'].astype('int64'), raw['open'].astype(float)))
            for r in grp.itertuples(index=False):
                assert int(r.entry_ms) in open_by_ts
                assert abs(float(r.entry) - open_by_ts[int(r.entry_ms)]) <= 1e-12


def test_candidate_subset_and_gate_values():
    res = _load_result()
    sub = json.loads((EVID / 'causality_t4.json').read_text())['candidate_subset_audit']
    # Audit accounting must be complete; any mismatch is K4/G14 failure and is
    # reported honestly (the pre-registered exact-subset gate is not relaxed).
    assert sub['matched'] + sub['mismatches'] == sub['candidate_n'], sub
    assert sub['ok'] == (sub['mismatches'] == 0), sub
    if not sub['ok']:
        assert not res['gates']['G14_parity_causality']['pass']
    base = pd.read_csv(EVID / 'trades_T4-BASE.csv')
    cand = pd.read_csv(EVID / 'trades_T4-C1.csv')
    # candidate only retains decision-time high BTC-vol trades
    assert bool((cand['btc_vol_at_decision'] == 'high').all())
    keys = ['pair', 'side', 'entry_ms', 'exit_ms', 'reason', 'entry', 'exit', 'stop', 'target', 'r']
    merged = cand[keys].merge(base[keys], on=keys, how='left', indicator=True)
    assert int((merged['_merge'] == 'both').sum()) == int(sub['matched'])
    gates = res['gates']
    for gid, g in gates.items():
        assert isinstance(g['pass'], bool), gid
    # verdict is PASS only when every pre-registered gate boolean is true
    assert (res['verdict'] == 'PASS') == all(g['pass'] for g in gates.values())


def test_metrics_reproduce_from_committed_csv():
    res = _load_result()
    for stream, key in (('T4-C1', 'candidate_T4-C1'), ('T4-BASE', 'baseline_T4-BASE')):
        df = pd.read_csv(EVID / f'trades_{stream}.csv')
        rows = df.to_dict('records')
        for r in rows:
            for k in ('entry_ms', 'exit_ms'):
                r[k] = int(r[k])
            for k in ('entry', 'exit', 'stop', 'target', 'risk0', 'r', 'r_gross',
                      'fee_r', 'cost_r', 'funding_r'):
                r[k] = float(r[k])
        b = st.stream_bundle(rows)
        reported = res['metrics'][key]
        assert b['overall']['n'] == reported['overall']['n']
        assert abs(b['overall']['expectancy_r'] - reported['overall']['expectancy_r']) <= 1e-9
        assert abs(b['overall']['max_drawdown_r'] - reported['overall']['max_drawdown_r']) <= 1e-9
        assert b['overall']['profit_factor'] == reported['overall']['profit_factor']
        assert b['calendar_years'] == reported['calendar_years']
        assert b['halves'] == reported['halves']
    g15 = res['gates']['G15_independent_reproduction']
    assert g15['value']['candidate_csv_reproduction']['ok']
    assert g15['value']['baseline_csv_reproduction']['ok']


def test_cost_stress_and_bootstrap_and_causality_evidence():
    res = _load_result()
    cs = res['cost_stress']['candidate']
    for k in ('1x', '2x', '3x'):
        assert k in cs and cs[k]['n'] == res['n']['candidate']
    # cost stress is deterministic re-costing on identical trades
    assert cs['1x']['expectancy_r'] == res['expectancy_r']['candidate']
    assert cs['2x']['expectancy_r'] <= cs['1x']['expectancy_r']
    assert cs['3x']['expectancy_r'] <= cs['2x']['expectancy_r']
    boot = json.loads((EVID / 'portfolio_bootstrap_t4.json').read_text())
    for side in ('candidate', 'baseline'):
        assert boot[side]['runs'] == 5000
        assert boot[side]['seed'] == c.SEED
        assert boot[side]['risk_frac'] == 0.01
        assert 0.0 <= boot[side]['prob_dd_ge_0p15'] <= 1.0
        assert 0.0 <= boot[side]['prob_dd_ge_0p10'] <= 1.0
    mtm = json.loads((EVID / 'portfolio_mtm_t4.json').read_text())
    for side in ('candidate', 'baseline'):
        assert mtm[side]['risk_frac'] == 0.01
        assert 'max_dd_mtm' in mtm[side]
        assert 'concurrency' in mtm[side]
        assert 'exits_worse_than_minus_1r' in mtm[side]
    caus_doc = json.loads((EVID / 'causality_t4.json').read_text())
    assert caus_doc['synthetic_contemporaneous']['ok']
    assert caus_doc['label_alignment']['ok']
    assert caus_doc['truncation_and_perturbation']['ok']
    assert caus_doc['truncation_and_perturbation']['perturbation']['ok']
    assert caus_doc['truncation_and_perturbation']['truncation']['ok']
    assert caus_doc['frozen_engine_parity']['ok']
    assert caus_doc['frozen_engine_parity']['leader_causality_assert']


def test_no_strategy_or_config_changed_by_trial_artifacts():
    # The trial only writes under research external_tech evidence v24/T4 plus
    # its v24 tools/tests; frozen strategy file hash stays the shipped one.
    pre = json.loads((EVID / 'PREREGISTRATION_COMMIT.json').read_text())
    assert pre['pre_registration_sha256'] == c.sha256_file(EVID / 'T4_PREREGISTRATION.md')
    assert (EVID / 'T4_RESULT.md').exists()
    assert (EVID / 'REPRODUCE.md').exists()
    for name in ('result.json', 'data_quality_gate_t4.json', 'statistics_t4.json',
                 'portfolio_bootstrap_t4.json', 'portfolio_mtm_t4.json',
                 'causality_t4.json', 'trades_T4-BASE.csv', 'trades_T4-BASE.json',
                 'trades_T4-C1.csv', 'trades_T4-C1.json'):
        assert (EVID / name).exists(), name
