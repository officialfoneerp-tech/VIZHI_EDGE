"""Regression tests for the security / correctness review (2026-11).

  1. Live access is enforced by the engine and by Start, not only by the
     mode switch: a revoked approval or a lapsed paid plan opens nothing new.
  2. An account with no saved strategy runs the dashboard's default.
  3. Emailed / Telegram links use PUBLIC_URL, never the request's Host.
  4. A failed key replacement keeps the previous connection (test lives in
     test_exchange_credentials.py).
  5. Verifying a Binance key never writes to the account (test_canonical_sync.py).
  6. The client IP comes only from the header nginx overwrites.
  7. A secret that does not decrypt is not handed on as the key.
  8. Verification grants the trial once.
  9. Admins cannot suspend, revoke or reset the owner or another admin.
"""
import json
import uuid

import pytest

from core import strategy_access as sa
from core.config_writer import ConfigWriter
from core.user_runtime import RuntimeRegistry


def new_user(env, role='user'):
    r = env.db.create_user(f'sr-{uuid.uuid4().hex[:10]}@test.local', 'password-x1', 'S')
    assert r['ok'], r
    uid = r['user_id']
    if role == 'admin':
        from sqlalchemy import text
        with env.db.engine.connect() as c:
            c.execute(text("UPDATE users SET role='admin' WHERE id=:i"), {'i': uid})
            c.commit()
    return uid


# ------------------------------------------------------- 1. Live access
class Meta:
    def __init__(self, store=None, fail=False):
        self.store, self.fail = dict(store or {}), fail

    def get_meta_many(self, keys):
        if self.fail:
            raise RuntimeError('db down')
        return {k: self.store.get(k) for k in keys}


def row(uid, role='user', sub=True, paper=False):
    return {'id': uid, 'role': role, 'sub_active': sub, 'status': 'active', 'bot_enabled': True,
            'api_connected': True, 'paper_mode': paper}


def test_live_map_matches_the_dashboard_rule():
    future, past = '2099-01-01T00:00:00+00:00', '2000-01-01T00:00:00+00:00'
    db = Meta({sa.live_key(2): json.dumps({'s': 'APPROVED'}),
               sa.live_key(3): json.dumps({'s': 'REVOKED'}),
               sa.paid_key(4): future, sa.paid_key(5): future, sa.paid_key(6): past})
    got = sa.live_map(db, [row(1, 'admin'), row(2), row(3), row(4), row(5, sub=False), row(6), row(7)])
    assert got == {1: True, 2: True, 3: False, 4: True, 5: False, 6: False, 7: False}


def test_live_map_fails_closed_to_admins_only():
    got = sa.live_map(Meta(fail=True), [row(1, 'admin'), row(2)])
    assert got == {1: True, 2: False}


def test_engine_gate_holds_real_entries_but_not_paper():
    reg = RuntimeRegistry.__new__(RuntimeRegistry)
    assert reg._can_enter(row(9), {9: False}) is False            # real money, no Live access
    assert reg._can_enter(row(9), {9: True}) is True
    assert reg._can_enter(row(9, paper=True), {9: False}) is True  # paper never needs it


def test_live_state_and_engine_agree(env):
    """dashboard/accounts.live_state and core.strategy_access.live_map are two
    copies of one rule; they must never drift apart."""
    from dashboard import accounts
    from sqlalchemy import text
    uids = [new_user(env) for _ in range(3)]
    env.db.set_meta(f'live:{uids[0]}', json.dumps({'s': 'APPROVED'}))
    env.db.set_meta(f'live:{uids[1]}', json.dumps({'s': 'REVOKED'}))
    roster = {u['id']: u for u in env.db.list_trading_roster()}
    engine = sa.live_map(env.db, [roster[u] for u in uids])
    for u in uids:
        user = env.db.get_user(u)
        assert accounts.live_state(env.db, user)['allowed'] == engine[u], u


def test_start_in_real_mode_needs_live_access(env, client_for, sd_live_switched_on):
    uid = new_user(env)
    env.db.update_user_settings(uid, paper_mode=False, api_key_enc='enc', strategy_mode='supply_demand',
                                bot_enabled=False)
    r = client_for(uid).post('/api/my_bot', json={'action': 'start'})
    assert r.status_code == 403 and r.get_json()['code'] == 'live_approval_required'
    assert not env.db.get_user_settings(uid).get('bot_enabled')
    env.db.set_meta(f'live:{uid}', json.dumps({'s': 'APPROVED'}))
    r = client_for(uid).post('/api/my_bot', json={'action': 'start'})
    assert r.status_code == 200 and env.db.get_user_settings(uid).get('bot_enabled')


def test_start_on_paper_needs_no_live_access(env, client_for):
    uid = new_user(env)
    env.db.update_user_settings(uid, paper_mode=True, strategy_mode='supply_demand', bot_enabled=False)
    assert client_for(uid).post('/api/my_bot', json={'action': 'start'}).status_code == 200


# ------------------------------------------------- 2. default strategy
def test_engine_default_strategy_is_the_dashboards():
    import pathlib
    import re
    src = (pathlib.Path(__file__).resolve().parents[1] / 'main.py').read_text(encoding='utf-8')
    assert re.search(r"^DEFAULT_STRATEGY = 'supply_demand_v2'$", src, re.M)
    assert "rt.settings.get('strategy_mode') or DEFAULT_STRATEGY" in src
    app_src = (pathlib.Path(__file__).resolve().parents[1] / 'dashboard/app.py').read_text(encoding='utf-8')
    assert "st.get('strategy_mode') or 'supply_demand_v2'" in app_src


# --------------------------------------------- 3. links never use Host
def test_reset_link_ignores_a_forged_host(env, client_for, monkeypatch):
    monkeypatch.setenv('PUBLIC_URL', 'https://app.example.test')
    target = new_user(env)
    # the request arrives on another host name (the test client's own);
    # the link must still be built from PUBLIC_URL, never from that Host
    r = client_for(env.admin_id).post('/admin/api/reset_password', json={'user_id': target})
    link = r.get_json()['link']
    assert link.startswith('https://app.example.test/reset-password?token=')
    assert 'localhost' not in link


def test_public_url_falls_back_to_the_request_host_when_unset(env, monkeypatch):
    from dashboard.security import public_base_url
    monkeypatch.delenv('PUBLIC_URL', raising=False)
    with env.app.test_request_context('/', base_url='http://dash.local'):
        assert public_base_url() == 'http://dash.local'
    monkeypatch.setenv('PUBLIC_URL', 'https://app.example.test/')
    with env.app.test_request_context('/', base_url='http://evil.example'):
        assert public_base_url() == 'https://app.example.test'


# --------------------------------------------------------- 6. client IP
def test_client_ip_ignores_headers_a_client_can_forge(env):
    from dashboard.security import client_ip
    with env.app.test_request_context('/', headers={'CF-Connecting-IP': '6.6.6.6',
                                                    'X-Forwarded-For': '7.7.7.7',
                                                    'X-Real-IP': '198.51.100.7'}):
        assert client_ip() == '198.51.100.7'
    with env.app.test_request_context('/', headers={'CF-Connecting-IP': '6.6.6.6'},
                                      environ_base={'REMOTE_ADDR': '203.0.113.5'}):
        assert client_ip() == '203.0.113.5'


def test_nginx_config_overwrites_the_ip_headers_and_drops_unknown_hosts():
    import pathlib
    conf = (pathlib.Path(__file__).resolve().parents[1] / 'deploy/nginx.conf').read_text()
    assert 'proxy_set_header X-Real-IP $remote_addr;' in conf
    assert 'proxy_set_header CF-Connecting-IP "";' in conf
    assert 'default_server' in conf and 'return 444;' in conf


# ------------------------------------------------- 7. undecryptable key
def test_a_secret_from_another_key_is_not_passed_on(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.chdir(tmp_path)
    token = Fernet(Fernet.generate_key()).encrypt(b'real-api-key').decode()
    cw = ConfigWriter()                              # a different, freshly made key
    assert cw.decrypt_secret(token) is None
    assert cw.decrypt_secret('legacy-plaintext') == 'legacy-plaintext'
    assert cw.decrypt_secret(cw.encrypt_secret('abc')) == 'abc'


# ----------------------------------------------- 8. trial granted once
def test_a_second_verification_grants_no_second_trial(env):
    from dashboard import accounts
    uid = new_user(env)
    first = accounts.complete_verification(env.db, uid, actor_id=env.admin_id)
    sub_after_first = env.db.active_subscription(uid)
    again = accounts.complete_verification(env.db, uid, actor_id=env.admin_id)
    assert again == {'verified': True, 'trial': False}
    assert env.db.active_subscription(uid) == sub_after_first
    assert first['verified'] is True


# ------------------------------------------ 9. owner and admins protected
@pytest.mark.parametrize('path,body', [
    ('/admin/api/status', {'status': 'suspended'}),
    ('/admin/api/revoke', {}),
    ('/admin/api/reset_password', {}),
])
def test_an_admin_cannot_act_on_the_owner(env, client_for, path, body):
    other_admin = new_user(env, role='admin')
    owner = env.admin_id                          # the first admin is the owner in the test env
    r = client_for(other_admin).post(path, json=dict(body, user_id=owner))
    assert r.status_code == 403
    assert env.db.get_user(owner)['status'] == 'active'


@pytest.mark.parametrize('path,body', [
    ('/admin/api/status', {'status': 'suspended'}),
    ('/admin/api/reset_password', {}),
])
def test_only_the_owner_manages_another_admin(env, client_for, path, body):
    a1, a2 = new_user(env, role='admin'), new_user(env, role='admin')
    assert client_for(a1).post(path, json=dict(body, user_id=a2)).status_code == 403
    assert client_for(env.admin_id).post(path, json=dict(body, user_id=a2)).status_code == 200
    env.db.set_user_status(a2, 'active')


def test_admins_still_manage_ordinary_users(env, client_for):
    u = new_user(env)
    r = client_for(env.admin_id).post('/admin/api/status', json={'user_id': u, 'status': 'suspended'})
    assert r.status_code == 200 and env.db.get_user(u)['status'] == 'suspended'
    env.db.set_user_status(u, 'active')


# ------------------------------------------------ 10. post-login redirect
@pytest.mark.parametrize('target,expected', [
    ('/mybot', '/mybot'),
    ('/reports?x=1', '/reports?x=1'),
    ('//evil.example', '/'),
    ('/\\evil.example', '/'),
    ('/\\\\evil.example', '/'),
    ('/\t/evil.example', '/'),
    ('https://evil.example', '/'),
    ('javascript:alert(1)', '/'),
    ('', '/'),
    (None, '/'),
])
def test_safe_next_only_allows_paths_on_this_site(target, expected):
    from dashboard.security import safe_next
    assert safe_next(target) == expected


def test_login_does_not_redirect_off_site(env):
    uid = new_user(env)
    email = env.db.get_user(uid)['email']
    r = env.app.test_client().post('/login?next=/%5Cevil.example',
                                   data={'email': email, 'password': 'password-x1'})
    assert r.status_code == 302
    assert 'evil.example' not in r.headers['Location']


# --------------------- 11. Start records the strategy it starts with
def test_start_saves_the_shown_strategy_and_live_waits_for_a_saved_one(env, client_for):
    uid = new_user(env)
    env.db.update_user_settings(uid, paper_mode=True, bot_enabled=False)
    assert not env.db.get_user_settings(uid).get('strategy_mode')
    assert client_for(uid).post('/api/my_bot', json={'action': 'start'}).status_code == 200
    assert env.db.get_user_settings(uid)['strategy_mode'] == 'supply_demand_v2'
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / 'main.py').read_text(encoding='utf-8')
    assert 'if run_can_enter and live_mode and not strategy_saved:' in src


@pytest.mark.parametrize('path,body', [
    ('/admin/api/grant', {'plan': 'monthly', 'days': 30}),
    ('/admin/api/gift', {'days': 30}),
])
def test_no_admin_action_on_the_owner_from_another_admin(env, client_for, path, body):
    other_admin = new_user(env, role='admin')
    r = client_for(other_admin).post(path, json=dict(body, user_id=env.admin_id))
    assert r.status_code == 403


@pytest.mark.parametrize('path,body', [
    ('/api/admin/accounts/decide', {'kind': 'trial', 'action': 'revoke'}),
    ('/api/admin/accounts/decide', {'kind': 'live', 'action': 'revoke'}),
    ('/api/admin/accounts/verify_email', {}),
])
def test_account_decisions_respect_the_owner(env, client_for, path, body):
    other_admin = new_user(env, role='admin')
    r = client_for(other_admin).post(path, json=dict(body, id=env.admin_id))
    assert r.status_code == 403
