"""V22 P1 reusable infrastructure tests: data-quality gate, statistics,
portfolio/risk tools, refresh and observability checks."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import data_quality_gate as dq  # noqa: E402
from tools import statistical_validation as sv  # noqa: E402
from tools import portfolio_bootstrap as pb  # noqa: E402
from tools import edge_monitor as em  # noqa: E402
from tools import v22_forward_refresh as fr  # noqa: E402
from tools import v22_observability_check as obs  # noqa: E402


def _frame(ts):
    return pd.DataFrame({
        'ts': ts,
        'open': [100.0] * len(ts),
        'high': [101.0] * len(ts),
        'low': [99.0] * len(ts),
        'close': [100.5] * len(ts),
        'volume': [10.0] * len(ts),
    })


def test_data_quality_gate_accepts_clean_and_rejects_defects():
    good = _frame([0, 60_000, 120_000])
    v = dq.validate_ohlcv(good, 60_000)
    assert v['ok'] is True and v['rows'] == 3 and v['missing_bars'] == 0
    gap = _frame([0, 120_000])
    assert dq.validate_ohlcv(gap, 60_000)['missing_bars'] == 1
    dup = _frame([0, 60_000, 60_000])
    assert dq.validate_ohlcv(dup, 60_000)['duplicates'] == 1
    bad = good.copy()
    bad.loc[0, 'high'] = 50.0
    assert dq.validate_ohlcv(bad, 60_000)['ohlc_violations'] == 1
    mis = _frame([0, 60_001])
    assert dq.validate_ohlcv(mis, 60_000)['misaligned'] == 1
    nan = good.copy()
    nan.loc[1, 'close'] = np.nan
    assert dq.validate_ohlcv(nan, 60_000)['nan_rows'] == 1


def test_funding_validation_allows_small_exchange_jitter_only(tmp_path):
    p = tmp_path / 'funding.json'
    p.write_text(json.dumps({'0': 0.0001, '28800003': 0.0002,
                             '57600000': 0.0003}))
    assert dq.validate_funding_json(p)['ok'] is True
    p.write_text(json.dumps({'0': 0.0001, '28830000': 0.0002}))
    out = dq.validate_funding_json(p)
    assert out['ok'] is False and out['misaligned'] == 1


def test_cross_venue_and_funding_reconcile():
    b = _frame([0, 60_000])
    g = _frame([0, 60_000])
    g.loc[1, 'close'] = 99.5
    dev = dq.cross_venue_deviation(b, g, max_abs_bp=10)
    assert dev['overlap_bars'] == 2 and dev['exceeds_threshold'] is True
    ok = dq.reconcile_funding(-0.123456, -0.12345, tol=1e-4)
    assert ok['ok'] is True and ok['abs_diff'] < 1e-4
    bad = dq.reconcile_funding(-0.123, -0.12, tol=1e-4)
    assert bad['ok'] is False


def test_manifest_gate_hashes_and_missing_required(tmp_path):
    df = _frame([0, 60_000, 120_000])
    f1 = tmp_path / 'b_1m.csv'
    df.to_csv(f1, index=False)
    f4 = tmp_path / 'b_4h.csv'
    _frame([0]).to_csv(f4, index=False)
    fund = tmp_path / 'funding.json'
    fund.write_text(json.dumps({'0': 0.0001}))
    man = {
        'pairs': {'BTC/USDT:USDT': {'files': {
            'binance_1m': {'path': str(f1), 'sha256': dq.sha256_file(f1)},
            'binance_4h': {'path': str(f4), 'sha256': dq.sha256_file(f4)},
            'binance_funding': {'path': str(fund),
                                'sha256': dq.sha256_file(fund)},
        }}}
    }
    mp = tmp_path / 'manifest.json'
    mp.write_text(json.dumps(man))
    out = dq.check_manifest(mp)
    assert out['ok'] is True and out['totals']['hash_mismatches'] == 0
    f1.write_text(f1.read_text() + ' ')
    out2 = dq.check_manifest(mp)
    assert out2['ok'] is False and out2['totals']['hash_mismatches'] == 1
    f1.unlink()
    out3 = dq.check_manifest(mp)
    assert out3['ok'] is False and out3['totals']['files_missing'] == 1


def test_statistical_validation_standard_fields_and_cost_stress():
    r = [1.0, -1.0, 2.0, -1.0, 0.5, -0.2]
    out = sv.summarize_r(r, dates=['2026-01-01', '2026-01-02', '2026-02-01',
                                   '2026-02-02', '2026-02-03', '2026-02-04'],
                         sides=['LONG', 'SHORT', 'LONG', 'SHORT', 'LONG',
                                'SHORT'], cost_r=0.1)
    for field in ('n', 'win_pct', 'expectancy_r', 'profit_factor', 'total_r',
                  'max_drawdown_r', 'max_consecutive_losses', 'monthly',
                  'long_short', 'cost_stress'):
        assert field in out
    assert out['cost_stress']['3x']['total_r'] < out['cost_stress']['1x']['total_r']


def test_bh_fdr_dsr_and_pbo():
    bh = sv.benjamini_hochberg([0.001, 0.04, 0.2, 0.8], q=0.10)
    assert bh['k'] == 2 and bh['rejected'] == [True, True, False, False]
    assert all(0 <= p <= 1 for p in bh['adjusted_pvalues'])
    rng = np.random.default_rng(7)
    ret = rng.normal(0.05, 0.2, 200)
    dsr = sv.deflated_sharpe_ratio(ret, n_trials=20, trial_sr_variance=0.01)
    assert 0.0 <= dsr['dsr'] <= 1.0
    assert dsr['expected_max_sr'] > 0
    # CSCV: pure noise trials should not show a consistently strong IS->OOS rank
    mat = rng.normal(0.0, 1.0, size=(80, 6))
    pbo = sv.probability_of_backtest_overfitting(mat, n_splits=8)
    assert pbo['splits'] == 70 and 0.0 <= pbo['pbo'] <= 1.0


def test_portfolio_risk_tools_are_reusable_and_testable():
    rng = np.random.default_rng(11)
    r = rng.normal(0.1, 1.0, 200)
    assert pb.optimal_block_length(r)['stationary'] >= 1
    stats = pb.compound_stats(np.array([-1.0, 0.5, 0.2]), 0.01, 100, 1.0, 0.10)
    assert stats['prob_dd_ge_limit'] >= 0
    assert em.sprt_normal(rng.normal(-0.5, 1.5, 300), 0.2, 0.0, 1.5)['alerts']
    trades = pd.DataFrame([
        {'family': 't', 'strategy': 't', 'pair': 'BTC/USDT:USDT',
         'entry_dt': pd.Timestamp('2026-01-01', tz='UTC'),
         'exit_dt': pd.Timestamp('2026-01-01 04:00', tz='UTC'), 'r': 1.0},
        {'family': 't', 'strategy': 't', 'pair': 'BTC/USDT:USDT',
         'entry_dt': pd.Timestamp('2026-01-02', tz='UTC'),
         'exit_dt': pd.Timestamp('2026-01-02 04:00', tz='UTC'), 'r': -1.0},
    ])
    assert pb.book_metrics(trades)['n'] == 2
    assert pb.daily_r(trades).sum() == pytest.approx(0.0)


def test_forward_refresh_builds_snapshot_without_mutating_sources(tmp_path):
    d = tmp_path / 'book'
    d.mkdir()
    (d / 'state.json').write_text(json.dumps({
        'equity': 1000.0, 'cash': 1000.0, 'positions': [], 'closed': [],
        'equity_history': [], 'processed': [1, 2, 3], 'cycles': 1}))
    (d / 'health.json').write_text(json.dumps({'status': 'ok'}))
    (d / 'events.jsonl').write_text(json.dumps({'kind': 'open'}) + '\n')
    snap, missing = fr.build_snapshot({'test_book': str(d)})
    assert not missing
    obj = snap['test_book']
    assert obj['processed_type'] == 'list' and obj['processed_len'] == 3
    assert 'equity_history' in obj and obj['closed'] == []
    assert json.loads((d / 'state.json').read_text())['processed'] == [1, 2, 3]


def test_observability_flags_missing_parity_and_clean_passes(tmp_path, monkeypatch):
    snap = {'book': {
        'health': {'status': 'ok', 'funding_unresolved': 0},
        'state': {'equity': 1000.0, 'positions': []},
        'closed': [{'id': 't1', 'pair': 'BTC/USDT:USDT', 'exit_ms': 120_000}],
    }}
    parity = {'c2': {'book': [{
        'id': 't1', 'indicator_match': {'adx': True},
        'signal_side_match': True, 'signal_dist_matches_live_risk0': True,
        'gate_allows_at_entry': True,
        'frozen_sim_live_entry': {'reason_match': True, 'exit_ms_match': True},
    }]}, 'c2_filtered_events': {}, 'vol': []}
    replay = {'trades': [{'id': 't1', 'book': 'c2_original',
                          'ambiguous_1m_bars': 0}]}
    manifest = {'pairs': {'BTC/USDT:USDT': {'files': {
        'binance_1m': {'last_ms': 120_000, 'missing_bars': 0},
        'binance_4h': {'last_ms': 120_000, 'missing_bars': 0},
    }}}}
    sp, pp, rp, mp = (tmp_path / n for n in ('s.json', 'p.json', 'r.json', 'm.json'))
    sp.write_text(json.dumps(snap)); pp.write_text(json.dumps(parity))
    rp.write_text(json.dumps(replay)); mp.write_text(json.dumps(manifest))
    monkeypatch.setattr(obs, '_staging_info', lambda: {
        'use_testnet': True, 'evidence_class': 'staging_ops_testnet_only',
        'mark_status': 'not_applicable'})
    monkeypatch.setattr(obs, '_active', lambda unit: 'active')
    out = obs.check(sp, pp, rp, mp)
    assert out['ok'] is True and out['critical'] == []
    assert out['books']['book']['parity_covered'] == 1
    snap['book']['closed'].append({'id': 't2', 'pair': 'BTC/USDT:USDT',
                                   'exit_ms': 120_000})
    sp.write_text(json.dumps(snap))
    out2 = obs.check(sp, pp, rp, mp)
    assert out2['ok'] is True
    assert out2['warnings']
    assert 't2' in out2['books']['book']['missing_parity']
