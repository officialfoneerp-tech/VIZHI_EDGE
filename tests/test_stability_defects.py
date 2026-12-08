"""Regressions for the seven S24 defects (24h audit)."""
import json
import os
import sqlite3
import sys
import types

import ccxt
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.gold_oil import GoldOil  # noqa: E402
from core import user_status  # noqa: E402
from database.db_handler import DBHandler  # noqa: E402
from tools import daily_paper_report as dpr  # noqa: E402
from tools import staging_verify as sv  # noqa: E402


def _cfg():
    return {'gold_oil': {'enabled': True, 'pairs': ['CL/USDT'],
                         'timeframe': '4h', 'cache_seconds': 0,
                         'paper_only': True}}


class BadSymbolExchange:
    exchange_id = 'binance'
    user_id = 1

    def __init__(self):
        self.calls = 0

    def fetch_ohlcv(self, pair, timeframe='4h', limit=250, raise_errors=False):
        self.calls += 1
        raise ccxt.BadSymbol('binance does not have market symbol CL/USDT')


def test_s24_1_bad_symbol_is_learned_and_not_refetched():
    eng = GoldOil(_cfg())
    ex = BadSymbolExchange()
    assert eng.candles(ex, 'CL/USDT') is None
    assert ex.calls == 1
    # guard learned from the exception; the next cycle must not call the venue
    assert eng.candles(ex, 'CL/USDT') is None
    assert ex.calls == 1
    assert eng._market.snapshot()['stats']['unsupported'] == 1


def _db(path):
    db = DBHandler(f'sqlite:///{path}')
    uid = db.create_user('s24@test.local', 'password-a1', 'S24')['user_id']
    db.update_user_settings(uid, paper_mode=True, strategy_mode='adaptive',
                            bot_enabled=True)
    db.log_trade({'user_id': uid, 'pair': 'BTC/USDT:USDT', 'side': 'SHORT',
                  'amount': 0.002, 'entry_price': 50000.0, 'stop_loss': 52000.0,
                  'take_profit': 46000.0, 'status': 'CLOSED', 'is_paper': True,
                  'strategy': 'adaptive', 'exchange': 'binance'})
    db.log_trade({'user_id': uid, 'pair': 'WIF/USDT', 'side': 'SHORT',
                  'amount': 2.0, 'entry_price': 0.1243, 'stop_loss': 0.13,
                  'take_profit': 0.11, 'status': 'OPEN', 'is_paper': True,
                  'strategy': 'adaptive', 'exchange': 'binance'})
    db.Session.remove()
    return db, uid


def test_s24_3_fees_check_ignores_open_trades(tmp_path):
    db_path = tmp_path / 'fees.db'
    db, uid = _db(str(db_path))
    from database.models import Trade
    s = db.get_session()
    try:
        closed = s.query(Trade).order_by(Trade.id).first()
        closed.status = 'CLOSED'
        closed.fees = 0.05
        s.commit()
    finally:
        db.Session.remove()
    rep = sv.verify(str(db_path), dashboard=None)
    assert rep['checks']['fees']['ok'] is True
    assert rep['checks']['fees']['open_trades'] == 1
    assert rep['checks']['fees']['missing'] == 0


def test_s24_2_and_4_api_errors_fail_and_window_is_exact(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    db_path = tmp_path / 'err.db'
    _db(str(db_path))
    now = datetime.now(timezone.utc)
    stamp = lambda d: (now - timedelta(seconds=d)).strftime('%Y-%m-%d %H:%M:%S')
    log = tmp_path / 'bot.log'
    log.write_text(
        f"{stamp(7200)},000 [ERROR] Error fetching OHLCV for CL/USDT: "
        f"BadSymbol: no market\n"
        f"{stamp(60)},000 [INFO] Cycle finished\n")
    monkeypatch.setattr(sv, 'BOT_LOG', str(log))
    rep = sv.verify(str(db_path), dashboard=None,
                    since=stamp(3600), require_log_evidence=True)
    e = rep['checks']['errors_since_start']
    assert e['readable'] and e['complete'] and e['ok'] is True
    rep2 = sv.verify(str(db_path), dashboard=None,
                     since=stamp(9000), require_log_evidence=True)
    e2 = rep2['checks']['errors_since_start']
    assert e2['bad_symbol'] == 1 and e2['ok'] is False
    # missing log can never PASS when evidence is required
    monkeypatch.setattr(sv, 'BOT_LOG', str(tmp_path / 'absent.log'))
    rep3 = sv.verify(str(db_path), dashboard=None,
                     since=stamp(3600), require_log_evidence=True)
    e3 = rep3['checks']['errors_since_start']
    assert e3['readable'] is False and e3['ok'] is False


def test_s24_6_c2_fees_and_funding_exposed_from_closed_trades(tmp_path):
    state = tmp_path / 'state.json'
    state.write_text(json.dumps({
        'equity': 1010.0, 'cash': 1000.0, 'start_equity': 1000.0,
        'positions': [], 'max_dd_pct': 0.5,
        'closed': [
            {'net_pnl': 12.0, 'cost': 1.5, 'funding': -0.5},
            {'net_pnl': -2.0, 'cost': 0.5, 'funding': 0.0}]}))
    db_path = tmp_path / 'r.db'
    _db(str(db_path))
    rep = dpr.report(str(db_path), str(state))
    c2 = [b for b in rep['books'] if b['source'] == 'c2'][0]
    assert c2['fees'] == pytest.approx(2.0)
    assert c2['funding'] == pytest.approx(-0.5)
    assert c2['profit_factor'] == pytest.approx(12.0 / 2.0)
    assert c2['win_rate_pct'] == 50.0


def test_s24_7_status_includes_adaptive_stage_counts():
    doc = user_status.status_for({'strategy_mode': 'adaptive', 'paper_mode': True,
                                  'bot_enabled': True},
                                 stage_counts={'no_setup': 41, 'cooldown': 2},
                                 rejections={'total': 3})
    assert doc['stage_counts']['no_setup'] == 41
    assert doc['rejections']['total'] == 3


def test_s24_5_isolated_sd_account_is_idempotent_and_preserves_others(tmp_path):
    from tools.create_sd_account import create
    db_path = tmp_path / 'sd.db'
    _db(str(db_path))
    fast = create(str(db_path), 'sd-paper@test.local')
    assert fast['created'] and fast['bot_enabled'] is False
    assert fast['other_accounts_changed'] == []
    again = create(str(db_path), 'sd-paper@test.local')
    assert again['created'] is False and again['user_id'] == fast['user_id']
    con = sqlite3.connect(str(db_path))
    try:
        rows = dict(con.execute('select user_id, strategy_mode from '
                                'user_settings').fetchall())
    finally:
        con.close()
    assert rows[fast['user_id']] == 'supply_demand'
    assert rows[1] == 'adaptive'
