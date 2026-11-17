"""The Telegram bot's button UI, end to end through poll_link_requests() with
Telegram's HTTP API faked: menus, cards redrawn in place, a confirmation
before SAFE mode is cleared, and every card drawn for the account the chat is
linked to - never another one."""
import json
import logging
import uuid

import pytest

import core.notifier as notifier_mod
from core.notifier import CB_PREFIX, TelegramNotifier


class FakeTelegram:
    """getUpdates hands out queued updates; every POST is recorded."""

    def __init__(self):
        self.updates, self.next_id, self.posts, self.gets = [], 500, [], []
        self.edit_reply = {'ok': True, 'result': {}}

    def _queue(self, upd):
        self.next_id += 1
        upd['update_id'] = self.next_id
        self.updates.append(upd)

    def say(self, chat_id, text):
        self._queue({'message': {'text': text, 'chat': {'id': chat_id}}})

    def press(self, chat_id, data, message_id=7):
        self._queue({'callback_query': {'id': f'cb{self.next_id}', 'data': data,
                                        'message': {'message_id': message_id,
                                                    'chat': {'id': chat_id}}}})

    def get(self, url, params=None, timeout=None):
        self.gets.append((url, dict(params or {}), timeout))
        offset = (params or {}).get('offset', 0)
        result = [u for u in self.updates if u['update_id'] >= offset]

        class R:
            def json(self_inner):
                return {'ok': True, 'result': result}
        return R()

    def post(self, url, json=None, timeout=None):
        method = url.rsplit('/', 1)[-1]
        self.posts.append((method, json or {}))
        reply = self.edit_reply if method == 'editMessageText' else {'ok': True, 'result': {}}

        class R:
            text = '{}'

            def json(self_inner):
                return reply
        return R()

    def calls(self, method):
        return [p for m, p in self.posts if m == method]


@pytest.fixture
def tg(env, monkeypatch):
    fake = FakeTelegram()
    monkeypatch.setattr(notifier_mod.requests, 'get', fake.get)
    monkeypatch.setattr(notifier_mod.requests, 'post', fake.post)
    monkeypatch.setenv('PUBLIC_URL', 'https://app.vizhi.me')
    # The shared test database keeps Telegram's update offset between tests;
    # each fake starts its own numbering, so start from no offset and leave none.
    env.db.set_meta('tg_update_offset', '')
    yield fake
    env.db.set_meta('tg_update_offset', '')


def bot():
    n = TelegramNotifier.__new__(TelegramNotifier)
    n.token, n.chat_id, n.enabled, n.config = 'TEST-TOKEN', 'owner', True, {}
    n.exchange, n._price_cache = None, {}
    return n


def linked_user(env, chat_id, name='Tele User'):
    res = env.db.create_user(f'tg{uuid.uuid4().hex[:10]}@test.local', 'password-x1', name)
    uid = res['user_id']
    env.db.update_user_settings(uid, paper_mode=True)
    assert env.db.link_telegram_by_code(env.db.issue_telegram_code(uid), chat_id)
    return uid


def open_trade(env, uid, pair):
    return env.db.log_trade({'user_id': uid, 'pair': pair, 'side': 'LONG', 'amount': 1.0,
                             'entry_price': 10.0, 'stop_loss': 9.0, 'take_profit': 12.0,
                             'strategy': 'supply_demand_v2', 'is_paper': True})


def buttons(markup):
    return [b for row in (markup or {}).get('inline_keyboard', []) for b in row]


def callback_data(markup):
    return {b.get('callback_data') for b in buttons(markup)} - {None}


def run(n, env):
    return n.poll_link_requests(env.db)


# ----------------------------------------------------------------- menus
def test_start_shows_the_menu_card_with_buttons(env, tg):
    linked_user(env, 70001, name='Menu Person')
    tg.say(70001, '/start')
    run(bot(), env)
    sent = tg.calls('sendMessage')[-1]
    assert sent['chat_id'] == 70001 and 'VIZHI EDGE' in sent['text'] and 'Menu Person' in sent['text']
    data = callback_data(sent['reply_markup'])
    assert {CB_PREFIX + v for v in ('today', 'open', 'report', 'menu')} <= data
    assert CB_PREFIX + 'resume' not in data                       # only offered while SAFE
    urls = [b['url'] for b in buttons(sent['reply_markup']) if 'url' in b]
    assert urls == ['https://app.vizhi.me']


def test_unlinked_chat_is_told_how_to_link_and_sees_no_account_buttons(env, tg):
    tg.say(70002, '/start')
    run(bot(), env)
    sent = tg.calls('sendMessage')[-1]
    assert 'SD-XXXXXX' in sent['text']
    assert callback_data(sent.get('reply_markup')) == set()
    assert [b['url'] for b in buttons(sent.get('reply_markup'))] == ['https://app.vizhi.me/settings']


def test_no_dashboard_button_without_an_https_public_url(env, tg, monkeypatch):
    monkeypatch.setenv('PUBLIC_URL', 'http://plain.example')
    linked_user(env, 70003)
    tg.say(70003, '/menu')
    run(bot(), env)
    assert not [b for b in buttons(tg.calls('sendMessage')[-1]['reply_markup']) if 'url' in b]


# -------------------------------------------------------- presses redraw
def test_a_press_redraws_the_same_card_and_stops_the_spinner(env, tg):
    uid = linked_user(env, 70010)
    open_trade(env, uid, 'TGU/USDT')
    tg.press(70010, CB_PREFIX + 'open', message_id=42)
    run(bot(), env)
    edit = tg.calls('editMessageText')[-1]
    assert edit['chat_id'] == 70010 and edit['message_id'] == 42
    assert 'TGU' in edit['text']                                 # the card shows the base symbol
    assert CB_PREFIX + 'menu' in callback_data(edit['reply_markup'])
    assert tg.calls('answerCallbackQuery')                       # spinner stopped
    assert not tg.calls('sendMessage')                           # no new message


def test_every_view_draws(env, tg):
    linked_user(env, 70011)
    n = bot()
    for view in ('menu', 'today', 'report', 'open', 'resume'):
        tg.press(70011, CB_PREFIX + view)
    run(n, env)
    assert len(tg.calls('editMessageText')) == 5
    assert len(tg.calls('answerCallbackQuery')) == 5


def test_refresh_with_nothing_new_is_not_an_error(env, tg):
    linked_user(env, 70012)
    tg.edit_reply = {'ok': False, 'description': 'Bad Request: message is not modified'}
    tg.press(70012, CB_PREFIX + 'menu')
    run(bot(), env)
    assert not tg.calls('sendMessage')


def test_a_card_telegram_will_not_edit_is_sent_fresh(env, tg):
    linked_user(env, 70013)
    tg.edit_reply = {'ok': False, 'description': "Bad Request: message can't be edited"}
    tg.press(70013, CB_PREFIX + 'today')
    run(bot(), env)
    sent = tg.calls('sendMessage')[-1]
    assert sent['chat_id'] == 70013 and CB_PREFIX + 'menu' in callback_data(sent['reply_markup'])


def test_unknown_or_foreign_button_data_does_nothing(env, tg):
    linked_user(env, 70014)
    for data in ('ve:drop_tables', 'something-else', CB_PREFIX + '../menu'):
        tg.press(70014, data)
    run(bot(), env)
    assert len(tg.calls('answerCallbackQuery')) == 3
    assert not tg.calls('editMessageText') and not tg.calls('sendMessage')


# --------------------------------------------------------------- privacy
def test_a_press_from_an_unlinked_chat_shows_nothing(env, tg):
    uid = linked_user(env, 70020)
    open_trade(env, uid, 'SECRET/USDT')
    tg.press(70099, CB_PREFIX + 'open')              # a chat no account is linked to
    run(bot(), env)
    assert not tg.calls('editMessageText') and not tg.calls('sendMessage')
    assert 'not linked' in tg.calls('answerCallbackQuery')[-1]['text']


def test_each_chat_sees_only_its_own_account(env, tg):
    alice = linked_user(env, 70031, name='Alice TG')
    bob = linked_user(env, 70032, name='Bob TG')
    open_trade(env, alice, 'ALICETG/USDT')
    open_trade(env, bob, 'BOBTG/USDT')
    tg.press(70031, CB_PREFIX + 'open', message_id=1)
    tg.press(70032, CB_PREFIX + 'open', message_id=2)
    run(bot(), env)
    by_chat = {e['chat_id']: e['text'] for e in tg.calls('editMessageText')}
    assert 'ALICETG' in by_chat[70031] and 'BOBTG' not in by_chat[70031]
    assert 'BOBTG' in by_chat[70032] and 'ALICETG' not in by_chat[70032]


# ----------------------------------------------------- SAFE mode resume
def test_resume_button_asks_first_and_only_yes_clears_safe(env, tg):
    uid = linked_user(env, 70040)
    env.db.set_user_health_status(uid, 'SAFE', 'stop could not be verified')
    n = bot()

    tg.say(70040, '/menu')
    run(n, env)
    assert CB_PREFIX + 'resume' in callback_data(tg.calls('sendMessage')[-1]['reply_markup'])

    tg.press(70040, CB_PREFIX + 'resume')
    run(n, env)
    ask = tg.calls('editMessageText')[-1]
    assert 'Resume trading?' in ask['text'] and 'stop could not be verified' in ask['text']
    assert callback_data(ask['reply_markup']) == {CB_PREFIX + 'resume_yes', CB_PREFIX + 'menu'}
    assert env.db.get_user_settings(uid)['health_status'] == 'SAFE'      # nothing changed yet

    tg.press(70040, CB_PREFIX + 'resume_yes')
    run(n, env)
    assert env.db.get_user_settings(uid)['health_status'] == 'READY'
    assert 'SAFE mode cleared' in tg.calls('editMessageText')[-1]['text']
    from sqlalchemy import text
    with env.db.engine.connect() as c:
        acts = [r[0] for r in c.execute(text('SELECT action FROM audit_log WHERE user_id = :u'), {'u': uid})]
    assert 'safe_mode_resume' in acts


def test_resume_yes_on_a_ready_account_changes_nothing(env, tg):
    uid = linked_user(env, 70041)
    tg.press(70041, CB_PREFIX + 'resume_yes')
    run(bot(), env)
    assert env.db.get_user_settings(uid)['health_status'] == 'READY'
    assert 'not in SAFE mode' in tg.calls('editMessageText')[-1]['text']


# ------------------------------------------------------------- transport
def test_getupdates_long_polls_and_asks_for_button_presses(env, tg):
    linked_user(env, 70050)
    bot().poll_link_requests(env.db, wait=25)
    url, params, timeout = tg.gets[-1]
    assert params['timeout'] == 25 and timeout > 25
    assert set(json.loads(params['allowed_updates'])) == {'message', 'callback_query'}


def test_buttons_ride_on_the_last_piece_of_a_long_message(env, tg):
    n = bot()
    n.send_message('x' * 3000 + '\n' + 'y' * 3000, chat_id=5, wait=True,
                   buttons=notifier_mod.keyboard([('Menu', 'menu')]))
    sends = tg.calls('sendMessage')
    assert len(sends) == 2
    assert 'reply_markup' not in sends[0] and 'reply_markup' in sends[1]


def test_register_commands_fills_the_slash_menu(tg):
    assert bot().register_commands()
    cmds = [c['command'] for c in tg.calls('setMyCommands')[-1]['commands']]
    assert cmds[0] == 'menu' and {'today', 'open', 'report', 'status', 'resume', 'help'} <= set(cmds)
    assert all(c == c.lower() and not c.startswith('/') for c in cmds)


def test_trade_cards_to_their_owner_carry_buttons(env, tg):
    uid = linked_user(env, 70060)
    t = open_trade(env, uid, 'CARD/USDT')
    bot().notify_trade_open(t, 'PAPER', db=env.db)
    import time
    for _ in range(50):                          # sent from a background thread
        if tg.calls('sendMessage'):
            break
        time.sleep(0.02)
    sent = tg.calls('sendMessage')[-1]
    assert sent['chat_id'] == '70060' or sent['chat_id'] == 70060
    assert callback_data(sent['reply_markup']) == {CB_PREFIX + 'open', CB_PREFIX + 'today'}


def test_one_tap_link_from_the_dashboard_links_the_chat(env, tg):
    res = env.db.create_user(f'tg{uuid.uuid4().hex[:10]}@test.local', 'password-x1', 'Deep Link')
    code = env.db.issue_telegram_code(res['user_id'])
    tg.say(70070, f'/start {code}')                   # what t.me/<bot>?start=<code> sends
    assert run(bot(), env) == 1
    assert env.db.telegram_target(res['user_id'])['chat_id'] == '70070'
    assert 'Alerts connected' in tg.calls('sendMessage')[-1]['text']


def test_the_dashboard_offers_the_one_tap_link():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1]
           / 'dashboard/templates/_account_panels.html').read_text(encoding='utf-8')
    assert "'https://t.me/' + d.bot + '?start=' + d.code" in src
    assert '/^SD-[0-9A-F]{6}$/.test(d.code)' in src                       # nothing else goes in the URL


def test_the_bot_token_never_reaches_the_log(env, monkeypatch, caplog):
    secret = 'TOKEN-' + uuid.uuid4().hex

    def boom(url, *a, **kw):
        import requests
        raise requests.ConnectionError(f'Max retries exceeded with url: {url}')
    monkeypatch.setattr(notifier_mod.requests, 'get', boom)
    monkeypatch.setattr(notifier_mod.requests, 'post', boom)
    n = bot()
    n.token = secret
    with caplog.at_level(logging.DEBUG):
        n.poll_link_requests(env.db)
        n.send_message('hi', chat_id=1, wait=True)
        n.edit_message(1, 2, 'hi')
        n.answer_callback('c1')
        n.register_commands()
    assert caplog.records and secret not in caplog.text


def test_the_bot_runs_on_the_token_alone(monkeypatch, tg):
    """Customers link their own chats; the owner's chat id only steers the
    owner's alerts. Without it the bot used to be switched off entirely."""
    monkeypatch.setenv('TELEGRAM_BOT_TOKEN', 'TEST-TOKEN')
    monkeypatch.delenv('TELEGRAM_CHAT_ID', raising=False)
    n = TelegramNotifier(config={})
    assert n.enabled
    assert n.send_message('owner alert', wait=True) is False          # nowhere to send it
    assert n.send_message('customer card', chat_id=123, wait=True) is True
    assert [p['chat_id'] for p in tg.calls('sendMessage')] == [123]
    monkeypatch.delenv('TELEGRAM_BOT_TOKEN')
    assert not TelegramNotifier(config={}).enabled


# ------------------------------------------------- owner chat from the admin
def test_owner_chat_comes_only_from_the_admins_linked_chat(env, tmp_path, monkeypatch):
    from tools import telegram_owner
    admin_email = f'owner{uuid.uuid4().hex[:8]}@test.local'
    uid = env.db.create_user(admin_email, 'password-x1', 'Owner')['user_id']
    envf = tmp_path / '.env'
    envf.write_text(f'ADMIN_EMAIL={admin_email}\nDATABASE_URL={env.db.engine.url.render_as_string(hide_password=False)}\n'
                    'TELEGRAM_BOT_TOKEN=TEST-TOKEN\nTELEGRAM_BOT_USERNAME=vizhi_test_bot\nOTHER=keep\n')
    for k in ('ADMIN_EMAIL', 'DATABASE_URL', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_BOT_USERNAME', 'TELEGRAM_CHAT_ID'):
        monkeypatch.delenv(k, raising=False)

    # not linked: a code for the ADMIN account, nothing written
    assert telegram_owner.main(envf) == 3
    code = env.db.get_session().execute(
        __import__('sqlalchemy').text('SELECT telegram_code FROM users WHERE id = :u'), {'u': uid}).scalar()
    env.db.Session.remove()
    assert code and 'TELEGRAM_CHAT_ID' not in envf.read_text()

    # a stranger messaging the bot changes nothing; the admin's own code does
    assert env.db.link_telegram_by_code(code, 88123, 'owner_tg')['id'] == uid
    assert telegram_owner.main(envf) == 0
    text_ = envf.read_text()
    assert 'TELEGRAM_CHAT_ID=88123' in text_ and 'OTHER=keep' in text_
    assert telegram_owner.main(envf) == 0 and envf.read_text().count('TELEGRAM_CHAT_ID=') == 1
