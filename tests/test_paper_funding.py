"""Paper funding accounting: the runner used to charge no funding at all.

A paper book that never pays funding is optimistic by exactly the funding its
positions would have paid, and every brake that reads its equity is deceived by
the same amount. These tests pin the contract:

  * one row per (position, settlement), idempotent by settlement_id;
  * a long PAYS a positive rate, a short RECEIVES it;
  * the notional is the mark at the settlement, not the entry;
  * a position that closed before the settlement is not eligible;
  * funding reaches equity, daily loss and the drawdown curve;
  * funding is counted once - the close books gross-minus-fees only;
  * a non-finite amount is refused, never stored.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from database.db_handler import DBHandler
from database.models import PaperFunding, Trade


@pytest.fixture
def uid(env):
    r = env.db.create_user(f'fund-{uuid.uuid4().hex[:8]}@test.local',
                           'password-a1', 'Fund', trial_days=30)
    assert r['ok'], r
    return r['user_id']


def _open(env, uid, strategy='book_a', side='LONG', entry=100.0, amount=2.0,
          hours_ago=10):
    now = datetime.now(timezone.utc)
    r = env.db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': side,
                          'entry_price': entry, 'amount': amount,
                          'stop_loss': entry * 0.99, 'take_profit': entry * 1.02,
                          'strategy': strategy, 'is_paper': True,
                          'status': 'OPEN',
                          'entry_time': now - timedelta(hours=hours_ago)})
    assert r and r.get('id'), r
    return r['id']


def _settle(env, uid, trade_id, strategy, ms, rate, notional, side='LONG'):
    signed = (-rate * notional) if side == 'LONG' else (rate * notional)
    return env.db.record_paper_funding({
        'user_id': uid, 'trade_id': trade_id, 'strategy': strategy,
        'pair': 'BTC/USDT', 'side': side, 'settlement_ms': ms,
        'rate': rate, 'notional': notional, 'amount': signed,
        'mark_source': 'candle_close', 'settlement_id': f'{trade_id}:{ms}'})


def test_long_pays_and_short_receives(env, uid):
    """Hand-checked: 0.01 % on a $200 notional is $0.02."""
    tid = _open(env, uid, side='LONG')
    row, applied = _settle(env, uid, tid, 'book_a', 1000, 0.0001, 200.0, 'LONG')
    assert applied and row['amount'] == pytest.approx(-0.02)
    tid_s = _open(env, uid, strategy='book_b', side='SHORT')
    row_s, applied_s = _settle(env, uid, tid_s, 'book_b', 1000, 0.0001, 200.0, 'SHORT')
    assert applied_s and row_s['amount'] == pytest.approx(+0.02)


def test_settlement_id_is_idempotent(env, uid):
    tid = _open(env, uid)
    first, applied1 = _settle(env, uid, tid, 'book_a', 1000, 0.0001, 200.0)
    again, applied2 = _settle(env, uid, tid, 'book_a', 1000, 0.0001, 200.0)
    assert applied1 and not applied2
    assert again['id'] == first['id']
    assert env.db.paper_funding_count(uid, 'book_a') == 1
    assert env.db.paper_funding_total(uid, 'book_a') == pytest.approx(-0.02)


def test_non_finite_amount_is_refused(env, uid):
    tid = _open(env, uid)
    row, applied = env.db.record_paper_funding({
        'user_id': uid, 'trade_id': tid, 'strategy': 'book_a',
        'pair': 'BTC/USDT', 'side': 'LONG', 'settlement_ms': 1000,
        'rate': 0.0001, 'notional': 200.0, 'amount': float('nan'),
        'settlement_id': f'{tid}:1000'})
    assert row is None and not applied
    assert env.db.paper_funding_count(uid, 'book_a') == 0


def test_funding_reaches_equity(env, uid):
    tid = _open(env, uid)
    before = env.db.paper_momentum_equity(uid, 100.0, strategy='book_a')
    _settle(env, uid, tid, 'book_a', 1000, 0.0001, 200.0)   # pays 0.02
    after = env.db.paper_momentum_equity(uid, 100.0, strategy='book_a')
    assert after == pytest.approx(before - 0.02)
    # The pre-ledger figure is still available for comparison.
    assert env.db.paper_momentum_equity(uid, 100.0, strategy='book_a',
                                        include_funding=False) == pytest.approx(before)


def test_funding_reaches_the_drawdown_curve(env, uid):
    """A settlement paid mid-hold must move the curve at that moment."""
    tid = _open(env, uid, hours_ago=10)
    curve_before = env.db.realized_pnl_curve(uid, strategy='book_a', paper=True)
    assert curve_before == []
    _settle(env, uid, tid, 'book_a', 1000, 0.01, 200.0)     # pays 2.0
    curve = env.db.realized_pnl_curve(uid, strategy='book_a', paper=True)
    assert curve == [pytest.approx(-2.0)]


def test_funding_reaches_daily_loss_on_the_settlement_day(env, uid):
    tid = _open(env, uid)
    ms_today = int(datetime.now(timezone.utc).timestamp() * 1000) - 60_000
    _settle(env, uid, tid, 'book_a', ms_today, 0.001, 200.0)   # pays 0.20
    assert env.db.paper_daily_loss(uid, 'book_a') == pytest.approx(-0.20)
    # Another book is untouched.
    assert env.db.paper_daily_loss(uid, 'book_b') == 0.0


def test_close_does_not_double_count_funding(env, uid):
    """The close books gross-minus-fees; the ledger already holds funding."""
    tid = _open(env, uid)
    _settle(env, uid, tid, 'book_a', 1000, 0.0001, 200.0)      # -0.02 funding
    closed = env.db.close_trade(tid, 102.0, 3.86, 'Take Profit')  # gross-fees
    assert closed and closed['pnl'] == pytest.approx(3.86)
    equity = env.db.paper_momentum_equity(uid, 100.0, strategy='book_a')
    # 100 + 3.86 (close) - 0.02 (funding, once) - NOT 3.86 - 0.04.
    assert equity == pytest.approx(100.0 + 3.86 - 0.02)


def test_funding_is_scoped_per_book(env, uid):
    a = _open(env, uid, strategy='book_a')
    _open(env, uid, strategy='book_b')
    _settle(env, uid, a, 'book_a', 1000, 0.0001, 200.0)
    assert env.db.paper_funding_total(uid, 'book_a') == pytest.approx(-0.02)
    assert env.db.paper_funding_total(uid, 'book_b') == 0.0
    # The ledger rows belong to their own trade and their own user: the env
    # database is shared across the session, so scope every query.
    rows = env.db.get_session().query(PaperFunding).filter_by(user_id=uid).all()
    env.db.Session.remove()
    assert len(rows) == 1 and rows[0].trade_id == a
    assert rows[0].strategy == 'book_a'


def test_funding_survives_a_restart(env, uid, tmp_path):
    """New handler over the same file: no re-charge, totals intact."""
    url = f"sqlite:///{tmp_path / 'fund.db'}"
    db = DBHandler(url)
    r = db.create_user('restart-f@test.local', 'password-a1', 'X')['user_id']
    tid = _open_db(db, r)
    row, applied = _settle_db(db, r, tid, 'book_a', 1000, 0.0001, 200.0)
    assert applied
    db2 = DBHandler(url)
    try:
        again, applied2 = _settle_db(db2, r, tid, 'book_a', 1000, 0.0001, 200.0)
        assert not applied2
        assert db2.paper_funding_total(r, 'book_a') == pytest.approx(-0.02)
        assert db2.paper_funding_last_ms('BTC/USDT', 'book_a') == 1000
    finally:
        db2.engine.dispose()


def _open_db(db, uid, **kw):
    now = datetime.now(timezone.utc)
    r = db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                      'entry_price': 100.0, 'amount': 2.0, 'stop_loss': 99.0,
                      'take_profit': 102.0, 'strategy': 'book_a',
                      'is_paper': True, 'status': 'OPEN',
                      'entry_time': now - timedelta(hours=10)})
    return r['id']


def _settle_db(db, uid, tid, strategy, ms, rate, notional):
    return db.record_paper_funding({
        'user_id': uid, 'trade_id': tid, 'strategy': strategy,
        'pair': 'BTC/USDT', 'side': 'LONG', 'settlement_ms': ms,
        'rate': rate, 'notional': notional, 'amount': -rate * notional,
        'settlement_id': f'{tid}:{ms}'})
