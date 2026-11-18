"""Switch an account to another strategy, through the dashboard's own
endpoints - so every check the page applies applies here too: plan access,
no open positions left behind by the current strategy, real-money gates.

    venv/bin/python tools/admin_strategy.py supply_demand
    venv/bin/python tools/admin_strategy.py supply_demand --close-paper-first
    venv/bin/python tools/admin_strategy.py supply_demand --account sri --restart-real

--account picks one account by email or name (one match only; default: the
admin). It refuses while the current strategy has a resting real-money
entry order, as well as an open position: either would be left with no
strategy managing it.

--close-paper-first closes the open PAPER positions first, through the same
"Close all my positions" the page offers, priced from the live market. It
refuses on a real-money account: real positions are never closed from here.

Switching stops the bot (as on the page). If it was running on paper before,
it is started again on the new strategy through the same Start the page
uses. A real-money account is left stopped for the owner to start by hand,
unless --restart-real (the owner's instruction) is given: then it is started
through that same Start, with its real-money checks.

Exit 0: on the strategy now. 1: refused (the reason is printed). 2: cannot run.
"""
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

STRATEGY_NAMES = {'supply_demand': 'Supply & Demand', 'supply_demand_v2': 'Supply & Demand V2',
                  'adaptive': 'Adaptive'}


def main(argv=None, db=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    flags = {}
    for flag in ('--close-paper-first', '--restart-real'):
        flags[flag] = flag in argv
        if flags[flag]:
            argv.remove(flag)
    account = None
    if '--account' in argv:
        i = argv.index('--account')
        if i + 1 >= len(argv):
            print('--account needs a value'); return 2
        account = argv[i + 1].strip().lower()
        del argv[i:i + 2]
        if len(account) < 2:
            print('--account needs at least 2 characters'); return 2
    if len(argv) != 1 or argv[0] not in STRATEGY_NAMES:
        print(f'usage: admin_strategy.py {{{"|".join(STRATEGY_NAMES)}}} [--account X] '
              f'[--close-paper-first] [--restart-real]')
        return 2
    want = argv[0]
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    email = (os.environ.get('ADMIN_EMAIL') or 'sk@vizhi.me').strip().lower()
    if db is None:
        url = os.environ.get('DATABASE_URL')
        if not url:
            print('DATABASE_URL is not set in .env')
            return 2
        from database.db_handler import DBHandler
        db = DBHandler(url)

    from sqlalchemy import text
    with db.engine.connect() as c:
        if account:
            rows = c.execute(text("SELECT id, email FROM users WHERE LOWER(email) LIKE :q "
                                  "OR LOWER(COALESCE(name, '')) LIKE :q"), {'q': f'%{account}%'}).fetchall()
            if len(rows) != 1:
                print(f'{len(rows)} accounts match "{account}" - need exactly one.')
                return 2
            row = rows[0]
            email = row[1]
        else:
            row = c.execute(text('SELECT id FROM users WHERE LOWER(email) = :e'), {'e': email}).fetchone()
    if not row:
        print(f'No account for {email}.')
        return 2
    uid = row[0]
    name, _, dom = (email or '').partition('@')
    shown = f'{name[:3]}…@{dom}' if account else email

    from dashboard import app as dash
    from dashboard.auth import session_version
    if dash.db_instance is None:
        # The platform client, as the web process has it: public prices, so
        # a paper position closes at the market, not at its entry price.
        import yaml
        from core.exchange_handler import ExchangeHandler
        with open(ROOT / 'config.yaml') as f:
            exchange = ExchangeHandler(yaml.safe_load(f))
        dash.wire(db=db, password=None, exchange=exchange)
    flask_app = dash.app
    csrf_was = flask_app.config.get('WTF_CSRF_ENABLED', True)
    flask_app.config['WTF_CSRF_ENABLED'] = False      # this in-process client only, not the live site
    try:
        return _switch(flask_app.test_client(), db, uid, shown, want, session_version,
                       flags['--close-paper-first'], flags['--restart-real'])
    finally:
        flask_app.config['WTF_CSRF_ENABLED'] = csrf_was


def _switch(client, db, uid, email, want, session_version, close_first=False, restart_real=False):
    with client.session_transaction() as s:
        s['uid'] = uid
        s['sv'] = session_version(db, uid)

    before = db.get_user_settings(uid) or {}
    was = before.get('strategy_mode') or 'supply_demand_v2'
    running, paper = bool(before.get('bot_enabled')), bool(before.get('paper_mode'))
    print(f'{email}: {STRATEGY_NAMES.get(was, was)}, {"paper" if paper else "REAL MONEY"}, '
          f'bot {"running" if running else "stopped"}')

    resting = [t for t in db.get_pending_trades(user_id=uid)
               if not getattr(t, 'is_paper', False)
               and (getattr(t, 'strategy', None) or 'supply_demand_v2') == was]
    if resting and was != want:
        print(f'REFUSED: {len(resting)} resting real-money entry order(s) from the current strategy '
              f'({", ".join(sorted({t.pair for t in resting})[:5])}) - only it can manage a fill.')
        return 1

    if close_first and was != want:
        if not paper:
            print('REFUSED: a real-money account - its positions are never closed from here.')
            return 1
        open_rows = db.open_positions_for(uid, was, True)
        if open_rows:
            r = client.post('/api/my_close_all', json={})
            data = r.get_json(silent=True) or {}
            if not data.get('success') or data.get('failed_count'):
                print(f'REFUSED: could not close every paper position: '
                      f'{data.get("error") or data}')
                return 1
            print(f'  closed {data.get("closed_count", 0)} paper position(s) at market: '
                  + ', '.join(sorted({p["pair"] for p in open_rows})))

    r = client.post('/api/set_strategy', json={'strategy': want})
    data = r.get_json(silent=True) or {}
    if not data.get('success'):
        print(f'REFUSED: {data.get("error") or data.get("message") or f"HTTP {r.status_code}"}')
        return 1
    print(f'  {data.get("message")}')

    after = db.get_user_settings(uid) or {}
    real = not after.get('paper_mode')
    if running and not after.get('bot_enabled') and (not real or restart_real):
        r = client.post('/api/my_bot', json={'action': 'start'})
        data = r.get_json(silent=True) or {}
        where = 'on REAL MONEY' if real else 'on paper'
        print(f'  bot started again {where}' if data.get('success') else
              f'  bot left stopped: {data.get("error") or f"HTTP {r.status_code}"}')
    elif running and real and not after.get('bot_enabled'):
        print('  real-money account: left stopped - press Start on My Bot when ready')

    final = db.get_user_settings(uid) or {}
    print(f'Now: {STRATEGY_NAMES.get(final.get("strategy_mode"), final.get("strategy_mode"))}, '
          f'{"paper" if final.get("paper_mode") else "REAL MONEY"}, '
          f'bot {"running" if final.get("bot_enabled") else "stopped"}')
    return 0 if final.get('strategy_mode') == want else 1


if __name__ == '__main__':
    sys.exit(main())
