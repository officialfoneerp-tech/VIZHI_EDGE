"""V19 Playwright CLI QA regression tests.

Reproduces the three user-visible defects found page-by-page in the isolated
synthetic environment (2026-12-16):
1. Paper dashboard chart summary showed Since-start from realised P&L while
   displaying mark-to-market equity.
2. Admin Accounts "Mark email verified" posted kind=verify to
   /api/admin/accounts/decide (400 Unknown decision kind) instead of the
   dedicated verify_email route.
3. Billing Request Live sent the first POST without the selected exchange,
   producing a 400 and a client-side retry instead of one clean request.
"""
from __future__ import annotations

import threading
import time

import pytest


pytest.importorskip('playwright.sync_api')


@pytest.fixture
def live_server(env):
    from werkzeug.serving import make_server
    srv = make_server('127.0.0.1', 0, env.app, threaded=True)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f'http://127.0.0.1:{srv.server_port}'
    finally:
        srv.shutdown()
        t.join(timeout=5)


@pytest.fixture
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)
        try:
            yield b
        finally:
            b.close()


def _login(page, base, email, password):
    page.goto(base + '/login', wait_until='networkidle')
    page.fill('#email', email)
    page.fill('#password', password)
    page.click('#submitBtn')
    page.wait_for_load_state('networkidle')


def test_paper_dashboard_since_start_matches_mtm_equity(
        env, live_server, browser, monkeypatch):
    from dashboard import accounts as acct
    email, pw = 'v19-paper-mtm@test.local', 'password-a1'
    uid = env.db.create_user(email, pw, 'V19 Paper')['user_id']
    acct.complete_verification(env.db, uid)
    env.db.update_user_settings(uid, paper_mode=True, strategy_mode='supply_demand',
                                bot_enabled=False, max_open_trades=3,
                                risk_per_trade_percent=2.0,
                                daily_loss_limit_percent=10.0)
    env.db.set_meta(f'legal_accepted:{uid}', env.mod.LEGAL_VERSION)
    # closed +8 realised, open 1 unit at 100 marked 110 => +10 unrealised.
    # TEST_CONFIG start equity is 250: realised 258, MTM 268 (+7.20%).
    row = env.db.log_trade({
        'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG', 'amount': 1.0,
        'entry_price': 100.0, 'stop_loss': 90.0, 'take_profit': 120.0,
        'strategy': 'supply_demand', 'is_paper': True, 'exchange': 'binance',
        'entry_atr': 1.0, 'zone_key': 'v19-reg-closed',
        'entry_reason': 'test', 'market_regime': 'UP',
    })
    env.db.close_trade(row['id'], 101.0, 8.0, 'Take Profit', fees=0.0)
    pending = env.db.create_pending({
        'user_id': uid, 'pair': 'ETH/USDT', 'side': 'LONG', 'amount': 1.0,
        'entry_price': 100.0, 'stop_loss': 90.0, 'take_profit': 120.0,
        'strategy': 'supply_demand', 'is_paper': True,
        'exchange': 'binance', 'entry_atr': 1.0, 'zone_key': 'v19-reg-open',
        'entry_reason': 'test', 'market_regime': 'UP',
    })
    env.db.promote_pending(pending['id'], 100.0, 1.0)
    monkeypatch.setattr(env.mod, 'cached_price',
                        lambda symbol, uid=None: 110.0)
    page = browser.new_page(viewport={'width': 1280, 'height': 900})
    try:
        _login(page, live_server, email, pw)
        page.wait_for_function(
            "() => (document.getElementById('eqSummary') || {}).innerText"
            " && document.getElementById('eqSummary').innerText.includes('Since start')")
        text = page.locator('#eqSummary').inner_text()
        assert 'Equity $268.00' in text, text
        assert 'Since start +7.20%' in text, text
        assert 'Open P&L +$10.00' in text, text
    finally:
        page.close()


def test_admin_mark_email_verified_uses_verify_endpoint(
        env, live_server, browser):
    from dashboard import accounts as acct
    email, pw = 'v19-unverified@test.local', 'password-a1'
    uid = env.db.create_user(email, pw, 'V19 Unverified')['user_id']
    assert not acct.email_verified(env.db, env.db.get_user(uid))
    page = browser.new_page(viewport={'width': 1280, 'height': 900})
    bad = []
    page.on('response', lambda r: bad.append((r.status, r.url))
            if '/api/admin/accounts/' in r.url and r.status >= 400 else None)
    try:
        _login(page, live_server, 'admin@test.local', 'adminpass123')
        page.goto(live_server + '/admin/accounts', wait_until='networkidle')
        sel = f'button[data-decide="verify"][data-id="{uid}"]'
        page.wait_for_selector(sel)
        page.click(sel)
        page.wait_for_load_state('networkidle')
        deadline = time.time() + 8
        while time.time() < deadline and not acct.email_verified(env.db, env.db.get_user(uid)):
            time.sleep(0.2)
        assert acct.email_verified(env.db, env.db.get_user(uid)), 'admin verify button did not verify the user'
        assert bad == [], f'verify button produced HTTP errors: {bad}'
    finally:
        page.close()


def test_billing_request_live_sends_exchange_in_one_clean_request(
        env, live_server, browser):
    from dashboard import accounts as acct
    email, pw = 'v19-live-request@test.local', 'password-a1'
    uid = env.db.create_user(email, pw, 'V19 Live Request')['user_id']
    acct.complete_verification(env.db, uid)
    env.db.set_meta(f'legal_accepted:{uid}', env.mod.LEGAL_VERSION)
    page = browser.new_page(viewport={'width': 1280, 'height': 900})
    calls = []
    def _on_response(r):
        if '/api/account/request_live' in r.url:
            calls.append((r.request.method, r.status, r.url))
    page.on('response', _on_response)
    try:
        _login(page, live_server, email, pw)
        page.goto(live_server + '/billing', wait_until='networkidle')
        page.wait_for_selector('#btnRequestLive')
        chosen = page.eval_on_selector('#exSelect', 'e => e.value') if page.locator('#exSelect').count() else None
        with page.expect_response(lambda r: '/api/account/request_live' in r.url,
                                  timeout=10000) as resp_info:
            page.click('#btnRequestLive')
        resp = resp_info.value
        assert resp.request.method == 'POST' and resp.status == 200, (resp.request.method, resp.status)
        time.sleep(0.5)
        assert len(calls) <= 1, f'expected one request_live POST, got {calls}'
        assert acct.selected_exchange(env.db, uid) == (chosen or 'binance')
        assert acct.live_state(env.db, env.db.get_user(uid))['status'] == acct.LIVE_REQUESTED
    finally:
        page.close()


def test_request_live_api_accepts_selected_exchange_in_same_post(
        env, client_for):
    from dashboard import accounts as acct
    email, pw = 'v19-live-api@test.local', 'password-a1'
    uid = env.db.create_user(email, pw, 'V19 Live API')['user_id']
    acct.complete_verification(env.db, uid)
    env.db.set_meta(f'legal_accepted:{uid}', env.mod.LEGAL_VERSION)
    c = client_for(uid)
    r = c.post('/api/account/request_live', json={'exchange': 'binance'})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()['success'] is True
    assert acct.selected_exchange(env.db, uid) == 'binance'
