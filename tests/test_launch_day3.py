"""Public-launch Day 3 regressions (dashboard only - no engine code changed):

  - Telegram link / unlink end to end, through the engine's own
    poll_link_requests() with Telegram's HTTP API faked; the bot name is the
    real one (env or getMe), never a hardcoded fallback.
  - System Monitor inside the main layout, admin-only, every value escaped,
    accounts named from real data (no hardcoded people).
  - Reports and My Bot loading / empty / error states.
  - The login logo 404 and every static file a template references.
  - Misleading legacy remnants (old domain, old bot name, old brand).
  - Reset-link UX: invalid links get a page, not plain text; no reflected
    query text on the sign-in page.
"""
import logging
import pathlib
import re
import uuid

import pytest
from sqlalchemy import text

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'dashboard' / 'templates'
STATIC = ROOT / 'dashboard' / 'static'
JS = STATIC / 'js'


def new_user(env, **settings):
    res = env.db.create_user(f'd3{uuid.uuid4().hex[:10]}@test.local', 'password-x1', 'Day Three')
    assert res['ok'], res
    env.db.update_user_settings(res['user_id'], paper_mode=False, **settings)
    return res['user_id']


def tpl(name):
    return (TEMPLATES / name).read_text(encoding='utf-8')


@pytest.fixture
def tg_reset(env, monkeypatch):
    """A clean Telegram-bot-name cache and environment for each test."""
    monkeypatch.setitem(env.mod._tg_bot, 'username', None)
    monkeypatch.setitem(env.mod._tg_bot, 'checked_at', 0.0)
    monkeypatch.delenv('TELEGRAM_BOT_USERNAME', raising=False)
    monkeypatch.delenv('TELEGRAM_BOT_TOKEN', raising=False)


# ===================================================== Telegram end to end
class FakeTelegram:
    """Telegram's getUpdates as seen by core.notifier: returns queued messages."""
    def __init__(self):
        self.updates, self.next_id = [], 100

    def say(self, chat_id, text, username=None):
        self.next_id += 1
        self.updates.append({'update_id': self.next_id, 'message': {
            'text': text, 'chat': {'id': chat_id, 'username': username}}})

    def get(self, url, params=None, timeout=None):
        assert 'getUpdates' in url
        offset = (params or {}).get('offset', 0)
        result = [u for u in self.updates if u['update_id'] >= offset]

        class R:
            def json(self_inner):
                return {'ok': True, 'result': result}
        return R()


def engine_notifier():
    """The engine's TelegramNotifier, with sends captured instead of made."""
    from core.notifier import TelegramNotifier
    n = TelegramNotifier.__new__(TelegramNotifier)
    n.token, n.chat_id, n.enabled, n.sent = 'TEST-TOKEN', '1', True, []
    n.send_message = lambda msg, chat_id=None, **kw: n.sent.append((chat_id, msg))
    return n


def test_telegram_link_and_unlink_end_to_end(env, client_for, monkeypatch, tg_reset):
    monkeypatch.setenv('TELEGRAM_BOT_USERNAME', 'vizhi_test_bot')
    alice, bob = new_user(env), new_user(env)
    ca, cb = client_for(alice), client_for(bob)

    st = ca.get('/api/telegram').get_json()
    assert st == {'linked': False, 'username': None, 'bot': 'vizhi_test_bot', 'configured': True}

    r = ca.post('/api/telegram', json={'action': 'code'}).get_json()
    assert r['success'] and r['bot'] == 'vizhi_test_bot' and re.fullmatch(r'SD-[0-9A-F]{6}', r['code'])

    tg = FakeTelegram()
    import core.notifier as notifier_mod
    monkeypatch.setattr(notifier_mod.requests, 'get', tg.get)
    n = engine_notifier()
    tg.say(91001, f"/link {r['code']}", username='alice_tg')
    assert n.poll_link_requests(env.db) == 1
    assert n.sent[0][0] == 91001 and 'Alerts connected' in n.sent[0][1]

    assert ca.get('/api/telegram').get_json()['linked'] is True
    assert ca.get('/api/telegram').get_json()['username'] == 'alice_tg'
    assert cb.get('/api/telegram').get_json()['linked'] is False          # isolation

    # the code is single use: a second account (chat) cannot reuse it
    tg.say(92002, r['code'], username='mallory')
    assert n.poll_link_requests(env.db) == 0
    assert 'not valid' in n.sent[-1][1] and n.sent[-1][0] == 92002
    assert env.db.telegram_target(alice)['chat_id'] == '91001'
    assert cb.get('/api/telegram').get_json()['linked'] is False

    assert ca.post('/api/telegram', json={'action': 'unlink'}).get_json() == {'success': True, 'linked': False}
    assert env.db.telegram_target(alice) is None
    assert ca.get('/api/telegram').get_json()['linked'] is False
    with env.db.engine.connect() as c:
        acts = [x[0] for x in c.execute(text('SELECT action FROM audit_log WHERE user_id = :u'), {'u': alice})]
    assert 'telegram_unlink' in acts


def test_telegram_requires_login(env):
    c = env.app.test_client()
    assert c.get('/api/telegram').status_code in (302, 401)
    assert c.post('/api/telegram', json={'action': 'code'}).status_code in (302, 401)


def test_telegram_not_configured_says_so(env, client_for, tg_reset):
    uid = new_user(env)
    st = client_for(uid).get('/api/telegram').get_json()
    assert st['bot'] is None and st['configured'] is False
    r = client_for(uid).post('/api/telegram', json={'action': 'code'})
    assert r.status_code == 503 and 'not available' in r.get_json()['error']


def test_telegram_bot_name_from_getme_and_token_never_logged(env, client_for, monkeypatch, tg_reset, caplog):
    secret_token = 'TOKEN-' + uuid.uuid4().hex
    monkeypatch.setenv('TELEGRAM_BOT_TOKEN', secret_token)
    calls = []

    class Ok:
        def json(self):
            return {'ok': True, 'result': {'username': 'real_platform_bot'}}

    def get(url, timeout=None, **kw):
        calls.append(url)
        return Ok()
    monkeypatch.setattr(env.mod.requests, 'get', get)
    uid = new_user(env)
    assert client_for(uid).get('/api/telegram').get_json()['bot'] == 'real_platform_bot'
    assert client_for(uid).get('/api/telegram').get_json()['bot'] == 'real_platform_bot'
    assert len(calls) == 1 and calls[0].endswith('/getMe')                # cached

    monkeypatch.setitem(env.mod._tg_bot, 'username', None)
    monkeypatch.setitem(env.mod._tg_bot, 'checked_at', 0.0)

    def boom(url, timeout=None, **kw):
        raise ConnectionError(f'failed for {url}')                      # the URL holds the token
    monkeypatch.setattr(env.mod.requests, 'get', boom)
    with caplog.at_level(logging.WARNING):
        assert client_for(uid).get('/api/telegram').get_json()['configured'] is False
    assert not any(secret_token in r.getMessage() for r in caplog.records)


def test_no_hardcoded_bot_name_anywhere():
    for f in list(TEMPLATES.glob('*.html')) + list(JS.glob('*.js')) + [ROOT / 'dashboard' / 'app.py']:
        assert 'keetech' not in f.read_text(encoding='utf-8'), f.name


# ======================================================= System Monitor
def test_monitor_is_admin_only_and_in_the_main_layout(env, client_for):
    assert client_for(new_user(env)).get('/monitor').status_code == 302
    html = client_for(env.admin_id).get('/monitor').get_data(as_text=True)
    assert '<title>System Monitor — ' in html
    assert 'id="veMoreSheet"' in html                                   # the shared shell / nav
    for card in ('cardEngine', 'cardSignals', 'cardErrors', 'cardPaper'):
        assert f'id="{card}"' in html, card


def test_monitor_has_no_legacy_or_hardcoded_people():
    src = tpl('monitor.html')
    for bad in ('SignalDeck', 'thasa', "'sk'", 's.user_id === 1', '📡', '⚠️', 'innerHTML = `', '${'):
        assert bad not in src, bad
    assert "'/admin/api/users'" in src and 'esc(' in src                 # real names, escaped output
    assert 'Live trades recorded' in src and 'Real orders open' not in src


def test_monitor_link_only_in_the_admin_nav(env, client_for):
    assert 'href="/monitor"' not in client_for(new_user(env)).get('/').get_data(as_text=True)
    assert 'href="/monitor"' in client_for(env.admin_id).get('/').get_data(as_text=True)


def test_monitor_endpoints_stay_admin_only(env, client_for):
    uid = new_user(env)
    for path in ('/api/bot_health', '/api/safety_status', '/api/error_log', '/admin/api/users',
                 '/api/signals?all=1'):
        r = client_for(uid).get(path)
        if path == '/api/signals?all=1':          # a subscriber gets only their own, never all
            assert r.status_code == 200
            assert all(s['user_id'] == uid for s in r.get_json()['signals'])
        else:
            assert r.status_code in (302, 403), path


# ================================================ Reports / My Bot states
def test_reports_page_has_loading_empty_and_error_states(env, client_for):
    resp = client_for(new_user(env)).get('/reports')
    assert resp.status_code == 200
    src = tpl('reports.html')
    for needle in ('ui.skelRows', 'ui.empty(', 'ui.error(', 'VE_repRetry', 'Array.isArray(r.data)',
                   'live (real-money) trades only'):
        assert needle in src, needle
    assert 'window.onload' not in src and "console.error(\"Failed to load reports\"" not in src


def test_mybot_never_shows_defaults_as_real_state(env, client_for):
    html = client_for(new_user(env)).get('/mybot').get_data(as_text=True)
    assert 'Loading your bot status…' in html
    assert re.search(r'<button[^>]*id="btnStart"[^>]*\bdisabled\b', html)
    src = tpl('mybot.html')
    assert 'Could not load your bot status' in src and 'VE.poll(refresh' in src
    assert 'setInterval(refresh' not in src and "id=\"runTitle\">Bot is stopped" not in src


# ===================================================== logo + static files
def test_every_static_file_a_template_references_ships():
    missing = []
    for f in TEMPLATES.glob('*.html'):
        for ref in re.findall(r"filename=['\"]([^'\"]+)['\"]", f.read_text(encoding='utf-8')):
            if not (STATIC / ref).is_file():
                missing.append(f'{f.name}: {ref}')
    assert not missing, missing


def test_login_logo_is_served(env):
    html = env.app.test_client().get('/login').get_data(as_text=True)
    src = re.search(r'<img src="([^"]+logo[^"]+)"', html).group(1)
    assert env.app.test_client().get(src.split('?')[0]).status_code == 200


# ================================================== legacy remnants gone
def test_no_hardcoded_domain_or_old_brand():
    for f in list(TEMPLATES.glob('*.html')) + list(JS.glob('*.js')):
        t = f.read_text(encoding='utf-8')
        assert 'blackmonster' not in t and 'SignalDeck' not in t, f.name


def test_urls_come_from_the_request(env, client_for):
    html = env.app.test_client().get('/login', base_url='https://example.test').get_data(as_text=True)
    assert '<meta property="og:url" content="https://example.test/">' in html
    w = client_for(new_user(env)).get('/welcome').get_data(as_text=True)    # session cookie is per-host
    assert '>localhost/login</span>' in w


def test_page_titles_are_consistent():
    for f in TEMPLATES.glob('*.html'):
        m = re.search(r'{% block title %}(.*?){% endblock %}', f.read_text(encoding='utf-8'))
        if m and m.group(1).strip() != 'VIZHI EDGE':
            assert ' — ' in m.group(1) and ' -- ' not in m.group(1), f.name


def test_legal_links_in_the_app_shell(env, client_for):
    html = client_for(new_user(env)).get('/').get_data(as_text=True)
    for link in ('/terms', '/privacy', '/risk'):
        assert f'href="{link}"' in html, link


# ========================================================= reset-link UX
def test_invalid_reset_link_gets_a_page_not_plain_text(env):
    for url in ('/reset-password', '/reset-password?token=not-a-real-token'):
        r = env.app.test_client().get(url)
        html = r.get_data(as_text=True)
        assert r.status_code == 400 and 'id="resetInvalid"' in html and '/forgot-password' in html
        assert 'Content-Security-Policy' in r.headers


def test_reset_success_shows_a_fixed_notice_and_nothing_is_reflected(env):
    uid = new_user(env)
    token = env.db.generate_reset_token(uid)
    r = env.app.test_client().post(f'/reset-password?token={token}', data={'password': 'new-pass-word-9'})
    assert r.status_code == 302 and r.headers['Location'].endswith('/login?reset=1')
    html = env.app.test_client().get('/login?reset=1').get_data(as_text=True)
    assert 'Password updated. Sign in with your new password.' in html
    evil = env.app.test_client().get('/login?message=Your+account+is+locked,+call+123').get_data(as_text=True)
    assert 'Your account is locked' not in evil
