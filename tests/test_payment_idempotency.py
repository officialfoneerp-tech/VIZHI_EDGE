"""A payment is confirmed exactly once, and grants exactly one period.

`decide_payment` selected the pending row (`filter_by(id=..., status='pending')`)
and then flipped it in Python. Two admins - or one admin double-clicking a
slow page - both read `pending`, both proceeded, and both called
`grant_paid`: the customer's paid access advanced TWICE for one payment, and
the admin payment list showed two confirmed payments for one transfer.

A second confirmation also re-enters `grant_subscription`, which is itself a
read-then-write (it cancels the current active row and adds a new one from
its expiry), so the duplicate produced a duplicate ACTIVE subscription row as
well - two live entitlement rows for one month of money.

These tests drive the real dashboard function against a real database.
"""
import threading

import pytest
from sqlalchemy import text

from dashboard import accounts


def _pending_payment(db, uid, ref='TX-ONE'):
    """The row submit_payment() writes: notes start with 'payment '."""
    from database.models import Subscription
    session = db.get_session()
    try:
        row = Subscription(user_id=uid, plan=accounts.PAID_PLAN, status='pending',
                           started_at=accounts._utcnow(), expires_at=accounts._utcnow(),
                           amount=float(accounts.PRICE_USD), currency='USD',
                           notes=f'payment method=usdt network=bsc ref={ref}')
        session.add(row)
        session.commit()
        return row.id
    finally:
        db.Session.remove()


def _paid_days_left(db, uid):
    """Days of paid access left, measured on the entitlement itself.

    Not `paid_until` (which is empty before the first confirmed payment): the
    grant extends the EXISTING active entitlement, so the delta has to be
    measured where it is written."""
    with db.engine.connect() as c:
        expires = c.execute(text(
            "SELECT MAX(expires_at) FROM subscriptions "
            "WHERE user_id = :u AND status = 'active'"), {'u': uid}).scalar()
    if expires is None:
        return 0.0
    from datetime import datetime, timezone
    if isinstance(expires, str):
        expires = datetime.fromisoformat(expires)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return (expires - accounts._utcnow()).total_seconds() / 86400.0


def _active_subs(db, uid):
    with db.engine.connect() as c:
        return c.execute(text("SELECT COUNT(*) FROM subscriptions "
                              "WHERE user_id = :u AND status = 'active'"),
                         {'u': uid}).scalar()


def _user(env):
    import uuid
    uid = env.db.create_user(f'pay{uuid.uuid4().hex[:8]}@test.local',
                             'password-x1', 'Pay')['user_id']
    env.db.grant_subscription(uid, 'trial', 1, 0.0, 'trial')
    return uid


def test_two_admins_confirming_one_payment_grant_one_period(env):
    uid = _user(env)
    pid = _pending_payment(env.db, uid)
    before = _paid_days_left(env.db, uid)

    results, lock = [], threading.Lock()
    barrier = threading.Barrier(2)

    def confirm():
        barrier.wait(timeout=10)
        res = accounts.decide_payment(env.db, pid, 'confirm', actor_id=env.admin_id)
        with lock:
            results.append(res)

    threads = [threading.Thread(target=confirm) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    wins = [r for r in results if r.get('ok')]
    after = _paid_days_left(env.db, uid)
    print('BEFORE', before, 'AFTER', after, 'RESULTS', results)

    assert len(wins) == 1, f'one payment was confirmed {len(wins)} times: {results}'
    assert after - before == pytest.approx(accounts.PLAN_DAYS, abs=1.5), \
        f'one payment granted {after - before:.1f} days, expected {accounts.PLAN_DAYS}'
    assert _active_subs(env.db, uid) == 1, 'duplicate active subscription rows'
    with env.db.engine.connect() as c:
        status = c.execute(text('SELECT status FROM subscriptions WHERE id = :i'),
                           {'i': pid}).scalar()
    assert status == 'confirmed'


def test_a_confirmed_payment_cannot_be_rejected_afterwards(env):
    uid = _user(env)
    pid = _pending_payment(env.db, uid, ref='TX-TWO')
    assert accounts.decide_payment(env.db, pid, 'confirm', actor_id=env.admin_id)['ok']
    days = _paid_days_left(env.db, uid)
    res = accounts.decide_payment(env.db, pid, 'reject', actor_id=env.admin_id)
    assert res['ok'] is False
    assert _paid_days_left(env.db, uid) == pytest.approx(days)
    with env.db.engine.connect() as c:
        assert c.execute(text('SELECT status FROM subscriptions WHERE id = :i'),
                         {'i': pid}).scalar() == 'confirmed'


def test_a_rejected_payment_cannot_be_confirmed_afterwards(env):
    uid = _user(env)
    pid = _pending_payment(env.db, uid, ref='TX-THREE')
    before = _paid_days_left(env.db, uid)
    assert accounts.decide_payment(env.db, pid, 'reject', actor_id=env.admin_id)['ok']
    res = accounts.decide_payment(env.db, pid, 'confirm', actor_id=env.admin_id)
    assert res['ok'] is False
    assert _paid_days_left(env.db, uid) == pytest.approx(before)


def test_a_second_sequential_confirmation_is_refused(env):
    uid = _user(env)
    pid = _pending_payment(env.db, uid, ref='TX-FOUR')
    assert accounts.decide_payment(env.db, pid, 'confirm', actor_id=env.admin_id)['ok']
    days = _paid_days_left(env.db, uid)
    second = accounts.decide_payment(env.db, pid, 'confirm', actor_id=env.admin_id)
    assert second['ok'] is False
    assert _paid_days_left(env.db, uid) == pytest.approx(days)
