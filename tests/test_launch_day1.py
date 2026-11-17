"""Public-launch Day 1 regressions (dashboard only - no engine code involved):

  B1  /billing shows the account's real subscription, history and the
      configured payment details; no sample values; Redeem is wired.
  B2  /settings never sends platform config.yaml to a subscriber.
  B3  no endpoint restarts the engine with a raw systemctl call.
  B4  "Closed today" is chosen by EXIT time, not entry time.
  B5  /api/resting_orders lists the caller's own live PENDING entries.
  B7  admin Platform Pause control: admin-only, typed confirmation,
      the real /api/control API.

Each test makes its own users and uniquely named pairs, so it neither
depends on nor disturbs the shared fixtures in the other test modules.
"""
import pathlib
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'dashboard' / 'templates'
JS = ROOT / 'dashboard' / 'static' / 'js'


# --------------------------------------------------------------- helpers
def new_user(env, trial_days=7, **settings):
    res = env.db.create_user(f'd1{uuid.uuid4().hex[:10]}@test.local', 'password-x1', 'Day One',
                             trial_days=trial_days)
    assert res['ok'], res
    uid = res['user_id']
    env.db.update_user_settings(uid, paper_mode=False, **settings)
    return uid


def add_trade(env, uid, pair, status, entry_time, exit_time=None, paper=False, **kw):
    from database.models import Trade
    s = env.db.get_session()
    try:
        t = Trade(user_id=uid, pair=pair, side=kw.pop('side', 'LONG'),
                  amount=kw.pop('amount', 10.0), entry_price=kw.pop('entry_price', 1.0),
                  status=status, is_paper=paper, entry_time=entry_time, exit_time=exit_time,
                  strategy=kw.pop('strategy', 'supply_demand_v2'), **kw)
        s.add(t)
        s.commit()
        return t.id
    finally:
        env.db.Session.remove()


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def today0():
    return utcnow().replace(hour=0, minute=0, second=0, microsecond=0)


def main_html(resp):
    html = resp.get_data(as_text=True)
    return html.split('<main', 1)[1].split('</main>', 1)[0] if '<main' in html else html


# =============================================================== B1 billing
FAKES = ('TRADER2026', '#8942189', 'Sep 15, 2026', 'Sep 09, 2026', '5 days remaining',
         'Pro Trader', 'demonstration', 'mockup', '422468771', 'KARIS_SK')


def test_billing_shows_the_accounts_real_subscription(env, client_for):
    uid = new_user(env, trial_days=7)
    sub = env.db.active_subscription(uid)
    body = main_html(client_for(uid).get('/billing'))
    assert 'Free trial' in body
    assert sub['expires_at'].strftime('%b %d, %Y') in body
    assert f"{sub['days_left']} day" in body
    for fake in FAKES:
        assert fake not in body, fake


def test_billing_without_a_subscription_says_so(env, client_for):
    uid = new_user(env, trial_days=0)
    env.db.set_meta(f'emailok:{uid}', 'test')      # billing is for verified accounts
    resp = client_for(uid).get('/billing')
    assert resp.status_code == 200
    body = main_html(resp)
    assert 'No active subscription' in body
    assert 'No subscription history yet.' in body


def test_billing_payment_details_come_from_config(env, client_for, monkeypatch):
    uid = new_user(env)
    monkeypatch.setattr(env.mod.ConfigWriter, 'load_config', lambda self: {
        'payment': {'binance_pay_id': '987654321', 'binance_name': 'TEST PAYEE', 'amount_usd': 35}})
    body = main_html(client_for(uid).get('/billing'))
    assert '987654321' in body and 'TEST PAYEE' in body
    assert '$35 in USDT' in body          # the price is what config.yaml says the owner charges


def test_billing_without_payment_config_shows_no_pay_id(env, client_for, monkeypatch):
    uid = new_user(env)
    monkeypatch.setattr(env.mod.ConfigWriter, 'load_config', lambda self: {})
    body = main_html(client_for(uid).get('/billing'))
    assert 'Binance Pay ID' not in body
    assert 'Payment details are not published yet' in body


def test_billing_history_is_the_callers_own_and_hides_admin_notes(env, client_for):
    me, other = new_user(env), new_user(env)
    env.db.grant_subscription(other, 'monthly', 30, 20.0, notes='internal-note-xyz')
    mine = main_html(client_for(me).get('/billing'))
    theirs = main_html(client_for(other).get('/billing'))
    assert 'internal-note-xyz' not in mine and 'internal-note-xyz' not in theirs
    assert '$20.00' in theirs and '$20.00' not in mine
    other_email = env.db.get_user(other)['email']
    assert other_email not in mine


def test_billing_redeem_is_wired_to_the_real_api(env, client_for):
    uid = new_user(env)
    body = main_html(client_for(uid).get('/billing'))
    assert 'readonly' not in body                       # the old fixed sample code
    page = client_for(uid).get('/billing').get_data(as_text=True)
    assert "VE.api.post('/api/redeem'" in page
    assert 'alert(' not in (TEMPLATES / 'billing.html').read_text(encoding='utf-8')

    code = 'D1' + uuid.uuid4().hex[:6].upper()
    env.db.create_coupon(code, kind='free_days', value=10, plan='monthly')
    before = env.db.active_subscription(uid)['expires_at']
    r = client_for(uid).post('/api/redeem', json={'code': code})
    assert r.status_code == 200 and r.get_json()['success'] is True
    after = env.db.active_subscription(uid)['expires_at']
    assert after > before
    assert after.strftime('%b %d, %Y') in main_html(client_for(uid).get('/billing'))


# ============================================================== B2 settings
def test_settings_never_sends_platform_config_to_a_subscriber(env, client_for):
    uid = new_user(env)
    resp = client_for(uid).get('/settings')
    assert resp.status_code == 200
    page = resp.get_data(as_text=True)
    for leak in ('GLOBAL CONFIGURATION', 'id="tradingPairs"', 'BTC/USDT, ETH/USDT', 'maxMarginUsage',
                 'id="slAtr"', 'id="riskPerTrade"', '/api/save_settings', '/api/price_check',
                 'Diagnostic Utilities', 'liveModal'):
        assert leak not in page, leak
    assert 'id="panelRisk"' in page                      # the user's OWN limits stay


def test_settings_still_shows_platform_config_to_the_admin(env, client_for):
    page = client_for(env.admin_id).get('/settings').get_data(as_text=True)
    assert 'Global configuration' in page
    assert 'BTC/USDT, ETH/USDT' in page
    assert 'Paper-engine setting' in page                # not mistaken for the live margin cap


def test_platform_config_endpoints_are_admin_only(env, client_for):
    uid = new_user(env)
    assert client_for(uid).get('/api/price_check?pair=BTC/USDT').status_code == 403
    assert client_for(uid).post('/api/save_settings', json={'timeframe': '1h'}).status_code == 403
    assert client_for(env.admin_id).get('/api/price_check?pair=BTC/USDT').status_code == 200


# =============================================================== B3 restart
def test_there_is_no_raw_restart_endpoint(env, client_for):
    assert client_for(env.admin_id).post('/api/restart_bot').status_code == 404
    assert client_for(env.alice_id).post('/api/restart_bot').status_code == 404


def test_dashboard_code_cannot_restart_the_engine():
    src = (ROOT / 'dashboard' / 'app.py').read_text(encoding='utf-8')
    assert 'subprocess' not in src
    for f in list(TEMPLATES.glob('*.html')) + list(JS.glob('*.js')):
        t = f.read_text(encoding='utf-8')
        assert 'restart_bot' not in t and 'restartBot' not in t, f.name


def test_admin_settings_has_no_restart_button(env, client_for):
    page = client_for(env.admin_id).get('/settings').get_data(as_text=True)
    assert 'Restart Bot' not in page


# ======================================================== B4 closed by exit
@pytest.fixture(scope='module')
def book(env):
    me, other = new_user(env), new_user(env)
    t0 = today0()
    ids = {
        'old_closed': add_trade(env, me, 'D1OLD/USDT', 'CLOSED', t0 - timedelta(days=3), t0 - timedelta(hours=2)),
        'carry_closed': add_trade(env, me, 'D1CARRY/USDT', 'CLOSED', t0 - timedelta(hours=5), utcnow()),
        'same_day': add_trade(env, me, 'D1SAME/USDT', 'CLOSED', max(t0, utcnow() - timedelta(minutes=5)), utcnow()),
        'open_old': add_trade(env, me, 'D1OPEN/USDT', 'OPEN', t0 - timedelta(days=4)),
        'pending': add_trade(env, me, 'D1PEND/USDT', 'PENDING', utcnow()),
        'cancelled': add_trade(env, me, 'D1CANC/USDT', 'CANCELLED', utcnow(), utcnow()),
        'paper_closed': add_trade(env, me, 'D1PAPER/USDT', 'CLOSED', t0 - timedelta(hours=6), utcnow(), paper=True),
        'other_closed': add_trade(env, other, 'D1OTHER/USDT', 'CLOSED', t0 - timedelta(hours=3), utcnow()),
    }
    return types.SimpleNamespace(me=me, other=other, ids=ids)


def _pairs(resp):
    assert resp.status_code == 200
    return {t['pair']: t['status'] for t in resp.get_json()}


def test_closed_today_is_chosen_by_exit_time(env, book, client_for):
    env.db.update_user_settings(book.me, paper_mode=False)
    got = _pairs(client_for(book.me).get('/api/trades'))
    assert got.get('D1CARRY/USDT') == 'CLOSED'           # opened yesterday, closed today: the fix
    assert got.get('D1SAME/USDT') == 'CLOSED'
    assert 'D1OLD/USDT' not in got                       # closed before today
    assert got.get('D1OPEN/USDT') == 'OPEN'              # open positions whatever their age
    assert 'D1PEND/USDT' not in got and 'D1CANC/USDT' not in got
    assert 'D1PAPER/USDT' not in got                     # real view: no paper rows
    assert 'D1OTHER/USDT' not in got                     # never another account's


def test_paper_view_uses_exit_time_too_and_stays_paper(env, book, client_for):
    env.db.update_user_settings(book.me, paper_mode=True, strategy_mode='supply_demand_v2')
    try:
        got = _pairs(client_for(book.me).get('/api/trades'))
        assert got.get('D1PAPER/USDT') == 'CLOSED'
        assert 'D1CARRY/USDT' not in got and 'D1OPEN/USDT' not in got
    finally:
        env.db.update_user_settings(book.me, paper_mode=False)


def test_trades_scope_admin_vs_user(env, book, client_for):
    env.db.update_user_settings(book.me, paper_mode=False)
    env.db.update_user_settings(book.other, paper_mode=False)
    assert 'D1CARRY/USDT' in _pairs(client_for(env.admin_id).get(f'/api/trades?user_id={book.me}'))
    widened = _pairs(client_for(book.other).get(f'/api/trades?user_id={book.me}'))
    assert 'D1CARRY/USDT' not in widened and 'D1OTHER/USDT' in widened


# ======================================================== B5 resting orders
@pytest.fixture(scope='module')
def resting(env):
    me, other, idle = new_user(env), new_user(env), new_user(env)
    add_trade(env, me, 'D1RESTA/USDT', 'PENDING', utcnow(), side='SHORT', amount=100.0,
              entry_price=0.5, stop_loss=0.55, take_profit=0.4, entry_order_id='7700112233')
    add_trade(env, me, 'D1RESTPAPER/USDT', 'PENDING', utcnow(), paper=True)
    add_trade(env, me, 'D1RESTOPEN/USDT', 'OPEN', utcnow())
    add_trade(env, other, 'D1RESTB/USDT', 'PENDING', utcnow(), entry_order_id='9900')
    return types.SimpleNamespace(me=me, other=other, idle=idle)


def _orders(resp):
    assert resp.status_code == 200, resp.status_code
    return {o['pair']: o for o in resp.get_json()['orders']}


def test_resting_orders_show_the_callers_live_pending_entries(env, resting, client_for):
    data = client_for(resting.me).get('/api/resting_orders').get_json()
    got = {o['pair']: o for o in data['orders']}
    assert set(got) == {'D1RESTA/USDT'}                  # not paper, not OPEN, not another account
    o = got['D1RESTA/USDT']
    assert (o['side'], o['status'], o['price'], o['amount']) == ('SHORT', 'PENDING', 0.5, 100.0)
    assert o['notional'] == 50.0
    assert (o['stop_loss'], o['take_profit'], o['order_id']) == (0.55, 0.4, '7700112233')
    assert o['placed_at']
    assert data['order_margin'] is None and data['order_margin_error'] == 'No exchange connected.'


def test_resting_orders_cross_user_isolation(env, resting, client_for):
    assert set(_orders(client_for(resting.other).get('/api/resting_orders'))) == {'D1RESTB/USDT'}
    widened = _orders(client_for(resting.other).get(f'/api/resting_orders?user_id={resting.me}'))
    assert 'D1RESTA/USDT' not in widened                 # a subscriber cannot widen the scope
    assert set(_orders(client_for(env.admin_id).get(f'/api/resting_orders?user_id={resting.me}'))) == {'D1RESTA/USDT'}


def test_resting_orders_require_login_and_empty_state(env, resting, client_for):
    assert env.app.test_client().get('/api/resting_orders').status_code == 401
    data = client_for(resting.idle).get('/api/resting_orders').get_json()
    assert data['orders'] == [] and data['order_margin_error'] is None   # no exchange call when empty


def test_resting_orders_are_listed_in_paper_mode_too(env, resting, client_for):
    env.db.update_user_settings(resting.me, paper_mode=True)
    try:
        data = client_for(resting.me).get('/api/resting_orders').get_json()
        assert data['paper'] is True and {o['pair'] for o in data['orders']} == {'D1RESTA/USDT'}
    finally:
        env.db.update_user_settings(resting.me, paper_mode=False)


def test_resting_orders_margin_comes_from_the_users_own_exchange(env, resting, client_for, monkeypatch):
    seen = []

    class FakeCcxt:
        def fetch_balance(self):
            return {'info': {'totalOpenOrderInitialMargin': '3.3067', 'totalWalletBalance': '50',
                             'availableBalance': '40', 'totalPositionInitialMargin': '1'}}

    from core.exchange_handler import ExchangeHandler

    def handler(client):
        h = types.SimpleNamespace(exchange=client, public_only=False)
        h.get_margin_snapshot = lambda **kw: ExchangeHandler.get_margin_snapshot(h, **kw)
        return h

    def fake_user_exchange(uid):
        seen.append(uid)
        return handler(FakeCcxt())
    monkeypatch.setattr(env.mod, '_user_exchange', fake_user_exchange)
    data = client_for(resting.me).get('/api/resting_orders').get_json()
    assert data['order_margin'] == 3.3067 and data['order_margin_error'] is None
    assert seen == [resting.me]                          # the caller's key, never the platform's

    class Broken:
        def fetch_balance(self):
            raise RuntimeError('binance says no: secret-ish detail')
    monkeypatch.setattr(env.mod, '_user_exchange', lambda uid: handler(Broken()))
    data = client_for(resting.me).get('/api/resting_orders').get_json()
    assert data['order_margin'] is None
    assert data['order_margin_error'] == 'Could not read margin from the exchange.'


def test_dashboard_renders_the_resting_orders_card(env, client_for):
    page = client_for(new_user(env)).get('/').get_data(as_text=True)
    assert 'id="cardOrd"' in page and 'id="ordRows"' in page
    src = (JS / 'dashboard.js').read_text(encoding='utf-8')
    assert "VE.api.get('/api/resting_orders')" in src


# ===================================================== B7 platform pause
def test_platform_pause_control_is_admin_only(env, client_for):
    uid = new_user(env)
    assert client_for(uid).get('/admin').status_code == 302
    assert client_for(uid).post('/api/control', json={'action': 'paused'}).status_code == 403
    assert env.db.get_bot_state() != 'paused'
    page = client_for(env.admin_id).get('/admin').get_data(as_text=True)
    assert 'id="platformControl"' in page and 'id="btnPlatform"' in page
    assert "typed: 'PAUSE'" in page                      # explicit typed confirmation
    assert "VE.api.post('/api/control'" in page          # the existing real control API
    for name in ('index.html', 'settings.html', 'mybot.html', 'billing.html'):
        assert '/api/control' not in (TEMPLATES / name).read_text(encoding='utf-8'), name


def test_platform_pause_and_resume_through_the_real_api(env, client_for):
    admin = client_for(env.admin_id)
    try:
        r = admin.post('/api/control', json={'action': 'paused'})
        assert r.status_code == 200 and r.get_json() == {'success': True, 'state': 'paused'}
        assert env.db.get_bot_state() == 'paused'
        page = admin.get('/admin').get_data(as_text=True)
        assert 'data-state="paused"' in page and 'Resume platform trading' in page
        with env.db.engine.connect() as c:
            acts = [x[0] for x in c.execute(text(
                "SELECT action FROM audit_log WHERE user_id = :u ORDER BY id DESC LIMIT 5"),
                {'u': env.admin_id})]
        assert 'platform_paused' in acts
        assert admin.post('/api/control', json={'action': 'nonsense'}).status_code == 400
        assert env.db.get_bot_state() == 'paused'
    finally:
        r = admin.post('/api/control', json={'action': 'running'})
    assert r.get_json() == {'success': True, 'state': 'running'}
    assert 'data-state="running"' in admin.get('/admin').get_data(as_text=True)
