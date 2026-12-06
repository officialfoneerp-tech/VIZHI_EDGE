"""Statistics and no-look-ahead tests for the crypto feature research tools."""
import numpy as np
import pandas as pd
import pytest

from tools import crypto_features as cf
from tools import trade_conditioning as tc


def test_spearman_extremes():
    x = np.arange(50.0)
    assert cf.spearman(x, x)[0] == pytest.approx(1.0)
    assert cf.spearman(x, -x)[0] == pytest.approx(-1.0)
    rng = np.random.default_rng(0)
    ic, n = cf.spearman(rng.normal(size=500), rng.normal(size=500))
    assert abs(ic) < 0.12 and n == 500


def test_bh_fdr_known_example_and_bounds():
    # Benjamini-Hochberg (1995) worked example ordering.
    p = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205,
                  0.212, 0.216, 0.222, 0.251, 0.269, 0.275, 0.34])
    q = cf.bh_fdr(p)
    assert np.all(q >= p)
    assert np.all(q <= 1.0)
    # definition check: q_k = min_{j>=k} p_(j) * m / j
    assert q[0] == pytest.approx(0.001 * 15)
    assert q[1] == pytest.approx(0.008 * 15 / 2)
    assert np.all(np.diff(q) >= -1e-12)


def test_stationary_index_has_requested_mean_block_and_bounds():
    rng = np.random.default_rng(3)
    idx = cf.stationary_idx(500, 10.0, rng)
    assert idx.shape == (500,)
    assert idx.min() >= 0 and idx.max() < 500
    runs = np.array([cf.stationary_idx(500, 10.0, rng) for _ in range(200)])
    jumps = (np.diff(runs, axis=1) != 1).sum(axis=1) + 1
    assert 500 / jumps.mean() == pytest.approx(10.0, rel=0.12)


def test_pooled_ic_detects_relation_and_rejects_noise():
    rng = np.random.default_rng(5)
    n = 600
    good = pd.DataFrame({'x': rng.normal(size=n)})
    good['y'] = 0.5 * good['x'] + rng.normal(size=n) * 0.5
    noise = pd.DataFrame({'x': rng.normal(size=n)})
    noise['y'] = rng.normal(size=n)
    ic_good = cf.pooled_ic([good], 'x', 'y', block=1, runs=200)['ic']
    ic_noise = cf.pooled_ic([noise], 'x', 'y', block=1, runs=200)['ic']
    assert ic_good > 0.5
    assert abs(ic_noise) < 0.15


def _synthetic_market(n=400, seed=1):
    rng = np.random.default_rng(seed)
    ret = rng.normal(0, 0.01, n)
    close = 100 * np.cumprod(1 + ret)
    opens = np.concatenate([[100.0], close[:-1]])
    ts = pd.date_range('2026-09-01', periods=n, freq='1h', tz='UTC')
    candles = pd.DataFrame({'ts': (ts.astype('int64') // 10**6),
                            'open': opens, 'high': close * 1.002,
                            'low': close * 0.998, 'close': close,
                            'volume': 1.0})
    candles['open_dt'] = ts
    # metrics: every 5 min a row whose taker ratio encodes THIS bar's return
    rows = []
    ratio = np.clip(1 + 200 * ret, 0.2, 5.0)     # contemporaneous by design
    for i in range(n):
        for m in range(12):
            t = ts[i] + pd.Timedelta(minutes=5 * m)
            rows.append({'create_time': t.strftime('%Y-%m-%d %H:%M:%S'),
                         'symbol': 'XUSDT',
                         'sum_open_interest': 1000.0 + i,
                         'sum_open_interest_value': 1e6 + i,
                         'count_toptrader_long_short_ratio': 1.0,
                         'sum_toptrader_long_short_ratio': 1.0,
                         'count_long_short_ratio': 1.0,
                         'sum_taker_long_short_vol_ratio': ratio[i]})
    metrics = pd.DataFrame(rows)
    metrics['dt'] = pd.to_datetime(metrics['create_time'], utc=True)
    return candles, metrics, pd.DataFrame()


def test_build_frame_is_causal(monkeypatch):
    candles, metrics, funding = _synthetic_market()
    monkeypatch.setattr(cf, 'load_candles', lambda p, b=3000: candles.copy())
    monkeypatch.setattr(cf, 'load_metrics', lambda p: metrics.copy())
    monkeypatch.setattr(cf, 'load_funding', lambda p: funding.copy())
    d = cf.build_frame('X/USDT:USDT', 400)
    assert len(d) == len(candles)

    # forward return alignment: fwd_1[i] enters at open[i+1], exits open[i+2]
    o = candles['open'].to_numpy()
    i = 100
    assert d['fwd_1'].iloc[i] == pytest.approx(o[i + 2] / o[i + 1] - 1.0)

    # the feature is CONTEMPORANEOUS with bar i's return. If the pipeline
    # leaked the next bar, the IC against the FUTURE return would be large.
    ic, n = cf.spearman(d['imbalance'], d['fwd_1'])
    assert n > 300
    assert abs(ic) < 0.10, f'look-ahead leak: IC={ic}'


def test_trade_conditioning_bucket_stats_and_fdr():
    r = np.array([1.0, -1.0] * 30)
    st = tc.bucket_stats(pd.DataFrame({'r': r}), 'x', 'dummy')
    assert st['n'] == 60 and st['win_rate'] == pytest.approx(0.5)
    assert st['pf'] == pytest.approx(1.0)
    assert st['sufficient'] is True
    q = tc.bh_fdr([0.01, 0.5])
    assert q[0] <= 0.02 and q[1] == pytest.approx(0.5)


def test_trade_conditioning_difference_detects_shift():
    rng = np.random.default_rng(9)
    a = rng.normal(0.8, 1.0, 120)
    b = rng.normal(-0.2, 1.0, 120)
    r = tc.difference_test(a, b, runs=400)
    assert r['diff'] == pytest.approx(1.0, abs=0.3)
    assert r['significant'] is True
    same = tc.difference_test(rng.normal(size=120), rng.normal(size=120), runs=400)
    assert same['significant'] is False
