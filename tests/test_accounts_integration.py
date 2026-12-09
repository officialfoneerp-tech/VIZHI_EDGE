"""Account System v1 — integration tests (offline, SQLite, no network).

Covers the wiring added on 2026-10-27:
  - registration issues a single-use email token (even with SMTP off)
  - the emailed link verifies + starts the trial once, then dies
  - email_verified flips only after the link (post-rollout accounts)
  - payment submission needs a configured destination; the full path
    submit -> admin confirm -> has_paid works over an env-configured address
  - Live request needs an exchange; set_mode(real) is refused without a
    Live decision and allowed after admin approval
  - the admin decision endpoints and page are admin-only

Run: venv/bin/python -m pytest tests/test_accounts_integration.py -q
"""
import pytest


@pytest.fixture
def actors(env, client_for):
    class A:
        pass
    a = A()
    a.env = env

    def login(email, password):
        # real login flow: the session must carry the account's session
        # version, which a bare uid injection does not
        c = env.app.test_client()
        res = c.post('/login', data={'email': email, 'password': password},
                     follow_redirects=False)
        with c.session_transaction() as sess:
            assert sess.get('uid'), f'login failed for {email}: {res.status_code} {res.headers.get("Location")}'
        # the same Terms acceptance every real signed-in account carries
        env.db.set_meta(f'legal_accepted:{sess.get("uid")}', env.mod.LEGAL_VERSION)
        return c

    a.admin = login('admin@test.local', 'adminpass123')
    a.alice = login('alice@test.local', 'password-a1')
    a.bob = login('bob@test.local', 'password-b1')
    return a


def _register(env, email='carol@test.local'):
    c = env.app.test_client()
    res = c.post('/register', data={'email': email, 'password': 'password-c1',
                                    'name': 'Carol', 'accept_terms': '1',
                                    'accept_risk': '1'}, follow_redirects=False)
    uid = None
    user = env.db.get_user_by_email(email) if hasattr(env.db, 'get_user_by_email') else None
    # fall back: scan (create_user is the only path that made this email)
    if user is None:
        from database.models import User
        from database.db_handler import DBHandler
        s = env.db.get_session()
        try:
            row = s.query(User).filter_by(email=email).first()
            uid = row.id if row else None
        finally:
            env.db.Session.remove()
    else:
        uid = user['id']
    return res, uid


class TestRegistrationTokens:

    def test_register_issues_token(self, env, actors):
        res, uid = _register(env)
        assert res.status_code in (302, 303)
        assert uid
        raw = env.db.get_meta(f'emailtok:{uid}') or ''
        assert '|' in raw, 'a hashed, expiring token must be issued at registration'

    def test_link_verifies_once_and_starts_trial(self, env, actors):
        import hashlib
        res, uid = _register(env, 'dave@test.local')
        raw = env.db.get_meta(f'emailtok:{uid}')
        digest, expiry = raw.split('|', 1)
        # the plaintext token is only known to the mail body; forge a valid one
        # through the same primitive the route checks:
        import secrets as _s
        token = _s.token_urlsafe(32)
        forged = hashlib.sha256(token.encode()).hexdigest()
        env.db.set_meta(f'emailtok:{uid}', f'{forged}|{expiry}')
        c = env.app.test_client()
        page = c.get(f'/verify-email/{uid}/{token}')
        assert page.status_code == 200
        assert b'Email confirmed' in page.data
        assert env.db.get_meta(f'emailok:{uid}'), 'verification must be recorded'
        subs = [s for s in _subs(env, uid) if s['plan'] == 'trial' and s['status'] == 'active']
        assert subs, 'the first verification starts the 14-day trial'
        again = c.get(f'/verify-email/{uid}/{token}')
        assert again.status_code == 400, 'the link is single-use'

    def test_email_verified_state(self, env, actors):
        from dashboard import accounts
        user = env.db.get_user(env.alice_id)
        before = accounts.email_verified(env.db, user)
        res, uid = _register(env, 'erin@test.local')  # noise, keeps the test isolated
        assert accounts.email_verified(env.db, user) == before
        accounts.complete_verification(env.db, env.alice_id)
        assert accounts.email_verified(env.db, env.db.get_user(env.alice_id))


def _subs(env, uid):
    from database.models import Subscription
    s = env.db.get_session()
    try:
        return [{'plan': x.plan, 'status': x.status, 'id': x.id,
                 'notes': x.notes} for x in
                s.query(Subscription).filter_by(user_id=uid).all()]
    finally:
        env.db.Session.remove()


class TestPaymentFlow:

    def test_submit_without_destination_is_refused(self, env, actors):
        r = actors.alice.post('/api/account/submit_payment',
                              json={'method': 'binance', 'reference': 'PAYTEST123'})
        assert r.status_code == 400
        assert 'not available' in r.get_json()['error']

    def test_full_payment_path(self, env, actors, monkeypatch):
        monkeypatch.setenv('PAYMENT_USDT_BNB_ADDRESS', '0xtest-destination')
        r = actors.alice.post('/api/account/submit_payment',
                              json={'method': 'usdt', 'network': 'bnb',
                                    'reference': 'TXID-ALICE-0001'})
        assert r.status_code == 200, r.get_json()
        pid = r.get_json()['payment_id']
        # duplicate reference refused
        r2 = actors.alice.post('/api/account/submit_payment',
                               json={'method': 'usdt', 'network': 'bnb',
                                     'reference': 'TXID-ALICE-0001'})
        assert r2.status_code == 400
        # admin confirms -> paid
        from dashboard import accounts
        res = accounts.decide_payment(env.db, pid, 'confirm', env.admin_id)
        assert res['ok'], res
        assert accounts.has_paid(env.db, env.alice_id), 'confirmation must grant paid access'

    def test_admin_only_decision_endpoint(self, env, actors):
        r = actors.bob.post('/api/admin/accounts/decide',
                            json={'kind': 'payment', 'id': 1, 'action': 'confirm'})
        assert r.status_code == 403


class TestLiveGate:

    @pytest.fixture(autouse=True)
    def _isolate_bob(self, env):
        # This module shares one session-scoped database. Earlier tests can
        # leave an open paper position that correctly blocks a mode switch,
        # so each Live-gate case starts from a clean paper state.
        from database.models import Trade
        s = env.db.get_session()
        try:
            s.query(Trade).filter_by(user_id=env.bob_id,
                                     is_paper=True).delete()
            s.commit()
        finally:
            env.db.Session.remove()
        env.db.update_user_settings(env.bob_id, paper_mode=True,
                                    bot_enabled=False)

    def test_request_live_needs_exchange(self, env, actors):
        env.db.set_meta(f'exsel:{env.bob_id}', '')   # isolate from other tests
        r = actors.bob.post('/api/account/request_live', json={})
        assert r.status_code == 400
        assert 'exchange' in r.get_json()['error'].lower()

    def test_set_mode_real_blocked_without_live_decision(self, env, actors, sd_live_switched_on):
        env.db.update_user_settings(env.bob_id, paper_mode=True,
                                    bot_enabled=False,
                                    api_key_enc='x', api_verified=1)
        env.db.set_meta(f'exsel:{env.bob_id}', 'binance')
        actors.bob.post('/api/account/request_live', json={})  # becomes LIVE_REQUESTED
        r = actors.bob.post('/api/set_mode', json={'mode': 'real'})
        assert r.status_code == 403, r.get_json()
        assert r.get_json().get('code') == 'live_approval_required'

    def test_admin_approval_opens_set_mode(self, env, actors, sd_live_switched_on):
        from dashboard import accounts
        res = accounts.decide_live(env.db, env.bob_id, 'approve', env.admin_id)
        assert res['ok']
        r = actors.bob.post('/api/set_mode', json={'mode': 'real'})
        assert r.status_code == 200, r.get_json()
        st = env.db.get_user_settings(env.bob_id)
        assert st['paper_mode'] in (0, False)
        # leave bob safely on paper for any later test
        env.db.update_user_settings(env.bob_id, paper_mode=1, bot_enabled=0)

    def test_admin_always_allowed(self, env, actors, sd_live_switched_on):
        env.db.update_user_settings(env.admin_id, api_key_enc='x', api_verified=1)
        r = actors.admin.post('/api/set_mode', json={'mode': 'real'})
        assert r.status_code == 200, r.get_json()
        env.db.update_user_settings(env.admin_id, paper_mode=1, bot_enabled=0)


class TestAdminPages:

    def test_admin_page_admin_only(self, env, actors):
        assert actors.admin.get('/admin/accounts').status_code == 200
        assert actors.alice.get('/admin/accounts').status_code == 403

    def test_admin_page_lists_rows(self, env, actors):
        page = actors.admin.get('/admin/accounts')
        assert b'Accounts & Payments' in page.data
        assert b'alice@test.local' in page.data

    def test_verify_email_page(self, env, actors):
        # bob: created post-rollout with no plan, so the pending page shows.
        # (alice became paid in the payment tests, and a paid account counts
        # as verified by design — the page would rightly bounce her.)
        from dashboard import accounts as _acc
        _u = env.db.get_user(env.bob_id)
        print('BOB-DEBUG verified:', _acc.email_verified(env.db, _u),
              'emailok:', env.db.get_meta(f'emailok:{env.bob_id}'),
              'subs:', _subs(env, env.bob_id), 'created:', _u.get('created_at'))
        page = actors.bob.get('/verify-email')
        assert page.status_code == 200, (
            page.status_code, page.headers.get('Location'))
        assert b'bob@test.local' in page.data
