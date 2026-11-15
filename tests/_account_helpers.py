"""Small DB helpers shared by the exchange-credential and Gate.io admin tests."""
from sqlalchemy import text

from database.models import Trade


def actions(env, uid=None, like=None):
    with env.db.engine.connect() as c:
        if like is not None:
            rows = c.execute(text('SELECT action FROM audit_log WHERE detail LIKE :d ORDER BY id'),
                             {'d': like})
        else:
            rows = c.execute(text('SELECT action FROM audit_log WHERE user_id = :u ORDER BY id'),
                             {'u': uid})
        return [r[0] for r in rows]


def open_live_trade(env, uid):
    s = env.db.get_session()
    try:
        t = Trade(user_id=uid, pair='BTC/USDT', side='LONG', amount=0.01, entry_price=100.0,
                  status='OPEN', is_paper=False)
        s.add(t)
        s.commit()
        return t.id
    finally:
        env.db.Session.remove()


def close_trade(env, trade_id):
    with env.db.engine.connect() as c:
        c.execute(text("UPDATE trades SET status = 'CLOSED', pnl = 0 WHERE id = :i"), {'i': trade_id})
        c.commit()
