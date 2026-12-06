"""Tests for the V4 portfolio bootstrap, edge monitor and meta-label tools."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tools import edge_monitor as em
from tools import meta_label as ml
from tools import portfolio_bootstrap as pb

ROOT = Path(__file__).resolve().parents[1]


def _trade(entry, exit_, r, pair='BTC/USDT:USDT'):
    return {'family': 'test', 'strategy': 'test', 'pair': pair,
            'entry_dt': pd.Timestamp(entry, tz='UTC'),
            'exit_dt': pd.Timestamp(exit_, tz='UTC'), 'r': r}


def test_daily_r_buckets_and_sums():
    t = pd.DataFrame([
        _trade('2026-01-01 00:00', '2026-01-01 02:00', 1.0),
        _trade('2026-01-01 01:00', '2026-01-01 05:00', -1.0),
        _trade('2026-01-02 05:00', '2026-01-02 06:00', 0.5),
    ])
    d = pb.daily_r(t, 24)
    assert d.loc[pd.Timestamp('2026-01-01', tz='UTC')] == pytest.approx(0.0)
    assert d.loc[pd.Timestamp('2026-01-02', tz='UTC')] == pytest.approx(0.5)
    h4 = pb.daily_r(t, 4)
    assert h4.loc[pd.Timestamp('2026-01-01 00:00', tz='UTC')] == pytest.approx(1.0)
    assert h4.loc[pd.Timestamp('2026-01-01 04:00', tz='UTC')] == pytest.approx(-1.0)


def test_concurrency_counts_overlap():
    t = pd.DataFrame([
        _trade('2026-01-01', '2026-01-05', 1.0),
        _trade('2026-01-02', '2026-01-03', 1.0),
        _trade('2026-01-10', '2026-01-11', 1.0),
    ])
    c = pb.concurrency(t)
    assert c['peak_concurrent'] == 2
    assert c['trades_overlapping_another'] >= 1
    assert 0 < c['overlap_fraction'] < 1


def test_compound_stats_zero_and_known_loss():
    zeros = np.zeros(200)
    s = pb.compound_stats(zeros, 0.01, 500, 1.0, 0.10)
    assert s['dd_p95'] == 0.0 and s['ruin'] == 0.0
    # a constant -1 R per bucket at 1 % risk: DD = 1-(0.99)^n
    loss = np.full(50, -1.0)
    s = pb.compound_stats(loss, 0.01, 200, 1.0, 0.10)
    # drawdown is measured from the equity after the first observed bucket
    assert s['dd_p95'] == pytest.approx(1 - 0.99 ** 49, rel=1e-6)


def test_book_metrics_pf_and_drawdown():
    t = pd.DataFrame([_trade('2026-01-01', '2026-01-02', 2.0),
                      _trade('2026-01-03', '2026-01-04', -1.0),
                      _trade('2026-01-05', '2026-01-06', -1.0)])
    m = pb.book_metrics(t)
    assert m['n'] == 3 and m['pf'] == pytest.approx(1.0)
    assert m['maxdd_r'] == pytest.approx(2.0)


def test_sprt_detects_decay_and_not_noise():
    rng = np.random.default_rng(2)
    decay = rng.normal(-0.5, 1.5, 300)
    a = em.sprt_normal(decay, 0.2, 0.0, 1.5)
    assert a['alerts'] and a['alerts'][0]['decision'] == 'DECAY'
    intact = rng.normal(0.2, 1.5, 300)
    b = em.sprt_normal(intact, 0.2, 0.0, 1.5)
    assert not any(x['decision'] == 'DECAY' for x in b['alerts'])


def test_cusum_calibration_and_detection():
    rng = np.random.default_rng(4)
    h = em.calibrate_cusum(0.2, 1.5, 0.0, target_arl=100, reps=60, n=300)
    assert h['h'] >= 5
    x = rng.normal(-0.5, 1.5, 300)
    a = em.cusum(x, 0.2, 0.0, h['h'])['alerts']
    assert a and a[0]['decision'] == 'DECAY'


def test_monitor_requires_positive_baseline():
    r = np.concatenate([np.full(100, -0.1), np.full(100, 0.5)])
    out = em.run_stream(r, 'x', split=0.5)
    assert out['applicable'] is False
    assert 'non-positive' in out['reason']


def test_logistic_fit_separates_known_signal():
    rng = np.random.default_rng(6)
    x = rng.normal(size=(400, 1))
    y = (x[:, 0] + rng.normal(scale=0.3, size=400) > 0).astype(float)
    X = (x - x.mean()) / x.std()
    w = ml.fit_logistic(X, y)
    p = ml.predict(w, np.array([[3.0], [-3.0]]))
    assert p[0] > 0.9 and p[1] < 0.1
    assert w[1] > 0


def test_meta_label_summary():
    s = ml.summary(np.array([2.0, -1.0, -1.0]))
    assert s['pf'] == pytest.approx(1.0) and s['win_pct'] == pytest.approx(100 / 3)


def test_stress_validation_small_stream_does_not_crash(tmp_path):
    d = json.load(open(ROOT / 'docs/recovery/backtest_crypto_20pairs_funding.json'))
    tr = d['strategies']['adaptive']['trades'][:5]
    src = tmp_path / 'tiny.json'
    src.write_text(json.dumps({'strategies': {'adaptive': {'trades': tr}}}))
    out = tmp_path / 'out.json'
    p = subprocess.run([sys.executable, str(ROOT / 'tools/stress_validation.py'),
                        '--trades', str(src), '--strategies', 'adaptive',
                        '--json', str(out)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    saved = json.load(open(out))['strategies']['adaptive']
    assert saved['bootstrap'] is None and 'bootstrap_skipped' in saved


def test_stress_validation_empty_stream_does_not_crash(tmp_path):
    src = tmp_path / 'empty.json'
    src.write_text(json.dumps({'strategies': {'adaptive': {'trades': []}}}))
    out = tmp_path / 'out.json'
    p = subprocess.run([sys.executable, str(ROOT / 'tools/stress_validation.py'),
                        '--trades', str(src), '--strategies', 'adaptive',
                        '--json', str(out)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert json.load(open(out))['strategies']['adaptive']['skipped']
