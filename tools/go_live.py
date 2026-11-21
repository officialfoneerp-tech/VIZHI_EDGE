"""Put one account on real money and start its bot - the owner's decision,
carried out through the dashboard's own endpoints so every check the pages
apply applies here too.

    venv/bin/python tools/go_live.py --account sri            # report only
    venv/bin/python tools/go_live.py --account sri --apply    # act

--account matches one account by email or name (case-insensitive, part of
it is enough); more than one match, or the admin account, is refused.

Report: strategy, mode, bot, SAFE state, risk limits, exchange and whether
its real-money trading is switched on, the live futures balance read with
the account's own key (read-only), open and resting positions, Live
approval, and whether the strategy may trade real money. Any blocker stops
--apply before anything changes.

--apply: approves Live for the account (as the admin, through the admin
decision endpoint) if it is not already allowed, switches it to real money
(/api/set_mode - which itself refuses on open paper positions, an
unverified key, a disabled exchange), then starts the bot (/api/my_bot -
which refuses in SAFE mode or on a strategy not cleared for real money).

Exit 0: done (or, without --apply, nothing blocks). 1: blocked. 2: cannot run.
"""
import argparse
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


MIN_WALLET_USDT = 1.0


def mask(email):
    name, _, dom = (email or '').partition('@')
    return f'{name[:3]}…@{dom}' if dom else (email or '-')


def _client(app, db, uid):
    from dashboard.auth import session_version
    c = app.test_client()
    with c.session_transaction() as s:
        s['uid'] = uid
        s['sv'] = session_version(db, uid)
    return c


def main(argv=None, db=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--account', required=True)
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args(argv)
    query = args.account.strip().lower()
    if len(query) < 2:
        print('--account needs at least 2 characters')
        return 2

    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    admin_email = (os.environ.get('ADMIN_EMAIL') or 'sk@vizhi.me').strip().lower()
    if db is None:
        url = os.environ.get('DATABASE_URL')
        if not url:
            print('DATABASE_URL is not set in .env')
            return 2
        from database.db_handler import DBHandler
        db = DBHandler(url)

    from sqlalchemy import text
    with db.engine.connect() as c:
        rows = c.execute(text("SELECT id, email, name, role FROM users "
                              "WHERE LOWER(email) LIKE :q OR LOWER(COALESCE(name, '')) LIKE :q"),
                         {'q': f'%{query}%'}).fetchall()
        admin = c.execute(text('SELECT id FROM users WHERE LOWER(email) = :e'), {'e': admin_email}).fetchone()
    if len(rows) != 1:
        print(f'{len(rows)} accounts match "{args.account}" - need exactly one:')
        for r in rows[:10]:
            print(f'  #{r[0]} {mask(r[1])} ({r[2] or "-"})')
        return 2
    uid, email, name, role = rows[0]
    if role == 'admin' or (admin and admin[0] == uid):
        print('That is the admin account - this tool is for another account.')
        return 2
    if not admin:
        print(f'No admin account {admin_email}.')
        return 2

    from dashboard import app as dash
    from dashboard import accounts as acct
    if dash.db_instance is None:
        import yaml
        from core.exchange_handler import ExchangeHandler
        with open(ROOT / 'config.yaml') as f:
            dash.wire(db=db, password=None, exchange=ExchangeHandler(yaml.safe_load(f)))
    app = dash.app
    csrf_was = app.config.get('WTF_CSRF_ENABLED', True)
    app.config['WTF_CSRF_ENABLED'] = False      # these in-process clients only, not the live site
    try:
        return _run(dash, acct, db, app, uid, email, name, admin[0], args.apply)
    finally:
        app.config['WTF_CSRF_ENABLED'] = csrf_was


def _mask_emails(line):
    """The engine log names accounts by email; a workflow log is no place for one."""
    import re
    return re.sub(r'([A-Za-z0-9._%+-]{1,3})[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+)', r'\1…@\2', line)


def _engine_lines(uid, path=None, n=15, exchange=None):
    """The engine's latest log lines about this account, and about its
    exchange's market data when it is not the platform's (read-only)."""
    import re
    log = pathlib.Path(path or ROOT / 'logs/bot.log')
    if not log.exists():
        return
    with open(log, 'rb') as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 3_000_000))
        text = f.read().decode('utf-8', 'replace').splitlines()
    mine = re.compile(rf'\[user {int(uid)}\]')
    lines = [l for l in text if mine.search(l)]
    print(f'== Engine log, last {min(n, len(lines))} line(s) for this account')
    for l in lines[-n:]:
        print('  ' + _mask_emails(l)[:220])
    if exchange:
        venue = re.compile(rf'(Universe|Market data) for {re.escape(exchange)}\b|{re.escape(exchange)}.*(WARNING|ERROR)|'
                           rf'(WARNING|ERROR).*{re.escape(exchange)}', re.I)
        vl = [l for l in text if venue.search(l)]
        print(f'== Engine log, last {min(6, len(vl))} line(s) about {exchange} market data')
        for l in vl[-6:]:
            print('  ' + _mask_emails(l)[:220])


def _protection(dash, app, uid, trades):
    """Each real open trade: its stop and target as stored, and whether the
    exchange really holds that stop / target order and the position - read
    with the account's own key, nothing placed or changed."""
    try:
        with app.app_context():
            ex = dash._user_exchange(uid)
        # ccxt names a perpetual 'WLFI/USDT:USDT'; trade rows say 'WLFI/USDT'
        positions = {str(p.get('symbol') or '').split(':')[0]: p for p in (ex.fetch_positions_cached(0) or [])}
        lister = getattr(ex, 'fetch_account_trigger_orders', None)
        triggers = {o.get('algoId') for o in (lister() or [])} if callable(lister) else None
    except Exception as e:
        print(f'  exchange protection check failed ({type(e).__name__}) - check it on the exchange')
        return
    for t in trades:
        pos = positions.get(t.pair)
        size = (pos or {}).get('contracts') or abs(float(((pos or {}).get('info') or {}).get('positionAmt') or 0))
        def held(oid):
            if not oid:
                return 'NOT SET'
            if triggers is None:
                return 'set (not verifiable on this exchange from here)'
            return 'on the exchange' if oid in triggers else 'MISSING on the exchange'
        print(f'  {t.pair} {t.side} {t.amount} @ {t.entry_price}: stop {t.stop_loss} [{held(t.stop_order_id)}], '
              f'target {t.take_profit} [{held(t.tp_order_id)}], exchange position '
              f'{"size " + str(size) if pos else "NOT FOUND"}')


def _run(dash, acct, db, app, uid, email, name, admin_id, apply):
    from core import exchange_credentials as xcred
    user = db.get_user(uid) or {'id': uid, 'role': 'user'}
    st = db.get_user_settings(uid) or {}
    strat = st.get('strategy_mode') or 'supply_demand_v2'
    blockers = []

    print(f'== Account #{uid} {mask(email)} ({name or "-"})')
    print(f'  strategy {dash.STRATEGIES.get(strat, {}).get("label", strat)}, '
          f'{"PAPER" if st.get("paper_mode") else "REAL MONEY"}, bot {"running" if st.get("bot_enabled") else "stopped"}, '
          f'health {st.get("health_status") or "READY"}')
    print(f'  risk limits: {st.get("risk_per_trade_percent")}% per trade, max {st.get("max_open_trades")} open, '
          f'daily loss limit {st.get("daily_loss_limit_percent")}%')
    if st.get('health_status') == 'SAFE':
        blockers.append(f'SAFE mode ({st.get("safe_mode_reason") or "no reason recorded"}) - clear it first')

    with app.test_request_context():
        block = dash._strategy_block(user, strat, True)
    if block:
        blockers.append(f'strategy: {block["message"]}')

    cred = xcred.active_connection(db, uid)
    if not cred or not st.get('api_key_enc'):
        blockers.append('no exchange key connected')
    elif not st.get('api_verified'):
        blockers.append('the exchange key has not passed verification - reconnect it')
    else:
        ex_label = xcred.label(cred['exchange'])
        live_on = dash._exchange_live_enabled(cred['exchange'], dash.ConfigWriter().load_config())
        print(f'  exchange {ex_label}: real-money trading {"switched on" if live_on else "OFF on this platform"}')
        if not live_on:
            blockers.append(f'{ex_label} real-money trading is not switched on for the platform')
        try:
            with app.app_context():
                ex = dash._user_exchange(uid)
            snap = ex.get_margin_snapshot(require_positive=False) if ex else None
            wallet = (snap or {}).get('wallet')
            avail = (snap or {}).get('available')
            print(f'  futures wallet {wallet} USDT, available {avail} USDT (read with the account\'s own key)')
            # Dust is empty too: 1e-08 USDT left after a withdrawal is not a
            # balance any order could be sized from.
            if not snap or not wallet or float(wallet) < MIN_WALLET_USDT:
                blockers.append(f'the futures wallet holds under {MIN_WALLET_USDT:g} USDT - fund it first')
        except Exception as e:
            blockers.append(f'could not read the balance with this key ({type(e).__name__})')

    paper_open = [t for t in db.get_open_trades(uid, include_paper=True) if getattr(t, 'is_paper', False)]
    live_open = db.get_open_trades(uid)
    print(f'  open positions: {len(paper_open)} paper, {len(live_open)} real')
    if live_open:
        _protection(dash, app, uid, live_open)
    if paper_open and st.get('paper_mode'):
        blockers.append(f'{len(paper_open)} open paper position(s) ({", ".join(sorted({t.pair for t in paper_open})[:5])}) '
                        '- close them before switching')

    resting = [t for t in db.get_pending_trades(user_id=uid) if not getattr(t, 'is_paper', False)]
    print(f'  resting live entry orders: {len(resting)}'
          + (f' ({", ".join(sorted({t.pair for t in resting})[:5])})' if resting else ''))
    live = acct.live_state(db, user)
    print(f'  Live approval: {"allowed (" + live["reason"] + ")" if live["allowed"] else live["status"]}')
    _engine_lines(uid, exchange=(cred or {}).get('exchange'))

    print('== Verdict')
    if blockers:
        for b in blockers:
            print(f'  BLOCKED: {b}')
        return 1
    print('  nothing blocks real money' + ('' if apply else ' (report only - nothing changed)'))
    if not apply:
        return 0

    print('== Applying')
    if not live['allowed']:
        r = _client(app, db, admin_id).post('/api/admin/accounts/decide',
                                            json={'kind': 'live', 'id': uid, 'action': 'approve',
                                                  'note': 'owner decision (server workflow)'})
        data = r.get_json(silent=True) or {}
        if not data.get('success'):
            print(f'  STOPPED: Live approval refused: {data.get("error") or r.status_code}')
            return 1
        print('  Live approved by the admin')
    me = _client(app, db, uid)
    if (db.get_user_settings(uid) or {}).get('paper_mode'):
        r = me.post('/api/set_mode', json={'mode': 'real'})
        data = r.get_json(silent=True) or {}
        if not data.get('success'):
            print(f'  STOPPED: switch to real money refused: {data.get("error") or r.status_code}')
            return 1
        print('  switched to REAL MONEY')
    r = me.post('/api/my_bot', json={'action': 'start'})
    data = r.get_json(silent=True) or {}
    if not data.get('success'):
        print(f'  STOPPED: start refused: {data.get("error") or r.status_code} (account is on real money, bot stopped)')
        return 1
    final = db.get_user_settings(uid) or {}
    print(f'Now: {dash.STRATEGIES.get(final.get("strategy_mode") or strat, {}).get("label")}, '
          f'{"PAPER" if final.get("paper_mode") else "REAL MONEY"}, bot {"running" if final.get("bot_enabled") else "stopped"}')
    return 0 if (final.get('bot_enabled') and not final.get('paper_mode')) else 1


if __name__ == '__main__':
    sys.exit(main())
