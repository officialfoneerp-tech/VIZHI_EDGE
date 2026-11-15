"""Final public-launch blockers (dashboard only):

  1. One-time acceptance gate for the CURRENT Terms / Privacy / Risk versions,
     enforced server-side for existing accounts, recorded in the audit log,
     never asked again for the same version, admins exempt.
  2. Session versions: a successful password reset signs the account out on
     every device; a password change keeps only the current browser.
"""
import re
import uuid

import pytest
from sqlalchemy import text


def new_user(env, **settings):
    email = f'fin{uuid.uuid4().hex[:10]}@test.local'
    res = env.db.create_user(email, 'password-x1', 'Final')
    assert res['ok'], res
    env.db.update_user_settings(res['user_id'], paper_mode=False, **settings)
    return res['user_id'], email


def audit(env, uid):
    with env.db.engine.connect() as c:
        return [(r[0], r[1]) for r in c.execute(text(
            'SELECT action, detail FROM audit_log WHERE user_id = :u ORDER BY id'), {'u': uid})]


def accepted_version(env, uid):
    return env.db.get_meta(f'legal_accepted:{uid}')


# =============================================================== legal gate
def test_existing_account_is_gated_until_it_accepts(env, client_for):
    uid, _ = new_user(env)
    c = client_for(uid, accepted=False)
    r = c.get('/')
    assert r.status_code == 302 and '/accept-terms' in r.headers['Location']
    for path in ('/mybot', '/billing', '/settings', '/reports'):
        assert '/accept-terms' in c.get(path).headers.get('Location', ''), path
    for method, path in (('get', '/api/my_bot'), ('get', '/api/trades'), ('post', '/api/my_bot'),
                         ('get', '/api/resting_orders'), ('post', '/api/telegram')):
        r = getattr(c, method)(path, json={})
        assert r.status_code == 403 and r.get_json()['legal_required'] is True, path
    # what the user needs to decide stays reachable
    for path in ('/terms', '/privacy', '/risk', '/accept-terms'):
        assert c.get(path).status_code == 200, path


def test_acceptance_requires_both_boxes_and_is_recorded_once(env, client_for):
    uid, _ = new_user(env)
    c = client_for(uid, accepted=False)
    for form in ({}, {'accept_terms': '1'}, {'accept_risk': '1'}):
        assert c.post('/accept-terms', data={**form, 'next': '/mybot'}).status_code == 400
        assert accepted_version(env, uid) != env.mod.LEGAL_VERSION
    r = c.post('/accept-terms', data={'accept_terms': '1', 'accept_risk': '1', 'next': '/mybot'})
    assert r.status_code == 302 and r.headers['Location'].endswith('/mybot')
    assert accepted_version(env, uid) == env.mod.LEGAL_VERSION
    assert ('accept_legal', f'terms+privacy+risk v{env.mod.LEGAL_VERSION} (existing account)') in audit(env, uid)
    assert c.get('/').status_code == 200
    assert c.get('/api/my_bot').status_code == 200
    # never asked again for this version
    assert c.get('/accept-terms').status_code == 302
    assert [a for a, _ in audit(env, uid)].count('accept_legal') == 1


def test_already_accepted_accounts_are_not_prompted(env, client_for):
    uid, _ = new_user(env)
    assert client_for(uid).get('/').status_code == 200          # client_for: accepted current version


def test_a_new_document_version_asks_again(env, client_for, monkeypatch):
    uid, _ = new_user(env)
    c = client_for(uid)
    assert c.get('/').status_code == 200
    monkeypatch.setattr(env.mod, 'LEGAL_VERSION', '2099-01-01')
    assert '/accept-terms' in c.get('/').headers['Location']
    c.post('/accept-terms', data={'accept_terms': '1', 'accept_risk': '1'})
    assert accepted_version(env, uid) == '2099-01-01' and c.get('/').status_code == 200


def test_admins_are_not_gated(env, client_for):
    c = client_for(env.admin_id, accepted=False)
    assert c.get('/admin').status_code == 200
    assert c.get('/api/bot_health').status_code == 200


def test_acceptance_is_per_account(env, client_for):
    a, _ = new_user(env)
    b, _ = new_user(env)
    ca, cb = client_for(a, accepted=False), client_for(b, accepted=False)
    ca.post('/accept-terms', data={'accept_terms': '1', 'accept_risk': '1', 'user_id': b})
    assert accepted_version(env, a) == env.mod.LEGAL_VERSION
    assert accepted_version(env, b) != env.mod.LEGAL_VERSION       # cannot accept for someone else
    assert '/accept-terms' in cb.get('/').headers['Location']


@pytest.mark.parametrize('nxt', ['https://evil.example/x', '//evil.example/x', 'javascript:alert(1)'])
def test_accept_terms_never_redirects_off_site(env, client_for, nxt):
    uid, _ = new_user(env)
    r = client_for(uid, accepted=False).post('/accept-terms', data={'accept_terms': '1', 'accept_risk': '1', 'next': nxt})
    assert r.status_code == 302 and r.headers['Location'] in ('/', 'http://localhost/')


def test_earlier_registration_acknowledgement_counts(env, client_for):
    uid, _ = new_user(env)
    env.db.log_action(uid, 'accept_legal', f'terms+privacy+risk v{env.mod.LEGAL_VERSION}', '127.0.0.1')
    c = client_for(uid, accepted=False)                         # no stored version yet
    assert c.get('/').status_code == 200
    assert accepted_version(env, uid) == env.mod.LEGAL_VERSION   # back-filled from the audit log


def test_accept_terms_requires_login(env):
    r = env.app.test_client().get('/accept-terms')
    assert r.status_code == 302 and '/login' in r.headers['Location']


def test_gate_is_server_side_for_api_clients(env, client_for):
    uid, _ = new_user(env)
    r = client_for(uid, accepted=False).get('/api/my_bot', headers={'Accept': 'application/json'})
    body = r.get_json()
    assert r.status_code == 403 and body['redirect'] == '/accept-terms' and 'Risk Disclosure' in body['error']


# =========================================================== session versions
def login(env, email, password='password-x1'):
    c = env.app.test_client()
    r = c.post('/login', data={'email': email, 'password': password})
    assert r.status_code == 302, r.get_data(as_text=True)[:200]
    return c


def signed_in(c):
    return c.get('/api/my_bot').status_code == 200


def test_password_reset_signs_out_every_session(env, client_for):
    uid, email = new_user(env)
    env.db.set_meta(f'legal_accepted:{uid}', env.mod.LEGAL_VERSION)
    laptop, phone = login(env, email), login(env, email)
    legacy = client_for(uid)                                    # a cookie from before session versions
    assert signed_in(laptop) and signed_in(phone) and signed_in(legacy)

    token = env.db.generate_reset_token(uid)
    r = env.app.test_client().post(f'/reset-password?token={token}', data={'password': 'reset-pass-123'})
    assert r.status_code == 302

    assert not signed_in(laptop) and not signed_in(phone) and not signed_in(legacy)
    assert '/login' in laptop.get('/').headers['Location']
    fresh = login(env, email, 'reset-pass-123')
    assert signed_in(fresh)
    assert any(a == 'user_reset_password' and 'signed out' in (d or '') for a, d in audit(env, uid))


def test_admin_issued_reset_link_also_signs_out(env, client_for):
    uid, email = new_user(env)
    env.db.set_meta(f'legal_accepted:{uid}', env.mod.LEGAL_VERSION)
    victim_session = login(env, email)
    link = client_for(env.admin_id).post('/admin/api/reset_password', json={'user_id': uid}).get_json()['link']
    token = re.search(r'token=([\w-]+)', link).group(1)
    env.app.test_client().post(f'/reset-password?token={token}', data={'password': 'admin-reset-99'})
    assert not signed_in(victim_session)


def test_telegram_reset_flow_signs_out(env, monkeypatch):
    uid, email = new_user(env)
    env.db.set_meta(f'legal_accepted:{uid}', env.mod.LEGAL_VERSION)
    from database.models import User
    s = env.db.get_session()
    s.query(User).filter_by(id=uid).first().telegram_chat_id = '88001'
    s.commit(); env.db.Session.remove()
    sent = []
    monkeypatch.setattr(env.mod, 'notifier_instance',
                        type('N', (), {'send_message': lambda self, m, chat_id=None: sent.append(m)})())
    old = login(env, email)
    env.app.test_client().post('/forgot-password', data={'email': email}, headers={'X-Real-IP': '198.51.100.201'})
    token = re.search(r'token=([\w-]+)', sent[0]).group(1)
    env.app.test_client().post(f'/reset-password?token={token}', data={'password': 'tg-reset-pass-1'})
    assert not signed_in(old)
    assert env.app.test_client().get(f'/reset-password?token={token}').status_code == 400   # still single use


def test_password_change_keeps_only_the_current_browser(env):
    uid, email = new_user(env)
    env.db.set_meta(f'legal_accepted:{uid}', env.mod.LEGAL_VERSION)
    here, elsewhere = login(env, email), login(env, email)
    r = here.post('/api/change_password', json={'current_password': 'password-x1', 'new_password': 'changed-pass-77'})
    assert r.get_json()['success'] is True
    assert signed_in(here) and not signed_in(elsewhere)


def test_reset_does_not_touch_other_accounts(env):
    a, a_email = new_user(env)
    b, b_email = new_user(env)
    for u in (a, b):
        env.db.set_meta(f'legal_accepted:{u}', env.mod.LEGAL_VERSION)
    sa, sb = login(env, a_email), login(env, b_email)
    env.app.test_client().post(f'/reset-password?token={env.db.generate_reset_token(a)}',
                               data={'password': 'only-a-reset-1'})
    assert not signed_in(sa) and signed_in(sb)


def test_sign_in_starts_a_fresh_session(env):
    uid, email = new_user(env)
    c = env.app.test_client()
    with c.session_transaction() as s:
        s['planted'] = 'attacker-value'
        s['uid'] = 999999
    c.post('/login', data={'email': email, 'password': 'password-x1'})
    with c.session_transaction() as s:
        assert 'planted' not in s and s['uid'] == uid and s['sv'] == '0'
