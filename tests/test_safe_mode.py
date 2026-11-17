"""SAFE mode: the dashboard can never switch a bot on while the safety gate
is active — the server refuses it, not just the page. Stopping always
works, and Telegram /resume stays the way SAFE is cleared."""
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REASON = 'ORPHAN_POSITION'


@pytest.fixture
def safe_user(env):
    """Carol: a fresh account put into SAFE the way the engine does it."""
    db = env.db
    res = db.create_user('carol-safe@test.local', 'password-c1', 'Carol')
    uid = res['user_id'] if res['ok'] else db.verify_login('carol-safe@test.local', 'password-c1')['id']
    db.update_user_settings(uid, paper_mode=True, bot_enabled=False)
    db.set_user_health_status(uid, 'SAFE', REASON)
    yield uid
    db.set_user_health_status(uid, 'READY', None)
    db.update_user_settings(uid, bot_enabled=False)


def _start(client):
    return client.post('/api/my_bot', json={'action': 'start'})


@pytest.mark.parametrize('paper', [True, False])
def test_server_refuses_start_while_safe(env, client_for, safe_user, paper):
    fields = {'paper_mode': paper}
    if not paper:
        fields.update(api_key_enc='test-not-a-key', api_verified=True)   # key present: SAFE is the only blocker
    env.db.update_user_settings(safe_user, **fields)

    resp = _start(client_for(safe_user))
    body = resp.get_json()
    assert resp.status_code == 409
    assert body['success'] is False and body['safe_mode'] is True
    assert REASON in body['error'] and '/resume' in body['error']
    assert env.db.get_user_settings(safe_user)['bot_enabled'] is False


def test_stop_is_always_allowed_while_safe(env, client_for, safe_user):
    env.db.update_user_settings(safe_user, bot_enabled=True)     # SAFE tripped while running
    resp = client_for(safe_user).post('/api/my_bot', json={'action': 'stop'})
    assert resp.status_code == 200 and resp.get_json()['success']
    assert env.db.get_user_settings(safe_user)['bot_enabled'] is False


@pytest.mark.parametrize('paper', [True, False])
def test_readiness_explains_safe_and_never_says_press_start(env, client_for, safe_user, paper):
    fields = {'paper_mode': paper}
    if not paper:
        fields.update(api_key_enc='test-not-a-key', api_verified=True)
    env.db.update_user_settings(safe_user, **fields)
    data = client_for(safe_user).get('/api/my_bot').get_json()
    assert data['health_status'] == 'SAFE' and data['can_trade'] is False
    assert any('/resume' in b and REASON in b for b in data['blockers'])
    assert not any('press Start' in b for b in data['blockers'])


def test_resume_clears_safe_and_start_works_again(env, client_for, safe_user):
    from core.notifier import TelegramNotifier

    db = env.db
    code = db.issue_telegram_code(safe_user)
    chat_id = 99001
    assert db.link_telegram_by_code(code, chat_id)

    sent = []
    bot = TelegramNotifier(config={})
    bot.send_message = lambda msg, chat_id=None, **kw: sent.append(msg)

    assert _start(client_for(safe_user)).status_code == 409
    bot._handle_command(db, chat_id, '/resume')
    assert db.get_user_settings(safe_user)['health_status'] == 'READY'
    assert any('Safety Gate Reset' in m for m in sent)

    resp = _start(client_for(safe_user))
    assert resp.status_code == 200 and resp.get_json()['bot_enabled'] is True


def test_refusal_is_audited(env, client_for, safe_user):
    _start(client_for(safe_user))
    from sqlalchemy import text
    with env.db.engine.connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM audit_log WHERE user_id = :u AND action = 'bot_start_refused_safe'"),
                      {'u': safe_user}).scalar()
    assert n >= 1


def test_ui_disables_start_while_safe():
    """Both Start buttons are disabled from the same SAFE flag the server
    checks (the server refusal above is what actually enforces it)."""
    dash = (ROOT / 'dashboard' / 'static' / 'js' / 'dashboard.js').read_text(encoding='utf-8')
    assert "if (isSafe()) {" in dash and "btn.disabled = true;" in dash
    assert "action === 'start' && isSafe()" in dash
    mybot = (ROOT / 'dashboard' / 'templates' / 'mybot.html').read_text(encoding='utf-8')
    assert "bs.disabled = safe;" in mybot
