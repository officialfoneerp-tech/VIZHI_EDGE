"""Peak-to-trough drawdown entry hold (risk.max_drawdown_percent).

The daily loss limit only sees today. This guard sees the book: a strategy
down 15% from its high stops opening new positions while still managing the
ones it has.
"""
import types

import pytest

from core.user_runtime import UserRuntime


def _rt(limit, paper=False, wallet=0.0):
    rt = UserRuntime.__new__(UserRuntime)
    rt.user_id = 1
    rt.paper = paper
    rt.wallet_balance = wallet
    rt.config = {'risk': {'max_drawdown_percent': limit}}
    return rt


def _closed(db, uid, pnls, paper=False, strategy='supply_demand'):
    out = []
    for pnl in pnls:
        t = db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                          'amount': 0.01, 'entry_price': 100.0, 'stop_loss': 90.0,
                          'take_profit': 130.0, 'strategy': strategy,
                          'is_paper': paper, 'entry_atr': 1.0,
                          'entry_reason': 'dd test', 'zone_key': f'dd-{len(out)}-{uid}'})
        exit_price = 130.0 if pnl > 0 else 90.0
        if db.close_trade(t['id'], exit_price, pnl, 'Test', fees=0.0) is False:
            raise AssertionError('close_trade failed')
        out.append(t)
    return out


def test_limit_zero_is_off(env):
    assert _rt(0, paper=True).peak_drawdown_limit_reached(
        env.db, 100.0, 1.0, strategy='supply_demand', paper=True) is False
    assert _rt(None).peak_drawdown_limit_reached(env.db) is False


def test_paper_book_drawdown_holds_new_entries(env):
    uid = env.db.create_user('dd-paper@test.local', 'password-d1', 'DD', trial_days=30)['user_id']
    # start 100, three -5 closes -> equity 85, exactly 15% from the 100 peak
    _closed(env.db, uid, [-5.0, -5.0, -5.0], paper=True)
    rt = _rt(15.0, paper=True)
    rt.user_id = uid
    assert rt.peak_drawdown_limit_reached(
        env.db, 100.0, 85.0, strategy='supply_demand', paper=True) is True
    # Recovering to 86 is 14%: entries resume.
    assert rt.peak_drawdown_limit_reached(
        env.db, 100.0, 86.0, strategy='supply_demand', paper=True) is False
    # A different strategy's book is unaffected: its own equity is 100.
    assert rt.peak_drawdown_limit_reached(
        env.db, 100.0, 100.0, strategy='adaptive', paper=True) is False


def test_paper_book_peak_above_start_counts(env):
    uid = env.db.create_user('dd-peak@test.local', 'password-d2', 'DD', trial_days=30)['user_id']
    _closed(env.db, uid, [20.0, -20.0], paper=True)      # peak 120, now 100
    rt = _rt(15.0, paper=True)
    rt.user_id = uid
    assert rt.peak_drawdown_limit_reached(
        env.db, 100.0, 100.0, strategy='supply_demand', paper=True) is True


def test_real_book_drawdown_uses_wallet_and_closed_pnls(env):
    uid = env.db.create_user('dd-real@test.local', 'password-d3', 'DD', trial_days=30)['user_id']
    _closed(env.db, uid, [-4.0, -4.0, -4.0, -4.0])
    # start 100, four -4 closes, wallet now 84 -> 16% drawdown: hold
    rt = _rt(15.0, paper=False, wallet=84.0)
    rt.user_id = uid
    assert rt.peak_drawdown_limit_reached(env.db) is True

    uid2 = env.db.create_user('dd-real-ok@test.local', 'password-d5', 'DD', trial_days=30)['user_id']
    _closed(env.db, uid2, [-4.0, -4.0, -4.0, -2.0])
    # start 100, closed -14, wallet 86 -> 14% drawdown (below the 15% hold)
    rt2 = _rt(15.0, paper=False, wallet=86.0)
    rt2.user_id = uid2
    assert rt2.peak_drawdown_limit_reached(env.db) is False


def test_unreadable_book_fails_closed(env, monkeypatch):
    uid = env.db.create_user('dd-bad@test.local', 'password-d4', 'DD', trial_days=30)['user_id']
    rt = _rt(15.0, paper=True)
    rt.user_id = uid
    monkeypatch.setattr(env.db, 'realized_pnl_curve', lambda *a, **k: None)
    assert rt.peak_drawdown_limit_reached(
        env.db, 100.0, 100.0, strategy='supply_demand', paper=True) is True
    assert _rt(0).peak_drawdown_limit_reached(env.db) is False
