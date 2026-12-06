"""Concurrent settlement: a close must be booked exactly once.

`close_trade` was made "idempotent" (2026-12-05) by reading the row's status
and refusing a second settlement. That check is a read-then-write: two
workers that both read OPEN both proceed, both post to `daily_stats`, and the
platform's real-money ledger counts the same closed position twice.

The engine has more than one writer that can reach a close: the trading loop,
the reconciliation pass after a restart, and an operator re-run. They overlap
on purpose after a crash, which is exactly when a lost response makes a
retry most likely.

These tests drive real threads against one database. They pass only when the
settlement transition is ATOMIC (a conditional UPDATE), not merely
re-checked in Python.
"""
import threading

from sqlalchemy import text


def _daily(db):
    """(total, wins, losses, pnl) for today's ledger row, or zeros."""
    with db.engine.connect() as c:
        row = c.execute(text('SELECT COALESCE(SUM(total_trades), 0), '
                             'COALESCE(SUM(winning_trades), 0), '
                             'COALESCE(SUM(losing_trades), 0), '
                             'COALESCE(SUM(daily_pnl), 0) FROM daily_stats')).fetchone()
    return tuple(row)


def _delta(before, after):
    return tuple(round(float(b) - float(a), 9) for a, b in zip(before, after))


def _open_trade(db, uid, **kw):
    data = {'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG', 'amount': 1.0,
            'entry_price': 100.0, 'stop_loss': 95.0, 'take_profit': 110.0,
            'strategy': 'supply_demand', 'is_paper': False}
    data.update(kw)
    return db.log_trade(data)


def _race(db, trade_id, n, price=90.0):
    """n threads settle the same trade at the same instant; returns results."""
    out = []
    lock = threading.Lock()
    barrier = threading.Barrier(n)

    def work(i):
        try:
            barrier.wait(timeout=10)
        except threading.BrokenBarrierError:
            pass
        res = db.close_trade(trade_id, price, -10.0 * (i + 1), 'Stop Loss')
        with lock:
            out.append(res)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads), 'a settlement thread hung'
    return out


def test_a_trade_closed_by_many_workers_is_booked_once(env):
    uid = env.db.create_user('race1@test.local', 'password-x1', 'Race')['user_id']
    trade = _open_trade(env.db, uid)
    before = _daily(env.db)
    results = _race(env.db, trade['id'], n=6)
    booked = _delta(before, _daily(env.db))
    print('BEFORE', before, 'BOOKED', booked,
          'RESULTS', [(r or {}).get('pnl') for r in results])

    assert all(r is not None for r in results), 'a concurrent close failed outright'
    # The ledger: exactly one trade, one loss, one P&L.
    assert booked[0] == 1, f'duplicate settlement in daily_stats: {booked}'
    assert booked[2] == 1
    # And every caller is told the same, single settlement.
    pnls = {r['pnl'] for r in results}
    assert len(pnls) == 1, f'callers disagree about the booked P&L: {pnls}'
    assert abs(booked[3] - pnls.pop()) < 1e-9


def test_one_win_is_booked_once(env):
    uid = env.db.create_user('race2@test.local', 'password-x1', 'Race')['user_id']
    trade = _open_trade(env.db, uid)
    before = _daily(env.db)
    out = []
    lock = threading.Lock()
    barrier = threading.Barrier(5)

    def work():
        try:
            barrier.wait(timeout=10)
        except threading.BrokenBarrierError:
            pass
        res = env.db.close_trade(trade['id'], 110.0, 10.0, 'Take Profit')
        with lock:
            out.append(res)

    threads = [threading.Thread(target=work) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    booked = _delta(before, _daily(env.db))
    assert booked[0] == 1 and booked[1] == 1 and booked[3] == 10.0, booked
    assert {r['pnl'] for r in out} == {10.0}


def test_a_refused_close_leaves_the_row_open(env):
    """The non-finite guard must still win: no ledger row, still OPEN."""
    uid = env.db.create_user('race3@test.local', 'password-x1', 'Race')['user_id']
    trade = _open_trade(env.db, uid)
    before = _daily(env.db)
    assert env.db.close_trade(trade['id'], float('nan'), -5.0, 'Stop Loss') is None
    assert _delta(before, _daily(env.db)) == (0.0, 0.0, 0.0, 0.0)
    with env.db.engine.connect() as c:
        status = c.execute(text('SELECT status FROM trades WHERE id = :i'),
                           {'i': trade['id']}).scalar()
    assert status == 'OPEN'


def test_a_paper_close_never_touches_the_real_ledger(env):
    uid = env.db.create_user('race4@test.local', 'password-x1', 'Race')['user_id']
    trade = _open_trade(env.db, uid, is_paper=True)
    before = _daily(env.db)
    _race(env.db, trade['id'], n=3)
    assert _delta(before, _daily(env.db)) == (0.0, 0.0, 0.0, 0.0)


def test_a_second_promotion_never_rewrites_an_open_position(env):
    """A restart that re-reads the same fill must not resize a live position.

    `promote_pending` used to write entry_price/amount unconditionally, so a
    second look at one order (a lost response, an overlapping reconciliation)
    replaced the position's size and price with whatever the stale read
    reported - on a real account that means a stop sized for a different
    position than the one the exchange holds.
    """
    uid = env.db.create_user('race5@test.local', 'password-x1', 'Race')['user_id']
    pending = env.db.create_pending({'user_id': uid, 'pair': 'ETH/USDT', 'side': 'LONG',
                                     'amount': 1.0, 'entry_price': 3000.0,
                                     'stop_loss': 2900.0, 'take_profit': 3200.0,
                                     'strategy': 'supply_demand', 'is_paper': True})
    first = env.db.promote_pending(pending['id'], 3001.0, 0.5)
    assert first and first['amount'] == 0.5 and first['entry_price'] == 3001.0
    second = env.db.promote_pending(pending['id'], 2990.0, 2.0)
    assert second is not None, 'a duplicate fill notice must still answer'
    assert second['amount'] == 0.5, 'the open position was resized by a stale fill'
    assert second['entry_price'] == 3001.0


def test_a_cancelled_order_never_becomes_a_position(env):
    uid = env.db.create_user('race6@test.local', 'password-x1', 'Race')['user_id']
    pending = env.db.create_pending({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                                     'amount': 1.0, 'entry_price': 100.0,
                                     'stop_loss': 95.0, 'take_profit': 110.0,
                                     'strategy': 'supply_demand', 'is_paper': True})
    assert env.db.cancel_pending(pending['id'], 'TTL Expired') is True
    assert env.db.promote_pending(pending['id'], 100.0, 1.0) is None
    with env.db.engine.connect() as c:
        status = c.execute(text('SELECT status FROM trades WHERE id = :i'),
                           {'i': pending['id']}).scalar()
    assert status == 'CANCELLED'


def test_a_fill_and_a_cancellation_cannot_both_win(env):
    """The dangerous overlap: a cycle promotes the resting order while another
    cancels it. Whatever the order of arrival, the row must end in ONE state,
    and a cancelled row must never be the one holding a live position."""
    uid = env.db.create_user('race7@test.local', 'password-x1', 'Race')['user_id']
    pending = env.db.create_pending({'user_id': uid, 'pair': 'SOL/USDT', 'side': 'LONG',
                                     'amount': 1.0, 'entry_price': 50.0,
                                     'stop_loss': 47.0, 'take_profit': 56.0,
                                     'strategy': 'supply_demand', 'is_paper': True})
    results = {}
    barrier = threading.Barrier(2)

    def promote():
        barrier.wait(timeout=10)
        results['promote'] = env.db.promote_pending(pending['id'], 50.0, 1.0)

    def cancel():
        barrier.wait(timeout=10)
        results['cancel'] = env.db.cancel_pending(pending['id'], 'TTL Expired')

    threads = [threading.Thread(target=promote), threading.Thread(target=cancel)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    with env.db.engine.connect() as c:
        status = c.execute(text('SELECT status FROM trades WHERE id = :i'),
                           {'i': pending['id']}).scalar()
    assert status in ('OPEN', 'CANCELLED')
    if status == 'OPEN':
        assert results['promote'] is not None
        assert results['cancel'] is False, 'a cancellation was reported for a filled order'
    else:
        assert results['promote'] is None


# ── MariaDB: the same guarantees on the real dialect ────────────────────────
# Skipped unless STAGING_DATABASE_URL is set (like tests/test_mariadb_staging).
# MariaDB is where the read-then-write race was actually dangerous: two
# engine processes (loop + restart reconciliation) can hold separate
# transactions, and an app-level `if status == 'CLOSED'` cannot see the other
# one. The conditional UPDATE must close it there too.
import os

import pytest


@pytest.mark.skipif(not os.environ.get('STAGING_DATABASE_URL'),
                    reason='STAGING_DATABASE_URL not set')
def test_a_concurrent_close_is_booked_once_on_mariadb():
    from database.db_handler import DBHandler
    db = DBHandler(os.environ['STAGING_DATABASE_URL'])
    import uuid
    uid = db.create_user(f'mdb{uuid.uuid4().hex[:8]}@test.local',
                         'password-x1', 'M')['user_id']
    trade = db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                          'amount': 1.0, 'entry_price': 100.0, 'stop_loss': 95.0,
                          'take_profit': 110.0, 'strategy': 'supply_demand',
                          'is_paper': False})
    before = _daily(db)
    results = _race(db, trade['id'], n=6)
    booked = _delta(before, _daily(db))
    assert all(r is not None for r in results), results
    assert booked[0] == 1, f'duplicate settlement on MariaDB: {booked}'
    assert booked[2] == 1
    assert len({r['pnl'] for r in results}) == 1
