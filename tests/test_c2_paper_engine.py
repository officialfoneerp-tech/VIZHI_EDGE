"""Paper engine state, restart and accounting regressions (no network)."""
from __future__ import annotations

import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import c2_paper_engine as eng


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(eng, 'STATE_DIR', str(tmp_path))
    monkeypatch.setattr(eng, 'STATE_PATH', str(tmp_path / 'state.json'))
    monkeypatch.setattr(eng, 'HEALTH_PATH', str(tmp_path / 'health.json'))
    monkeypatch.setattr(eng, 'EVENTS_PATH', str(tmp_path / 'events.jsonl'))
    monkeypatch.setattr(eng, 'LOCK_PATH', str(tmp_path / 'engine.lock'))


def test_state_round_trip_and_restart(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    s = eng._load_state()
    s['cash'] = 987.5
    s['processed'] = ['BTC/USDT:USDT:2026-01-01']
    eng._save_state(s)
    again = eng._load_state()
    assert again['cash'] == 987.5
    assert again['processed'] == ['BTC/USDT:USDT:2026-01-01']
    assert os.path.getsize(eng.STATE_PATH) > 0


def test_close_applies_costs_and_funding(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    s = eng._load_state()
    s['equity'] = 1000.0
    s['positions'] = [{
        'id': 'X', 'pair': 'BTC/USDT:USDT', 'side': 'LONG', 'entry': 100.0,
        'stop': 97.0, 'target': 110.0, 'risk0': 3.0, 'qty': 1.0,
        'notional': 100.0, 'risk_dollars': 3.0, 'entry_time': 'x',
        'entry_ms': 0, 'bars_held': 3, 'funding': -0.01,
    }]
    bars = pd.DataFrame([{'ts': eng.TF_MS, 'dt': pd.Timestamp('2026-01-01', tz='UTC'),
                          'o': 105, 'h': 106, 'l': 104, 'c': 105,
                          'v': 1000.0}])
    t = eng._close(s['positions'][0], 105.0, 'Take Profit', bars, s)
    assert t['net_pnl'] < t['gross_pnl']       # costs reduce gross
    assert s['closed'][0]['id'] == 'X'
    assert s['positions'] == []


def test_metrics_pf_and_monthly(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    s = eng._load_state()
    s['closed'] = [
        {'net_pnl': 10.0, 'r': 1.0, 'entry_time': '2026-01-02'},
        {'net_pnl': -5.0, 'r': -0.5, 'entry_time': '2026-02-02'},
    ]
    s['equity'] = 1005.0
    s['equity_history'] = [
        {'ts': '2026-01-31T00:00:00+00:00', 'equity': 1000.0},
        {'ts': '2026-02-28T00:00:00+00:00', 'equity': 1005.0},
        {'ts': '2026-03-31T00:00:00+00:00', 'equity': 1005.0},
    ]
    eng._save_state(s)
    m = eng.metrics()
    assert m['profit_factor'] == 2.0
    assert m['win_rate_pct'] == 50.0
    assert m['flat_months'] == 1
    assert m['profitable_months'] == 1


def test_full_entry_stop_target_lifecycle(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
    s = eng._load_state()
    s['equity'] = 1000.0
    d = pd.DataFrame([
        {'ts': 0, 'dt': pd.Timestamp('2026-01-01', tz='UTC'), 'o': 100,
         'h': 101, 'l': 99, 'c': 100, 'v': 1000.0, 'adx': 25, 'rsi': 50,
         'atr': 2, 'vol_ratio': 1, '_regime_conf': 0.5},
        {'ts': eng.TF_MS, 'dt': pd.Timestamp('2026-01-01 04:00', tz='UTC'),
         'o': 100, 'h': 101, 'l': 99, 'c': 100, 'v': 1000.0, 'adx': 25,
         'rsi': 50, 'atr': 2, 'vol_ratio': 1, '_regime_conf': 0.5},
        {'ts': 2 * eng.TF_MS, 'dt': pd.Timestamp('2026-01-01 08:00', tz='UTC'),
         'o': 100, 'h': 115, 'l': 99, 'c': 114, 'v': 1000.0, 'adx': 25,
         'rsi': 50, 'atr': 2, 'vol_ratio': 1, '_regime_conf': 0.5},
    ])
    pos = eng._enter('BTC/USDT:USDT', d, 0, ('LONG', 3.0, None, 'TREND_PULLBACK'), s)
    assert pos is not None
    assert len(s['positions']) == 1
    eng._process_position(pos, d, s)
    assert s['positions'] == []
    assert s['closed'][0]['reason'] == 'Take Profit'
    assert s['closed'][0]['net_pnl'] > 0



def _bars(n, start=100.0):
    return pd.DataFrame({
        'ts': [i * eng.TF_MS for i in range(n)],
        'dt': [pd.Timestamp('2026-01-01', tz='UTC') + pd.Timedelta(hours=4 * i)
               for i in range(n)],
        'o': [start] * n, 'h': [start + 1] * n, 'l': [start - 1] * n,
        'c': [start] * n, 'v': [1000.0] * n,
        'adx': [25.0] * n, 'rsi': [50.0] * n, 'atr': [2.0] * n,
        'vol_ratio': [1.0] * n, '_regime_conf': [0.5] * n,
    })


def test_funding_sign_long_pays_short_receives(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(eng, 'fetch_funding', lambda *a, **k: ([(eng.FUNDING_MS, 0.001)], None))
    bars = _bars(2)
    for side, sign in (('LONG', -1), ('SHORT', 1)):
        s = eng._load_state()
        p = {'pair': 'BTC/USDT:USDT', 'entry': 100.0, 'entry_ms': 0,
             'funding_ms': 0, 'qty': 1.0, 'side': side, 'funding': 0.0,
             'funding_missing': False}
        ok, err = eng._apply_funding(p, bars.iloc[1:], s)
        assert ok and err is None
        assert sign * p['funding'] > 0
        assert abs(s['cash'] - (1000.0 + p['funding'])) < 1e-9


def test_missing_funding_is_flagged_not_zero(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(eng, 'fetch_funding', lambda *a, **k: ([], 'network down'))
    s = eng._load_state()
    p = {'pair': 'BTC/USDT:USDT', 'entry': 100.0, 'entry_ms': 0,
         'funding_ms': 0, 'qty': 1.0, 'side': 'LONG', 'funding': 0.0,
         'funding_missing': False}
    ok, err = eng._apply_funding(p, _bars(2).iloc[1:], s)
    assert ok is False and 'network down' in err
    assert p['funding_missing'] is True


def test_time_exit_is_on_the_thirtieth_holding_bar(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
    d = _bars(35)
    s = eng._load_state(); s['equity'] = 1000.0
    pos = eng._enter('BTC/USDT:USDT', d, 0,
                     ('LONG', 50.0, None, 'TREND_PULLBACK'), s)
    eng._process_position(pos, d, s)
    assert s['closed'][0]['reason'] == 'Time'
    assert s['closed'][0]['bars'] == eng.MAX_BARS


def test_restart_replay_uses_timestamps_not_array_indexes(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
    d = _bars(8)
    s = eng._load_state(); s['equity'] = 1000.0
    pos = eng._enter('BTC/USDT:USDT', d, 0,
                     ('LONG', 50.0, None, 'TREND_PULLBACK'), s)
    # first pass through five closed bars, no exit
    eng._process_position(pos, d.iloc[:5], s)
    assert pos['last_bar_ms'] == int(d.ts.iloc[4])
    # restart sees a shifted array; only bars after the persisted timestamp count
    shifted = d.iloc[2:].copy()
    eng._process_position(pos, shifted, s)
    assert pos['last_bar_ms'] == int(d.ts.iloc[7])
    # a second call with the same data processes nothing twice
    eng._process_position(pos, shifted, s)
    assert pos['last_bar_ms'] == int(d.ts.iloc[7])


def test_restart_recovers_open_position_and_advances(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
    d = _bars(10)
    s = eng._load_state(); s['equity'] = 1000.0
    pos = eng._enter('BTC/USDT:USDT', d, 0,
                     ('LONG', 50.0, None, 'TREND_PULLBACK'), s)
    eng._process_position(pos, d.iloc[:5], s)
    eng._save_state(s)
    # process restart
    s2 = eng._load_state()
    assert len(s2['positions']) == 1
    assert s2['positions'][0]['last_bar_ms'] == int(d.ts.iloc[4])
    d2 = d.copy()
    d2.loc[5:, 'h'] = 300.0          # target hit on the next closed bar
    eng._process_position(s2['positions'][0], d2, s2)
    assert s2['positions'] == []
    assert s2['closed'][0]['reason'] == 'Take Profit'


def test_closed_bars_excludes_forming_bar_and_rejects_stale(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    d = _bars(225)
    at = int(d.ts.iloc[-1]) + eng.TF_MS // 2
    closed, err = eng._closed_bars(d, at_ms=at)
    assert err is None and len(closed) == 224
    assert int(closed.ts.iloc[-1]) == int(d.ts.iloc[-2])
    # the forming bar must never be visible to exits
    assert int(d.ts.iloc[-1]) not in set(closed.ts)
    stale_at = int(d.ts.iloc[-1]) + eng.TF_MS + eng.MAX_STALE_MS + 1
    got, err = eng._closed_bars(d, at_ms=stale_at)
    assert got is None and 'stale' in err
    bad = d.copy(); bad.loc[5, 'ts'] += 1
    got, err = eng._closed_bars(bad, at_ms=at)
    assert got is None and 'aligned' in err


def test_pre_entry_bar_movement_cannot_exit(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
    d = _bars(4)
    d.loc[1, ['h', 'l']] = [1000.0, 1.0]   # would hit both stop and target
    d.loc[2, ['h', 'l', 'o', 'c']] = [99.0, 49.0, 50.0, 50.0]  # real stop
    s = eng._load_state(); s['equity'] = 1000.0
    pos = eng._enter('BTC/USDT:USDT', d, 0,
                     ('LONG', 50.0, None, 'TREND_PULLBACK'), s)
    eng._process_position(pos, d, s)
    assert s['closed'][0]['reason'] == 'Stop Loss'
    assert s['closed'][0]['exit'] == 50.0


def test_missing_funding_at_close_is_unresolved_and_excluded(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    calls = {'n': 0}

    def feed(pair, since):
        calls['n'] += 1
        if calls['n'] == 1:
            return [], 'funding endpoint down'
        return [(2 * eng.TF_MS, 0.001)], None

    monkeypatch.setattr(eng, 'fetch_funding', feed)
    d = _bars(4)
    d.loc[2, ['h', 'l', 'o', 'c']] = [300.0, 299.0, 299.0, 299.0]
    s = eng._load_state(); s['equity'] = 1000.0
    pos = eng._enter('BTC/USDT:USDT', d, 0,
                     ('LONG', 50.0, None, 'TREND_PULLBACK'), s)
    eng._process_position(pos, d, s)
    trade = s['closed'][0]
    assert trade['reason'] == 'Take Profit'
    assert trade['funding_complete'] is False
    assert 'down' in trade['funding_error']
    eng._save_state(s)
    # metrics exclude the unsettled trade
    m = eng.metrics()
    assert m['complete_trades'] == 0 and m['incomplete_trades'] == 1
    assert m['net_pnl'] == 0 and m['profit_factor'] is None
    assert m['qualified'] is False and m['qualified_net_pnl'] == 0
    assert abs(m['ledger_reconciled']) < 1e-4
    # restart, then reconcile the persisted unresolved funding
    s2 = eng._load_state()
    cash0 = s2['cash']
    assert eng._reconcile_closed_funding(s2) == 0
    assert s2['closed'][0]['funding_complete'] is True
    assert s2['closed'][0]['funding'] < 0
    assert s2['cash'] < cash0
    eng._save_state(s2)
    m = eng.metrics()
    assert m['complete_trades'] == 1 and m['incomplete_trades'] == 0
    assert m['qualified'] is True and m['qualified_net_pnl'] == m['net_pnl']
    assert abs(m['ledger_reconciled']) < 1e-4
    assert m['funding_unresolved'] == 0


def test_entry_candle_is_monitored_with_post_fill_lower_timeframe(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
    d = _bars(4)
    # pre-entry part of the 4h bar would have hit everything; it must be ignored
    d.loc[1, ['h', 'l', 'o', 'c']] = [1000.0, 1.0, 100.0, 100.0]
    s = eng._load_state(); s['equity'] = 1000.0
    fill = int(d.ts.iloc[1]) + 10 * eng.LTF_MS
    pos = eng._enter('BTC/USDT:USDT', d, 0,
                     ('LONG', 50.0, None, 'TREND_PULLBACK'), s,
                     entry_fill_ms=fill)
    assert pos['entry_bar_done'] is False
    t0 = fill + eng.LTF_MS
    ltf = pd.DataFrame([
        {'ts': t0, 'dt': pd.Timestamp(t0, unit='ms', tz='UTC'),
         'o': 100.0, 'h': 101.0, 'l': 99.0, 'c': 100.0, 'v': 1.0},
        {'ts': t0 + eng.LTF_MS, 'dt': pd.Timestamp(t0 + eng.LTF_MS, unit='ms', tz='UTC'),
         'o': 50.0, 'h': 51.0, 'l': 49.0, 'c': 50.0, 'v': 1.0},
    ])
    seen = {}
    def feed(pair, since, until):
        seen['since'] = since
        return ltf[ltf.ts >= since].reset_index(drop=True), None
    monkeypatch.setattr(eng, 'fetch_entry_ltf', feed)
    eng._process_entry_ltf(pos, s, fill + 2 * eng.LTF_MS)
    assert seen['since'] >= fill
    assert s['closed'][0]['reason'] == 'Stop Loss'
    assert s['closed'][0]['exit'] == 50.0
    assert s['closed'][0]['exit_ms'] == t0 + 2 * eng.LTF_MS


def test_funding_coverage_requires_every_8h_settlement(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    s = eng._load_state()
    p = {'pair': 'BTC/USDT:USDT', 'entry': 100.0,
         'entry_ms': eng.FUNDING_MS, 'funding_ms': eng.FUNDING_MS,
         'qty': 1.0, 'side': 'LONG', 'funding': 0.0}
    monkeypatch.setattr(eng, 'fetch_funding',
                        lambda *a, **k: ([(2 * eng.FUNDING_MS, 0.001)], None))
    ok, err = eng._apply_funding(p, None, s, end_ms=2 * eng.FUNDING_MS)
    assert ok and err is None and p['funding_missing'] is False
    p2 = dict(p, funding=0.0, funding_ms=eng.FUNDING_MS)
    monkeypatch.setattr(eng, 'fetch_funding', lambda *a, **k: ([], None))
    ok, err = eng._apply_funding(p2, None, s, end_ms=2 * eng.FUNDING_MS)
    assert ok is False and p2['funding_missing'] is True
    assert 'missing settlement' in err
