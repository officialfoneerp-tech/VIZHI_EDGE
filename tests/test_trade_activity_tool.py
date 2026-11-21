"""tools/trade_activity.py: an account's recent trades and entry checks,
next to the admin's - read-only, emails masked."""
import datetime
import uuid

from sqlalchemy import text

from tools import trade_activity


def _trade(db, uid, hours_ago, pair, status, pnl=None, paper=False):
    t = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(hours=hours_ago)
    with db.engine.begin() as c:
        c.execute(text("INSERT INTO trades (user_id, pair, side, amount, entry_price, exit_price, strategy, "
                       "is_paper, pnl, status, entry_time) VALUES (:u, :p, 'SHORT', 1, 2.0, :x, "
                       "'supply_demand', :paper, :pnl, :s, :t)"),
                  {'u': uid, 'p': pair, 'x': 1.9 if status == 'CLOSED' else None, 'paper': paper,
                   'pnl': pnl, 's': status, 't': t.strftime('%Y-%m-%d %H:%M:%S')})


def test_report_lists_the_window_and_compares_with_the_admin(env, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('ADMIN_EMAIL', 'admin@test.local')
    email = f'ta{uuid.uuid4().hex[:8]}@gmail.com'
    uid = env.db.create_user(email, 'password-x1', 'Tavi')['user_id']
    _trade(env.db, uid, 5, 'WLFI/USDT', 'CLOSED', pnl=0.42)
    _trade(env.db, uid, 2, 'QNT/USDT', 'PENDING')
    _trade(env.db, uid, 200, 'OLD/USDT', 'CLOSED', pnl=-1.0)          # outside the window
    _trade(env.db, env.admin_id, 3, 'DOGE/USDT', 'OPEN', paper=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    stamp = (now - datetime.timedelta(hours=1)).strftime('%Y-%m-%d %H:%M:%S')
    old = (now - datetime.timedelta(hours=100)).strftime('%Y-%m-%d %H:%M:%S')
    (tmp_path / 'bot.log').write_text(
        f'{old},000 [INFO] [user {uid}] V3.3.5 raw candidates: 9\n'
        f'{stamp},000 [INFO] [user {uid}] V3.3.5 raw candidates: 0\n'
        f'{stamp},100 [INFO] [user {uid}] V3.3.5 raw candidates: 2\n'
        f'{stamp},200 [INFO] [user {env.admin_id}] V3.3.5 raw candidates: 5\n')
    assert trade_activity.main(['--account', email.split('@')[0]], db=env.db,
                               log_path=tmp_path / 'bot.log') == 0
    out = capsys.readouterr().out
    assert email not in out and f'{email[:3]}…@gmail.com' in out
    mine = out[out.index(f'(#{uid})'):out.index('== admin')]
    assert 'WLFI/USDT' in mine and 'QNT/USDT' in mine and 'OLD/USDT' not in mine
    assert 'closed 1 (1 won, 0 lost, P&L 0.4200 USDT); open 0, resting 1' in mine
    assert 'entry checks in the engine log: 2, with a candidate 1, candidates 2' in mine
    admin = out[out.index('== admin'):]
    assert 'DOGE/USDT' in admin and 'paper' in admin and 'candidates 5' in admin


def test_needs_exactly_one_account(env, capsys):
    assert trade_activity.main(['--account', 'zz-no-such-account'], db=env.db) == 2
