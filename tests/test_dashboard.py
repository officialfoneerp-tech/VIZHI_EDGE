"""V2 Phase 2: one responsive dashboard, per-user data, per-user bot switch,
no fake numbers."""
import pathlib
import re
from datetime import datetime, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = ROOT / 'dashboard' / 'static' / 'js'

UAS = {
    'desktop': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36',
    'iphone': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148',
    'ipad': 'Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148',
}


# --------------------------------------------------------------- template
@pytest.mark.parametrize('ua', UAS)
def test_same_responsive_dashboard_for_every_device(env, client_for, ua):
    resp = client_for(env.alice_id).get('/', headers={'User-Agent': UAS[ua]})
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'id="dash"' in html and 'js/dashboard.js' in html
    for card in ('cardKpi', 'cardReady', 'cardPos', 'cardAct', 'cardSig', 'cardEq',
                 'cardMkt', 'cardClosed', 'cardPerf', 'cardRef'):
        assert f'id="{card}"' in html, card
    # Nothing hidden wholesale by breakpoint (the old iPad / narrow-window blank page)
    assert 'id="realView"' not in html and 'lg:hidden min-h-screen' not in html


def test_dashboard_renders_no_placeholder_numbers(env, client_for):
    html = client_for(env.alice_id).get('/').get_data(as_text=True)
    body = html.split('<main', 1)[1].split('</main>', 1)[0]
    for fake in ('$0.00', '+$0.00', '0 / 5', '0 / 3', '24ms', 'Loading...'):
        assert fake not in body, fake
    assert 's3.tradingview.com' not in html          # reference chart loads on demand only


def test_retired_templates_are_gone():
    tpl = ROOT / 'dashboard' / 'templates'
    assert not (tpl / 'index_desktop.html').exists()
    assert not (tpl / 'index_mobile.html').exists()
    assert not (ROOT / 'dashboard' / 'static' / 'script.js').exists()


# ------------------------------------------------------------- bot switch
def test_dashboard_js_uses_per_user_switch_only():
    src = (JS / 'dashboard.js').read_text(encoding='utf-8')
    assert "VE.api.post('/api/my_bot'" in src
    assert '/api/control' not in src.replace('(The old dashboard posted to /api/control', '')
    core = (JS / 've-core.js').read_text(encoding='utf-8')
    assert '/api/control' not in core


def test_my_bot_start_stop_only_touches_the_caller(env, client_for):
    env.db.update_user_settings(env.alice_id, paper_mode=True, bot_enabled=False)
    env.db.update_user_settings(env.bob_id, bot_enabled=True)
    platform_before = env.db.get_bot_state()
    alice = client_for(env.alice_id)

    assert alice.post('/api/my_bot', json={'action': 'start'}).get_json()['success']
    assert env.db.get_user_settings(env.alice_id)['bot_enabled'] is True
    assert alice.post('/api/my_bot', json={'action': 'stop'}).get_json()['success']
    assert env.db.get_user_settings(env.alice_id)['bot_enabled'] is False

    assert env.db.get_user_settings(env.bob_id)['bot_enabled'] is True
    assert env.db.get_bot_state() == platform_before


def test_platform_kill_switch_stays_admin_only(env, client_for):
    assert client_for(env.alice_id).post('/api/control', json={'action': 'paused'}).status_code == 403


# ---------------------------------------------------------- user scoping
@pytest.fixture(scope='module')
def books(env):
    """Real trades for Alice and Bob, closed today, plus one open each."""
    db = env.db
    env.db.update_user_settings(env.alice_id, paper_mode=False)
    env.db.update_user_settings(env.bob_id, paper_mode=False)
    for uid, pair, pnl in ((env.alice_id, 'ALI/USDT', 5.0), (env.bob_id, 'BOB/USDT', -7.0)):
        for closed in (True, False):
            t = db.log_trade({'user_id': uid, 'pair': pair, 'side': 'LONG', 'amount': 1.0,
                              'entry_price': 10.0, 'stop_loss': 9.0, 'take_profit': 12.0,
                              'strategy': 'supply_demand_v2', 'is_paper': False})
            if closed:
                db.close_trade(t['id'], 15.0, pnl, 'Take Profit', fees=0.01)
    yield
    env.db.update_user_settings(env.alice_id, paper_mode=True)


def _pairs(rows):
    return {r['pair'] for r in rows}


def test_trades_are_scoped(env, books, client_for):
    alice = client_for(env.alice_id)
    assert _pairs(alice.get('/api/trades').get_json()) == {'ALI/USDT'}
    assert _pairs(alice.get(f'/api/trades?user_id={env.bob_id}').get_json()) == {'ALI/USDT'}


def test_reports_are_scoped(env, books, client_for):
    alice = client_for(env.alice_id)
    assert _pairs(alice.get('/api/pair_breakdown').get_json()) == {'ALI/USDT'}
    assert alice.get('/api/full_report').get_json()['total_pnl'] == 5.0
    daily = alice.get('/api/daily_report').get_json()
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    assert [d['daily_pnl'] for d in daily if d['date'] == today] == [5.0]


def test_status_and_bot_are_scoped(env, books, client_for):
    alice = client_for(env.alice_id)
    assert alice.get('/api/status').get_json()['daily_pnl'] == 5.0
    assert alice.get('/api/my_bot').get_json()['open_positions'] == 1


def test_my_paper_is_scoped(env, client_for):
    env.db.update_user_settings(env.bob_id, paper_mode=True)
    try:
        env.db.log_trade({'user_id': env.bob_id, 'pair': 'BPP/USDT', 'side': 'LONG', 'amount': 1.0,
                          'entry_price': 10.0, 'stop_loss': 9.0, 'take_profit': 12.0,
                          'strategy': 'supply_demand', 'is_paper': True})
        env.db.update_user_settings(env.alice_id, paper_mode=True)
        alice = client_for(env.alice_id).get('/api/my_paper').get_json()
        bob = client_for(env.bob_id).get('/api/my_paper').get_json()
        assert 'BPP/USDT' in {o['pair'] for o in bob['open']}
        assert 'BPP/USDT' not in {o['pair'] for o in alice['open']}
    finally:
        env.db.update_user_settings(env.bob_id, paper_mode=False)


def test_close_all_only_closes_the_callers_book(env, client_for):
    """The dashboard's Close all posts /api/my_close_all. A paper account
    (no exchange involved) must only ever close its own rows."""
    db = env.db
    db.update_user_settings(env.alice_id, paper_mode=True, bot_enabled=True)
    db.update_user_settings(env.bob_id, paper_mode=True, bot_enabled=True)
    try:
        mine = db.log_trade({'user_id': env.alice_id, 'pair': 'CAA/USDT', 'side': 'LONG', 'amount': 1.0,
                             'entry_price': 10.0, 'stop_loss': 9.0, 'take_profit': 12.0,
                             'strategy': 'supply_demand_v2', 'is_paper': True})
        theirs = db.log_trade({'user_id': env.bob_id, 'pair': 'CAB/USDT', 'side': 'LONG', 'amount': 1.0,
                               'entry_price': 10.0, 'stop_loss': 9.0, 'take_profit': 12.0,
                               'strategy': 'supply_demand_v2', 'is_paper': True})
        resp = client_for(env.alice_id).post('/api/my_close_all', json={}).get_json()
        assert resp['success'] and resp['paper']

        open_ids = lambda uid: {t.id for t in db.get_open_trades(user_id=uid, include_paper=True)}
        assert mine['id'] not in open_ids(env.alice_id)
        assert theirs['id'] in open_ids(env.bob_id)
        assert db.get_user_settings(env.alice_id)['bot_enabled'] is False
        assert db.get_user_settings(env.bob_id)['bot_enabled'] is True
    finally:
        db.update_user_settings(env.bob_id, paper_mode=False)


def test_paper_track_lists_closed_trades(env, client_for):
    """A closed paper trade appears in the paper track (recent list, record
    and equity curve).

    Runs on both dialects. The report queries use raw text() SQL, so SQLite
    hands DATETIME columns back as text while MariaDB hands datetime objects;
    strategy_trades() must accept both (it raised on SQLite and the Lab page
    silently showed no tracks)."""
    db = env.db
    # The dashboard reads a saved supply_demand_v2 as supply_demand (the V2
    # engine was retired), so the track it displays is keyed 'supply_demand'.
    db.update_user_settings(env.bob_id, paper_mode=True, strategy_mode='supply_demand')
    try:
        t = db.log_trade({'user_id': env.bob_id, 'pair': 'PCL/USDT', 'side': 'LONG', 'amount': 1.0,
                          'entry_price': 10.0, 'stop_loss': 9.0, 'take_profit': 12.0,
                          'strategy': 'supply_demand', 'is_paper': True})
        db.close_trade(t['id'], 12.0, 2.0, 'Take Profit', fees=0.0)
        data = client_for(env.bob_id).get('/api/my_paper').get_json()
        assert 'PCL/USDT' in {r['pair'] for r in data['recent']}
        assert data['closed'] >= 1 and data['curve']
        row = next(r for r in data['recent'] if r['pair'] == 'PCL/USDT')
        assert row['r_multiple'] == 2.0 and row['exit_time']
        # The raw-SQL path must accept SQLite's text DATETIME as well as
        # MariaDB's datetime objects - the retired V2 track is still readable.
        legacy = db.strategy_trades(env.bob_id, 'supply_demand_v2', True)
        assert isinstance(legacy, list)
    finally:
        db.update_user_settings(env.bob_id, paper_mode=False)


def test_strategy_trades_reads_text_datetimes_on_any_dialect(env):
    """DATE columns from raw text() SQL arrive as text on SQLite and as
    datetime on MariaDB. strategy_trades() must render both."""
    db = env.db
    t = db.log_trade({'user_id': env.alice_id, 'pair': 'RDT/USDT', 'side': 'LONG',
                      'amount': 1.0, 'entry_price': 10.0, 'stop_loss': 9.0,
                      'take_profit': 12.0, 'strategy': 'supply_demand_v2',
                      'is_paper': True})
    db.close_trade(t['id'], 12.0, 2.0, 'Take Profit', fees=0.0)
    rows = db.strategy_trades(env.alice_id, 'supply_demand_v2', True)
    row = next(r for r in rows if r['id'] == t['id'])
    assert isinstance(row['entry_time'], str) and isinstance(row['exit_time'], str)


# ------------------------------------------------------------- encoding
MOJIBAKE = re.compile('â€|â”|Ã[\u0080-ÿ—]')


def test_app_source_has_no_double_encoded_text():
    src = (ROOT / 'dashboard' / 'app.py').read_text(encoding='utf-8')
    assert not MOJIBAKE.search(src)


def test_blocker_messages_reach_the_browser_intact(env, client_for):
    env.db.update_user_settings(env.alice_id, paper_mode=True, bot_enabled=False)
    blockers = client_for(env.alice_id).get('/api/my_bot').get_json()['blockers']
    assert 'Your bot is stopped — press Start.' in blockers
    assert not any(MOJIBAKE.search(b) for b in blockers)


# ----------------------------------------------------------- JS hygiene
def test_js_has_no_hardcoded_money():
    for name in ('dashboard.js', 've-core.js'):
        src = (JS / name).read_text(encoding='utf-8')
        code = re.sub(r'//.*|/\*[\s\S]*?\*/', '', src)
        assert not re.search(r"['\"]\+?\$\d", code), name        # e.g. '$100', '+$0.00'
        assert not re.search(r"\$\s?10,?000", code), name        # the old "$10,000" demo base
        assert '24ms' not in code, name
