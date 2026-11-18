"""Switch the admin account to another strategy, through the dashboard's own
endpoints - so every check the page applies applies here too: plan access,
no open positions left behind by the current strategy, real-money gates.

    venv/bin/python tools/admin_strategy.py supply_demand
    venv/bin/python tools/admin_strategy.py supply_demand --close-paper-first

--close-paper-first closes the open PAPER positions first, through the same
"Close all my positions" the page offers, priced from the live market. It
refuses on a real-money account: real positions are never closed from here.

Switching stops the bot (as on the page). If it was running on paper before,
it is started again on the new strategy through the same Start the page
uses; a real-money account is left stopped for the owner to start by hand.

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
    close_first = '--close-paper-first' in argv
    if close_first:
        argv.remove('--close-paper-first')
    if len(argv) != 1 or argv[0] not in STRATEGY_NAMES:
        print(f'usage: admin_strategy.py {{{"|".join(STRATEGY_NAMES)}}} [--close-paper-first]')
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
        row = c.execute(text('SELECT id FROM users WHERE LOWER(email) = :e'), {'e': email}).fetchone()
    if not row:
        print(f'No account for {email}.')
        return 2
    uid = row[0]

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
        return _switch(flask_app.test_client(), db, uid, email, want, session_version, close_first)
    finally:
        flask_app.config['WTF_CSRF_ENABLED'] = csrf_was


def _switch(client, db, uid, email, want, session_version, close_first=False):
    with client.session_transaction() as s:
        s['uid'] = uid
        s['sv'] = session_version(db, uid)

    before = db.get_user_settings(uid) or {}
    was = before.get('strategy_mode') or 'supply_demand_v2'
    running, paper = bool(before.get('bot_enabled')), bool(before.get('paper_mode'))
    print(f'{email}: {STRATEGY_NAMES.get(was, was)}, {"paper" if paper else "REAL MONEY"}, '
          f'bot {"running" if running else "stopped"}')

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
    if running and after.get('paper_mode') and not after.get('bot_enabled'):
        r = client.post('/api/my_bot', json={'action': 'start'})
        data = r.get_json(silent=True) or {}
        print('  bot started again on paper' if data.get('success') else
              f'  bot left stopped: {data.get("error") or f"HTTP {r.status_code}"}')
    elif running and not after.get('paper_mode'):
        print('  real-money account: left stopped - press Start on My Bot when ready')

    final = db.get_user_settings(uid) or {}
    print(f'Now: {STRATEGY_NAMES.get(final.get("strategy_mode"), final.get("strategy_mode"))}, '
          f'{"paper" if final.get("paper_mode") else "REAL MONEY"}, '
          f'bot {"running" if final.get("bot_enabled") else "stopped"}')
    return 0 if final.get('strategy_mode') == want else 1


if __name__ == '__main__':
    sys.exit(main())
