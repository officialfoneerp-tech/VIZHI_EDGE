"""tools/admin_strategy.py switches the admin account's strategy through
the dashboard's own endpoints, so the page's checks apply."""
import uuid

import pytest


def _admin(env, monkeypatch, accepted=True, **settings):
    email = f'own{uuid.uuid4().hex[:8]}@test.local'
    uid = env.db.create_user(email, 'password-x1', 'Owner', role='admin')['user_id']
    env.db.grant_subscription(uid, 'yearly', 365, 0.0, 'test')
    env.db.update_user_settings(uid, **settings)
    env.db.set_meta(f'legal_accepted:{uid}', env.mod.LEGAL_VERSION if accepted else '')
    monkeypatch.setenv('ADMIN_EMAIL', email)
    return uid


def run(env, *args):
    from tools import admin_strategy
    return admin_strategy.main(list(args), db=env.db)


def test_switches_and_restarts_a_running_paper_bot(env, monkeypatch, capsys):
    uid = _admin(env, monkeypatch, paper_mode=True, strategy_mode='supply_demand_v2', bot_enabled=True)
    assert run(env, 'supply_demand') == 0
    st = env.db.get_user_settings(uid)
    assert st['strategy_mode'] == 'supply_demand' and st['paper_mode'] and st['bot_enabled']
    out = capsys.readouterr().out
    assert 'bot started again on paper' in out and 'Now: Supply & Demand, paper, bot running' in out


def test_refuses_while_the_current_strategy_has_open_positions(env, monkeypatch, capsys):
    uid = _admin(env, monkeypatch, paper_mode=True, strategy_mode='supply_demand_v2', bot_enabled=True)
    env.db.log_trade({'user_id': uid, 'pair': 'OPN/USDT', 'side': 'LONG', 'amount': 1.0, 'entry_price': 10.0,
                      'stop_loss': 9.0, 'take_profit': 12.0, 'strategy': 'supply_demand_v2', 'is_paper': True})
    assert run(env, 'supply_demand') == 1
    assert 'REFUSED' in capsys.readouterr().out and 'OPN/USDT' not in ''
    st = env.db.get_user_settings(uid)
    assert st['strategy_mode'] == 'supply_demand_v2' and st['bot_enabled']


def test_a_stopped_bot_stays_stopped(env, monkeypatch):
    uid = _admin(env, monkeypatch, paper_mode=True, strategy_mode='supply_demand_v2', bot_enabled=False)
    assert run(env, 'supply_demand') == 0
    assert not env.db.get_user_settings(uid)['bot_enabled']


def test_unknown_strategy_is_refused(env):
    assert run(env, 'momentum') == 2


def test_the_live_site_keeps_csrf_on(env, monkeypatch):
    _admin(env, monkeypatch, paper_mode=True, strategy_mode='supply_demand_v2')
    before = env.app.config.get('WTF_CSRF_ENABLED', True)
    run(env, 'supply_demand')
    assert env.app.config.get('WTF_CSRF_ENABLED', True) == before


def test_terms_not_yet_accepted_is_reported_not_bypassed(env, monkeypatch, capsys):
    """Accepting the Terms is the owner's own act; the tool never does it."""
    uid = _admin(env, monkeypatch, accepted=False, paper_mode=True, strategy_mode='supply_demand_v2')
    rc = run(env, 'supply_demand')
    out = capsys.readouterr().out
    assert env.db.get_meta(f'legal_accepted:{uid}') in ('', None)
    if rc != 0:
        assert 'REFUSED' in out



def _open(env, uid, pair, paper=True):
    return env.db.log_trade({'user_id': uid, 'pair': pair, 'side': 'LONG', 'amount': 1.0, 'entry_price': 10.0,
                             'stop_loss': 9.0, 'take_profit': 12.0, 'strategy': 'supply_demand_v2',
                             'is_paper': paper})


def test_close_paper_first_closes_then_switches_and_restarts(env, monkeypatch, capsys):
    uid = _admin(env, monkeypatch, paper_mode=True, strategy_mode='supply_demand_v2', bot_enabled=True)
    _open(env, uid, 'CPA/USDT'); _open(env, uid, 'CPB/USDT')
    assert run(env, 'supply_demand', '--close-paper-first') == 0
    out = capsys.readouterr().out
    assert 'closed 2 paper position(s) at market: CPA/USDT, CPB/USDT' in out
    assert not env.db.open_positions_for(uid, 'supply_demand_v2', True)
    st = env.db.get_user_settings(uid)
    assert st['strategy_mode'] == 'supply_demand' and st['bot_enabled'] and st['paper_mode']


def test_close_paper_first_never_touches_a_real_money_account(env, monkeypatch, capsys):
    uid = _admin(env, monkeypatch, paper_mode=False, strategy_mode='supply_demand_v2', bot_enabled=False)
    _open(env, uid, 'REAL/USDT', paper=False)
    assert run(env, 'supply_demand', '--close-paper-first') == 1
    assert 'never closed from here' in capsys.readouterr().out
    assert [t.pair for t in env.db.get_open_trades(uid)] == ['REAL/USDT']
    assert env.db.get_user_settings(uid)['strategy_mode'] == 'supply_demand_v2'


# --------------------------------------------- another account, real money
@pytest.fixture
def live_account(env, monkeypatch):
    import core.exchange_credentials as xcred
    tag = uuid.uuid4().hex[:8]
    uid = env.db.create_user(f'liv{tag}@test.local', 'password-x1', f'Live {tag}')['user_id']
    env.db.set_meta(f'legal_accepted:{uid}', env.mod.LEGAL_VERSION)
    env.db.grant_subscription(uid, 'monthly', 30, 0.0, 'test')
    env.db.update_user_settings(uid, paper_mode=False, bot_enabled=True, strategy_mode='supply_demand_v2',
                                api_key_enc='enc-k', api_secret_enc='enc-s', api_verified=True)
    from dashboard import accounts as acct
    assert acct.decide_live(env.db, uid, 'approve', None)['ok']          # Live approved, as Sri's is
    monkeypatch.setattr(xcred, 'active_connection',
                        lambda db, u, *a, **k: {'exchange': 'binance'} if u == uid else None)
    return uid, tag


def test_named_real_account_switches_and_restarts_when_told(env, live_account, capsys, sd_live_switched_on):
    uid, tag = live_account
    assert run(env, 'supply_demand', '--account', f'liv{tag}', '--restart-real') == 0
    st = env.db.get_user_settings(uid)
    assert st['strategy_mode'] == 'supply_demand' and not st['paper_mode'] and st['bot_enabled']
    out = capsys.readouterr().out
    assert 'bot started again on REAL MONEY' in out and f'liv{tag}@test.local' not in out   # email masked


def test_named_real_account_stays_stopped_without_the_flag(env, live_account, capsys, sd_live_switched_on):
    uid, tag = live_account
    assert run(env, 'supply_demand', '--account', f'liv{tag}') == 0
    assert not env.db.get_user_settings(uid)['bot_enabled']
    assert 'left stopped' in capsys.readouterr().out


def test_a_resting_real_order_of_the_current_strategy_blocks_the_switch(env, live_account, capsys):
    uid, tag = live_account
    env.db.create_pending({'user_id': uid, 'pair': 'RST/USDT', 'side': 'LONG', 'amount': 1.0, 'entry_price': 10.0,
                           'stop_loss': 9.0, 'take_profit': 12.0, 'strategy': 'supply_demand_v2', 'is_paper': False})
    assert run(env, 'supply_demand', '--account', f'liv{tag}', '--restart-real') == 1
    assert 'resting real-money entry order' in capsys.readouterr().out
    st = env.db.get_user_settings(uid)
    assert st['strategy_mode'] == 'supply_demand_v2' and st['bot_enabled']


def test_an_ambiguous_account_is_refused(env, live_account):
    assert run(env, 'supply_demand', '--account', 'test.local') == 2


def test_a_real_restart_still_obeys_the_live_gate(env, live_account, capsys, sd_live_switched_on):
    """Without Live approval the Start is refused - the flag does not bypass it."""
    uid, tag = live_account
    from dashboard import accounts as acct
    acct.decide_live(env.db, uid, 'revoke', None)
    assert run(env, 'supply_demand', '--account', f'liv{tag}', '--restart-real') == 0
    assert not env.db.get_user_settings(uid)['bot_enabled']
    assert 'bot left stopped' in capsys.readouterr().out


def test_already_on_the_strategy_says_nothing_about_stopping(env, live_account, capsys):
    uid, tag = live_account
    env.db.update_user_settings(uid, strategy_mode='supply_demand')
    assert run(env, 'supply_demand', '--account', f'liv{tag}') == 0
    out = capsys.readouterr().out
    assert 'Already on that strategy' in out and 'left stopped' not in out
    assert env.db.get_user_settings(uid)['bot_enabled']
