"""tools/go_live.py: an account goes to real money only when nothing blocks
it, through the dashboard's own endpoints; a report run changes nothing."""
import uuid

import pytest


class FakeEx:
    def __init__(self, wallet):
        self.wallet = wallet

    def get_margin_snapshot(self, require_positive=True):
        return {'wallet': self.wallet, 'available': self.wallet, 'position_margin': 0.0, 'order_margin': 0.0}


@pytest.fixture
def account(env, monkeypatch):
    import core.exchange_credentials as xcred
    tag = uuid.uuid4().hex[:8]
    admin_email = f'own{tag}@test.local'
    admin = env.db.create_user(admin_email, 'password-x1', 'Owner', role='admin')['user_id']
    uid = env.db.create_user(f'sri{tag}@test.local', 'password-x1', f'Sri {tag}')['user_id']
    for u in (admin, uid):
        env.db.set_meta(f'legal_accepted:{u}', env.mod.LEGAL_VERSION)
    env.db.grant_subscription(uid, 'monthly', 30, 0.0, 'test')
    env.db.update_user_settings(uid, paper_mode=True, bot_enabled=True, strategy_mode='supply_demand',
                                api_key_enc='enc-k', api_secret_enc='enc-s', api_verified=True,
                                risk_per_trade_percent=1.0)
    monkeypatch.setenv('ADMIN_EMAIL', admin_email)
    monkeypatch.setattr(xcred, 'active_connection', lambda db, u, *a, **k: {'exchange': 'binance'} if u == uid else None)
    wallet = {'v': 120.0}
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: FakeEx(wallet['v']) if u == uid else None)
    return {'uid': uid, 'tag': tag, 'wallet': wallet}


def run(env, *args):
    from tools import go_live
    return go_live.main(list(args), db=env.db)


def test_report_only_changes_nothing(env, account, capsys, sd_live_switched_on):
    assert run(env, '--account', f'sri{account["tag"]}') == 0
    out = capsys.readouterr().out
    assert 'nothing blocks real money (report only - nothing changed)' in out
    assert 'futures wallet 120.0 USDT' in out and '1.0% per trade' in out
    st = env.db.get_user_settings(account['uid'])
    assert st['paper_mode'] and st['bot_enabled']


def test_apply_approves_switches_and_starts(env, account, capsys, sd_live_switched_on):
    assert run(env, '--account', f'sri{account["tag"]}', '--apply') == 0
    out = capsys.readouterr().out
    assert 'Live approved by the admin' in out and 'switched to REAL MONEY' in out
    st = env.db.get_user_settings(account['uid'])
    assert not st['paper_mode'] and st['bot_enabled']
    from dashboard import accounts as acct
    assert acct.live_state(env.db, env.db.get_user(account['uid']))['allowed']


def test_an_empty_wallet_blocks(env, account, capsys):
    account['wallet']['v'] = 0.0
    assert run(env, '--account', f'sri{account["tag"]}', '--apply') == 1
    assert 'fund it first' in capsys.readouterr().out
    assert env.db.get_user_settings(account['uid'])['paper_mode']


def test_adaptive_never_goes_live(env, account, capsys):
    env.db.update_user_settings(account['uid'], strategy_mode='adaptive')
    assert run(env, '--account', f'sri{account["tag"]}', '--apply') == 1
    assert 'BLOCKED: strategy' in capsys.readouterr().out
    assert env.db.get_user_settings(account['uid'])['paper_mode']


def test_open_paper_positions_block(env, account, capsys):
    env.db.log_trade({'user_id': account['uid'], 'pair': 'PPR/USDT', 'side': 'LONG', 'amount': 1.0,
                      'entry_price': 10.0, 'stop_loss': 9.0, 'take_profit': 12.0,
                      'strategy': 'supply_demand', 'is_paper': True})
    assert run(env, '--account', f'sri{account["tag"]}', '--apply') == 1
    assert 'open paper position' in capsys.readouterr().out
    assert env.db.get_user_settings(account['uid'])['paper_mode']


def test_safe_mode_blocks(env, account, capsys):
    env.db.set_user_health_status(account['uid'], 'SAFE', 'stop not verified')
    assert run(env, '--account', f'sri{account["tag"]}', '--apply') == 1
    assert 'SAFE mode' in capsys.readouterr().out


def test_the_admin_and_ambiguous_names_are_refused(env, account):
    assert run(env, '--account', 'own' + account['tag']) == 2
    assert run(env, '--account', 'test.local') == 2


def test_engine_lines_for_the_account_only(tmp_path, capsys):
    from tools import go_live
    log = tmp_path / 'bot.log'
    log.write_text('x [user 2] runtime started (LIVE)\nx [user 12] other\nx [user 2] placed zone order\n')
    go_live._engine_lines(2, path=log)
    out = capsys.readouterr().out
    assert 'runtime started (LIVE)' in out and 'placed zone order' in out and 'other' not in out


def test_engine_lines_include_the_venues_market_data(tmp_path, capsys):
    from tools import go_live
    log = tmp_path / 'bot.log'
    log.write_text('a Universe for gateio: native ranking (420 listed -> 150 capped)\n'
                   'b Market data for gateio: 149 of 150 pairs (470 tradable, capped at 150) in 6.2s\n'
                   'c Market data for binance: whatever\n')
    go_live._engine_lines(2, path=log, exchange='gateio')
    out = capsys.readouterr().out
    assert '149 of 150 pairs' in out and '420 listed' in out and 'binance' not in out


def test_engine_lines_never_print_an_email(tmp_path, capsys):
    from tools import go_live
    log = tmp_path / 'bot.log'
    log.write_text('x [user 2] someone.long@gmail.com — runtime started (trading)\n')
    go_live._engine_lines(2, path=log)
    out = capsys.readouterr().out
    assert 'someone.long@gmail.com' not in out and 'som…@gmail.com' in out



class FakeGate(FakeEx):
    def __init__(self, wallet, positions, triggers):
        super().__init__(wallet)
        self.positions, self.triggers = positions, triggers

    def fetch_positions_cached(self, max_age_s=30):
        return self.positions

    def fetch_account_trigger_orders(self):
        return [{'algoId': a} for a in self.triggers]


def test_open_real_trades_show_whether_the_exchange_holds_their_stop(env, account, monkeypatch, capsys):
    uid = account['uid']
    a = env.db.log_trade({'user_id': uid, 'pair': 'PRO/USDT', 'side': 'SHORT', 'amount': 2.0, 'entry_price': 10.0,
                          'stop_loss': 11.0, 'take_profit': 8.0, 'strategy': 'supply_demand', 'is_paper': False,
                          'stop_order_id': 'trg-1', 'tp_order_id': 'trg-2'})
    b = env.db.log_trade({'user_id': uid, 'pair': 'NAK/USDT', 'side': 'LONG', 'amount': 1.0, 'entry_price': 5.0,
                          'stop_loss': 4.5, 'take_profit': 6.0, 'strategy': 'supply_demand', 'is_paper': False,
                          'stop_order_id': 'trg-9'})
    fake = FakeGate(50.0, [{'symbol': 'PRO/USDT:USDT', 'contracts': 2.0}], ['trg-1', 'trg-2'])   # ccxt's swap name
    monkeypatch.setattr(env.mod, '_user_exchange', lambda u: fake)
    run(env, '--account', f'sri{account["tag"]}')
    out = capsys.readouterr().out
    assert 'PRO/USDT SHORT 2.0 @ 10.0: stop 11.0 [on the exchange], target 8.0 [on the exchange], exchange position size 2.0' in out
    assert 'NAK/USDT LONG 1.0 @ 5.0: stop 4.5 [MISSING on the exchange], target 6.0 [NOT SET], exchange position NOT FOUND' in out


def test_dust_left_after_a_withdrawal_blocks(env, account, capsys):
    """Seen live: 9.648e-09 USDT after the owner moved the funds out."""
    account['wallet']['v'] = 9.648e-09
    assert run(env, '--account', f'sri{account["tag"]}') == 1
    assert 'holds under 1 USDT - fund it first' in capsys.readouterr().out
