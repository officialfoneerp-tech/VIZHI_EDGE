"""Three paper books on one account must not leak into each other.

The paper-forward runner keeps the S&D book and two Adaptive books on the same
user row against the same database. Every quantity a book reads or writes -
equity, open positions, resting entries, daily loss, drawdown - is scoped by
its `strategy` string. If any of them were account-wide, the 3 % book would
fund the 0.5 % book's sizing and one book's bad day would stop the others.

These tests exercise the real DBHandler schema, not a fake.
"""
import uuid

import pytest


@pytest.fixture
def uid(env):
    r = env.db.create_user(f'books-{uuid.uuid4().hex[:8]}@test.local',
                           'password-a1', 'Books', trial_days=30)
    assert r['ok'], r
    return r['user_id']


def _open_paper(db, uid, strategy, amount=1.0, entry=100.0):
    r = db.log_trade({
        'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
        'entry_price': entry, 'amount': amount, 'stop_loss': entry - 1,
        'take_profit': entry + 2, 'strategy': strategy, 'is_paper': True,
        'status': 'OPEN'})
    assert r and r.get('id'), r
    return r['id']


def _pending_paper(db, uid, strategy, pair='ETH/USDT', entry=50.0):
    r = db.create_pending({
        'user_id': uid, 'pair': pair, 'side': 'LONG', 'amount': 1.0,
        'entry_price': entry, 'stop_loss': entry - 1,
        'take_profit': entry + 2, 'strategy': strategy, 'is_paper': True})
    assert r, r
    return r['id']


def test_equity_is_scoped_per_book(env, uid):
    from datetime import datetime, timezone
    from database.models import Trade

    _open_paper(env.db, uid, 'book_a')
    session = env.db.get_session()
    try:
        session.add(Trade(user_id=uid, pair='BTC/USDT', side='LONG',
                          strategy='book_a', entry_price=100.0, amount=1.0,
                          stop_loss=99.0, take_profit=102.0, status='CLOSED',
                          pnl=-20.0, is_paper=True,
                          entry_time=datetime.now(timezone.utc),
                          exit_time=datetime.now(timezone.utc)))
        session.commit()
    finally:
        env.db.Session.remove()
    assert env.db.paper_momentum_equity(uid, 100.0, strategy='book_a') == 80.0
    assert env.db.paper_momentum_equity(uid, 100.0, strategy='book_b') == 100.0


def test_open_positions_and_pending_are_scoped(env, uid):
    _open_paper(env.db, uid, 'book_a')
    _pending_paper(env.db, uid, 'book_b')

    open_a = [t for t in env.db.get_open_trades(user_id=uid, include_paper=True)
              if t.strategy == 'book_a']
    open_b = [t for t in env.db.get_open_trades(user_id=uid, include_paper=True)
              if t.strategy == 'book_b']
    assert len(open_a) == 1 and open_b == []

    pend_a = env.db.get_pending_trades(user_id=uid, strategy='book_a')
    pend_b = env.db.get_pending_trades(user_id=uid, strategy='book_b')
    assert pend_a == [] and len(pend_b) == 1


def test_daily_loss_and_drawdown_are_scoped(env, uid):
    from datetime import datetime, timezone
    from database.models import Trade

    now = datetime.now(timezone.utc)
    session = env.db.get_session()
    try:
        for strategy, pnl in (('book_a', -30.0), ('book_b', -1.0)):
            session.add(Trade(user_id=uid, pair='BTC/USDT', side='LONG',
                              strategy=strategy, entry_price=100.0, amount=1.0,
                              stop_loss=99.0, take_profit=102.0,
                              status='CLOSED', pnl=pnl, is_paper=True,
                              entry_time=now, exit_time=now))
        session.commit()
    finally:
        env.db.Session.remove()

    assert env.db.paper_daily_loss(uid, 'book_a') == -30.0
    assert env.db.paper_daily_loss(uid, 'book_b') == -1.0
    assert env.db.paper_daily_loss(uid, 'book_c') == 0.0
    # Real-money day loss must not see paper rows at all.
    assert env.db.get_daily_loss(user_id=uid) == 0.0
    assert env.db.realized_pnl_curve(uid, strategy='book_a', paper=True) == [-30.0]


def test_legacy_null_strategy_rows_fall_back_to_mean_reversion(env, uid):
    """A legacy NULL strategy must not create a fourth invisible book.

    The ORM default fills the column for new rows, so this writes NULL at the
    SQL level the way pre-2026 rows actually look.
    """
    from sqlalchemy import text
    from datetime import datetime, timezone
    from database.models import Trade

    now = datetime.now(timezone.utc)
    session = env.db.get_session()
    try:
        row = Trade(user_id=uid, pair='BTC/USDT', side='LONG',
                    strategy='book_a', entry_price=100.0, amount=1.0,
                    stop_loss=99.0, take_profit=102.0, status='CLOSED',
                    pnl=-7.0, is_paper=True, entry_time=now, exit_time=now)
        session.add(row)
        session.commit()
        session.execute(text('UPDATE trades SET strategy = NULL WHERE id = :i'),
                        {'i': row.id})
        session.commit()
    finally:
        env.db.Session.remove()
    assert env.db.paper_daily_loss(uid, 'mean_reversion') == -7.0
    assert env.db.paper_daily_loss(uid, 'book_a') == 0.0


def test_records_and_equity_survive_a_restart(tmp_path):
    """A restarted forward runner must see the same books, not a fresh one.

    The runner opens its DB per process. If a restart reset equity or hid
    closed rows, the forward record would silently begin again.
    """
    from datetime import datetime, timezone
    from database.db_handler import DBHandler

    url = f"sqlite:///{tmp_path / 'forward.db'}"
    db = DBHandler(url)
    uid = db.create_user('restart@test.local', 'password-a1', 'Restart')['user_id']

    # An open position and a closed loss, on two different books.
    db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                  'entry_price': 100.0, 'amount': 1.0, 'stop_loss': 99.0,
                  'take_profit': 102.0, 'strategy': 'book_a', 'is_paper': True,
                  'status': 'OPEN'})
    now = datetime.now(timezone.utc)
    from database.models import Trade
    s = db.get_session()
    s.add(Trade(user_id=uid, pair='ETH/USDT', side='SHORT', strategy='book_b',
                entry_price=50.0, amount=1.0, stop_loss=51.0, take_profit=48.0,
                status='CLOSED', pnl=-4.0, is_paper=True,
                entry_time=now, exit_time=now))
    s.commit()
    db.Session.remove()

    # "Restart": a brand new handler over the same file.
    db2 = DBHandler(url)
    try:
        assert db2.paper_momentum_equity(uid, 100.0, strategy='book_b') == 96.0
        assert db2.paper_momentum_equity(uid, 100.0, strategy='book_a') == 100.0
        open_a = [t for t in db2.get_open_trades(user_id=uid, include_paper=True)
                  if t.strategy == 'book_a']
        assert len(open_a) == 1
        assert db2.paper_daily_loss(uid, 'book_b') == -4.0
    finally:
        db2.engine.dispose()
