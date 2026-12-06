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
    bars = pd.DataFrame([{'dt': pd.Timestamp('2026-01-01', tz='UTC'),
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
    monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: None)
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
    eng._process_position(pos, d, 2, s)
    assert s['positions'] == []
    assert s['closed'][0]['reason'] == 'Take Profit'
    assert s['closed'][0]['net_pnl'] > 0
