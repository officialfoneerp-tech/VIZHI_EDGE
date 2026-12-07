"""V7: per-customer heartbeat, status, start/stop verification."""
from datetime import datetime, timezone

import pytest

from core import user_status
from database.db_handler import DBHandler
from database.models import Trade


@pytest.fixture()
def dbf(tmp_path):
    db = DBHandler(f"sqlite:///{(tmp_path / 'status.db').as_posix()}")
    yield db


def test_status_states_cover_stop_safe_risk_and_waiting():
    base = {'strategy_mode': 'adaptive', 'paper_mode': True,
            'bot_enabled': True, 'health_status': 'READY'}
    assert user_status.status_for({**base, 'bot_enabled': False})['state'] == 'STOPPED'
    assert user_status.status_for({**base, 'health_status': 'SAFE'})['state'] == 'BLOCKED_SAFE'
    assert user_status.status_for(base, can_enter=False)['state'] == 'BLOCKED_RISK'
    assert user_status.status_for(base, open_trades=2)['state'] == 'PAPER_RUNNING'
    assert user_status.status_for(base)['state'] == 'WAITING_SIGNAL'


def test_publish_and_read_per_user_heartbeat(dbf):
    uid = dbf.create_user('hb@test.local', 'password-a1', 'HB')['user_id']
    doc = user_status.publish(dbf, uid, {'strategy_mode': 'adaptive',
                                         'paper_mode': True, 'bot_enabled': True},
                              evaluated=498, available=547,
                              rejections={'last': {'reason': 'no_setup'}, 'total': 3})
    got = user_status.read(dbf, uid)
    assert got['evaluated_markets'] == 498 and got['available_markets'] == 547
    assert got['rejections']['total'] == 3
    assert user_status.age_seconds(got) < 60
    assert doc['state'] == 'WAITING_SIGNAL'


def test_start_stop_verification_detects_entry_after_disable(dbf):
    uid = dbf.create_user('stop@test.local', 'password-a1', 'Stop')['user_id']
    dbf.update_user_settings(uid, bot_enabled=False, strategy_mode='adaptive',
                             paper_mode=True)
    assert user_status.verify_start_stop(dbf, uid)['ok'] is True

    # a position opened after the settings change must be reported
    dbf.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                   'amount': 1.0, 'entry_price': 100.0, 'stop_loss': 95.0,
                   'take_profit': 110.0, 'status': 'OPEN', 'is_paper': True,
                   'strategy': 'adaptive', 'exchange': 'binance'})
    session = dbf.get_session()
    try:
        t = session.query(Trade).filter_by(user_id=uid).first()
        t.entry_time = datetime.now(timezone.utc)
        session.commit()
    finally:
        dbf.Session.remove()
    out = user_status.verify_start_stop(dbf, uid)
    assert out['ok'] is False
    assert any('opened after the account was disabled' in p for p in out['problems'])


def test_eval_counter_counts_touched_symbols_only():
    from core.eval_counter import EvalCounter
    seen = set()
    market = EvalCounter({'A': {'v': 1}, 'B': {'v': 2}, 'C': {'v': 3}}, seen)
    assert seen == set()                # downloading is not evaluation
    market.get('A')['v']
    assert 'B' in market                # membership is not evaluation
    market['C']['v']
    assert seen == {'A', 'C'}           # B was never read
    seen.clear()
    for _pair, _m in market.items():    # dataset iteration alone is not evaluation
        pass
    assert seen == set()


def test_runtime_api_exposes_customer_status(env, client_for):
    uid = env.db.create_user('cust-status@test.local', 'password-a1', 'CS')['user_id']
    env.db.update_user_settings(uid, paper_mode=True, strategy_mode='adaptive',
                                bot_enabled=True)
    user_status.publish(env.db, uid, {'strategy_mode': 'adaptive',
                                      'paper_mode': True, 'bot_enabled': True},
                        evaluated=37, downloaded=500, available=547,
                        rejections={'last': {'reason': 'no_setup'}, 'total': 9})
    r = client_for(uid).get('/api/runtime_status')
    assert r.status_code == 200
    data = r.get_json()
    assert data['evaluated_markets'] == 37
    assert data['downloaded_markets'] == 500
    assert data['customer']['rejections']['total'] == 9
    assert data['customer']['status_age_s'] is not None
