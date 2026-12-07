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
    # the starting equity is part of the path (defect D1)
    assert s['dd_p95'] == pytest.approx(1 - 0.99 ** 50, rel=1e-6)


def test_starting_equity_counts_in_first_bucket_drawdown():
    # one bucket at -1 R and 1 % risk must produce a 1 % drawdown, not 0 %
    s = pb.compound_stats(np.array([-1.0]), 0.01, 200, 1.0, 0.10)
    assert s['dd_p95'] == pytest.approx(0.01)
    assert s['dd_p50'] == pytest.approx(0.01)


def test_book_metrics_use_realised_exit_order():
    # entered first but closed last: entry order +3,-2,-1 has 3 R drawdown,
    # realised (exit) order -2,+3,-1 has 2 R. The metric must use exit order.
    t = pd.DataFrame([
        _trade('2026-01-01', '2026-01-04', 3.0),
        _trade('2026-01-02', '2026-01-02', -2.0),
        _trade('2026-01-03', '2026-01-05', -1.0),
    ])
    assert pb.book_metrics(t)['maxdd_r'] == pytest.approx(2.0)
    assert pb.book_metrics(t.iloc[::-1])['maxdd_r'] == pytest.approx(2.0)


def test_gold_oil_drops_spot_shorts_and_incomplete_funding():
    d = json.load(open(Path(pb.V4) / 'gold_oil_v4.json'))
    raw = pd.DataFrame(pb._norm(d['trades'], 'gold_oil'))
    clean, q = pb.clean_trades(raw, 'gold_oil')
    assert q['dropped']['spot_short_not_executable'] == 21
    assert q['dropped']['funding_incomplete'] == 26
    assert clean['funding_complete'].all()
    assert not ((clean['pair'].str.contains('PAXG')) & (clean['side'] < 0)).any()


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


# ---- mark-to-market portfolio engine (V5) ---------------------------------

def test_settlement_sessions_counts_exchange_grid():
    from tools import portfolio_mtm as pm
    e = pd.Timestamp('2026-01-01 00:00', tz='UTC')
    assert pm._sessions(e, e + pd.Timedelta(hours=7)) == 0
    assert pm._sessions(e, e + pd.Timedelta(hours=8)) == 1
    assert pm._sessions(e, e + pd.Timedelta(hours=16)) == 2
    assert pm._sessions(e, e + pd.Timedelta(hours=24)) == 3


def test_mtm_compounds_on_entry_equity(tmp_path, monkeypatch):
    """Two winning trades in sequence must compound, and DD counts start."""
    from tools import portfolio_mtm as pm
    cache = tmp_path / 'cache'
    (cache / 'binance').mkdir(parents=True)
    bars = pd.date_range('2026-01-01', periods=72, freq='1h', tz='UTC')
    px = pd.Series(100.0, index=bars)
    px.iloc[10:] = 110.0
    px.iloc[40:] = 120.0
    df = pd.DataFrame({'ts': (bars.view('int64') // 10**6),
                       'open': px, 'high': px, 'low': px, 'close': px,
                       'volume': 1.0})
    import gzip
    with gzip.open(cache / 'binance' / 'BTC_USDT-USDT_1h.csv.gz', 'wt') as f:
        df.to_csv(f, index=False)
    monkeypatch.setattr(pm, 'CACHE', str(cache))
    monkeypatch.setattr(pm, 'BINANCE_DIR', str(cache / 'binance'))
    trades = pd.DataFrame([
        {'pair': 'BTC/USDT:USDT', 'side': 1, 'entry': 100.0, 'risk0': 10.0,
         'entry_dt': bars[5], 'exit_dt': bars[20], 'r': 2.0, 'cost_r': 0.0,
         'funding_r': 0.0},
        {'pair': 'BTC/USDT:USDT', 'side': 1, 'entry': 110.0, 'risk0': 10.0,
         'entry_dt': bars[25], 'exit_dt': bars[50], 'r': 2.0, 'cost_r': 0.0,
         'funding_r': 0.0},
    ])
    out = pm.simulate_book(trades, [0.01, 0.05], max_positions=1)
    l1 = out['levels']['0.0100']
    assert l1['admitted'] == 2
    # 1 % risk, +2 R twice on the equity at entry -> 1.02 ** 2 (compounded)
    assert l1['final_equity'] == pytest.approx(1.02 ** 2, rel=1e-6)
    assert l1['max_dd_mtm'] >= 0.0
    l2 = out['levels']['0.0500']
    assert l2['final_equity'] == pytest.approx(1.10 ** 2, rel=1e-6)
    assert l2['reconciliation_vs_single_path'] == pytest.approx(0.0, abs=1e-9)


# ---- regime-aware Monte Carlo (V5) ---------------------------------------

def test_hmm_recovers_known_regimes():
    from tools import regime_mc as rm
    v = rm.validate(n=3000, seed=5)
    assert v['pass'], v


def test_regime_bootstrap_is_seeded_and_bounded(tmp_path):
    from tools import regime_mc as rm
    rng = np.random.default_rng(1)
    daily = rng.normal(0.02, 0.5, 400)
    params = rm.fit_hmm(daily)
    a = rm.regime_bootstrap(daily, params, 0.01, runs=300, seed=2)
    b = rm.regime_bootstrap(daily, params, 0.01, runs=300, seed=2)
    assert a['dd_p95'] == b['dd_p95']
    assert 0.0 <= a['dd_p95'] <= 1.0
    assert a['prob_dd_ge_limit'] <= 1.0


def test_regime_analyse_reports_levels_and_oos():
    from tools import regime_mc as rm
    rng = np.random.default_rng(12)
    n = 240
    days = pd.date_range('2026-01-01', periods=n, freq='D', tz='UTC')
    trades = pd.DataFrame({
        'pair': 'BTC/USDT:USDT', 'side': 1, 'r': rng.normal(0.05, 0.7, n),
        'entry_dt': days, 'exit_dt': days + pd.Timedelta(hours=1),
        'funding_complete': True})
    out = rm.analyse(trades, [0.001], runs=80)
    assert list(out['levels']) == ['0.0010']
    lv = out['levels']['0.0010']
    assert 0 <= lv['stationary']['prob_dd_ge_limit'] <= 1
    assert 0 <= lv['regime']['prob_dd_ge_limit'] <= 1
    assert list(out['split_check']['oos']) == ['0.0010']
    o = out['split_check']['oos']['0.0010']
    assert 0 <= o['stationary_percentile'] <= 1
    assert 0 <= o['regime_percentile'] <= 1


# ---- V6 MTM reconciliation, oracle, data quality -------------------------

def _cache_bars(tmp_path, monkeypatch, frames, name='BTC_USDT-USDT_1h'):
    from tools import portfolio_mtm as pm
    cache = tmp_path / 'cache'
    (cache / 'binance').mkdir(parents=True, exist_ok=True)
    import gzip
    for fn, df in frames.items():
        with gzip.open(cache / 'binance' / f'{fn}.csv.gz', 'wt') as f:
            df.to_csv(f, index=False)
    monkeypatch.setattr(pm, 'CACHE', str(cache))
    monkeypatch.setattr(pm, 'BINANCE_DIR', str(cache / 'binance'))
    return pm


def _bars_df(bars, px):
    return pd.DataFrame({'ts': (bars.view('int64') // 10**6), 'open': px,
                         'high': px, 'low': px, 'close': px, 'volume': 1.0})


def test_mtm_oracle_decomposes_reconciliation(tmp_path, monkeypatch):
    """Overlapping entries: equity basis differs from cash; identity must hold."""
    from tools import mtm_oracle
    t = pd.date_range('2026-01-01', periods=240, freq='1h', tz='UTC')
    px = pd.Series(np.linspace(100, 180, len(t)), index=t)
    pm = _cache_bars(tmp_path, monkeypatch,
                     {'BTC_USDT-USDT_1h': _bars_df(t, px)})
    trades = pd.DataFrame([
        {'pair': 'BTC/USDT:USDT', 'side': 1, 'entry': 100.0, 'risk0': 10.0,
         'entry_dt': t[5], 'exit_dt': t[80], 'r': 2.0, 'cost_r': 0.01,
         'funding_r': 0.0},
        {'pair': 'BTC/USDT:USDT', 'side': 1, 'entry': 110.0, 'risk0': 10.0,
         'entry_dt': t[10], 'exit_dt': t[60], 'r': 1.0, 'cost_r': 0.01,
         'funding_r': 0.0},
        {'pair': 'BTC/USDT:USDT', 'side': 1, 'entry': 130.0, 'risk0': 10.0,
         'entry_dt': t[90], 'exit_dt': t[120], 'r': -1.0, 'cost_r': 0.01,
         'funding_r': 0.0},
    ])
    out = pm.simulate_book(trades, [0.01], max_positions=0)
    led = out['levels']['0.0100'].pop('_ledger')
    chk = mtm_oracle.check_level(led, out['levels']['0.0100'])
    assert chk['pass'], chk
    assert chk['trades'] == 3
    assert abs(chk['identity_error']) < 1e-9
    assert chk['sizing_rule_error_max'] < 1e-12
    assert abs(chk['decomposition_error']) < 1e-12
    assert chk['basis_effect'] != 0.0            # equity vs cash basis is live


def test_candle_loader_merges_pre2022_and_counts_duplicates(tmp_path, monkeypatch):
    pm = _cache_bars(tmp_path, monkeypatch, {})
    t1 = pd.date_range('2020-01-01', periods=48, freq='1h', tz='UTC')
    t2 = pd.date_range('2020-01-02 23:00', periods=48, freq='1h', tz='UTC')
    frames = {'BTC_USDT-USDT_1h_pre2022': _bars_df(t1, np.linspace(100, 110, 48)),
              'BTC_USDT-USDT_1h': _bars_df(t2, np.linspace(111, 120, 48))}
    for fn, df in frames.items():
        import gzip
        with gzip.open(tmp_path / 'cache' / 'binance' / f'{fn}.csv.gz', 'wt') as f:
            df.to_csv(f, index=False)
    q = {}
    s = pm.load_candles(pm.candle_paths('BTC/USDT:USDT'), q)
    assert q['duplicates_removed'] == 1          # overlapping boundary bar
    assert q['bars'] == 95 and q['files'][0].endswith('pre2022.csv.gz')
    assert s.index.is_monotonic_increasing


def test_stale_prices_block_entries_and_are_counted(tmp_path, monkeypatch):
    t = pd.date_range('2026-01-01', periods=240, freq='1h', tz='UTC')
    keep = [i for i in range(len(t)) if not (50 <= i < 75)]   # 25h hole
    px = pd.Series(100.0, index=t)
    df = _bars_df(t[keep], px.iloc[keep])
    pm = _cache_bars(tmp_path, monkeypatch, {'BTC_USDT-USDT_1h': df})
    trades = pd.DataFrame([
        {'pair': 'BTC/USDT:USDT', 'side': 1, 'entry': 100.0, 'risk0': 10.0,
         'entry_dt': t[55], 'exit_dt': t[100], 'r': 1.0, 'cost_r': 0.0,
         'funding_r': 0.0}])
    out = pm.simulate_book(trades, [0.01], max_stale_hours=6.0)
    lv = out['levels']['0.0100']
    assert lv['admitted'] == 0
    assert lv['skipped']['stale_price'] >= 1


def test_missing_pair_is_reported_not_fatal(tmp_path, monkeypatch):
    t = pd.date_range('2026-01-01', periods=48, freq='1h', tz='UTC')
    pm = _cache_bars(tmp_path, monkeypatch,
                     {'BTC_USDT-USDT_1h': _bars_df(t, pd.Series(100.0, index=t))})
    trades = pd.DataFrame([
        {'pair': 'BTC/USDT:USDT', 'side': 1, 'entry': 100.0, 'risk0': 10.0,
         'entry_dt': t[5], 'exit_dt': t[20], 'r': 1.0, 'cost_r': 0.0,
         'funding_r': 0.0},
        {'pair': 'ZZZ/USDT:USDT', 'side': 1, 'entry': 100.0, 'risk0': 10.0,
         'entry_dt': t[5], 'exit_dt': t[20], 'r': 1.0, 'cost_r': 0.0,
         'funding_r': 0.0}])
    out = pm.simulate_book(trades, [0.01])
    assert out['missing_candle_pairs'] == ['ZZZ/USDT:USDT']
    assert out['n_trades'] == 1


def test_exit_after_last_candle_is_still_settled(tmp_path, monkeypatch):
    """A recorded fill beyond the cache end must not drop the trade."""
    t = pd.date_range('2026-01-01', periods=48, freq='1h', tz='UTC')
    pm = _cache_bars(tmp_path, monkeypatch,
                     {'BTC_USDT-USDT_1h': _bars_df(t, pd.Series(100.0, index=t))})
    trades = pd.DataFrame([
        {'pair': 'BTC/USDT:USDT', 'side': 1, 'entry': 100.0, 'risk0': 10.0,
         'entry_dt': t[5], 'exit_dt': t[-1] + pd.Timedelta(hours=9),
         'r': 1.0, 'cost_r': 0.0, 'funding_r': 0.0}])
    out = pm.simulate_book(trades, [0.01])
    lv = out['levels']['0.0100']
    assert lv['admitted'] == 1
    assert lv['skipped_lifecycle']['outside_grid'] == 0
    assert lv['late_exits'] == 0          # settled exactly at the appended bar
    assert lv['final_equity'] == pytest.approx(1.01, rel=1e-12)


def test_price_matrix_has_no_look_ahead():
    """A bar's close must not be usable before its interval ends."""
    from tools import portfolio_mtm as pm
    idx = pd.date_range('2026-01-01', periods=4, freq='1h', tz='UTC')
    prices = {'X': pd.Series([100.0, 100.0, 200.0, 200.0], index=idx)}
    grid = idx
    mat = pm.price_matrix(prices, grid, max_stale_hours=6.0)['X']
    # no bar has closed at 00:00; the 00:00 bar's close is knowable at 01:00
    assert np.isnan(mat[0])
    assert mat[1] == pytest.approx(100.0)
    # the 200 close is stamped 02:00, so it becomes knowable at 03:00
    assert mat[2] == pytest.approx(100.0)
    assert mat[3] == pytest.approx(200.0)
