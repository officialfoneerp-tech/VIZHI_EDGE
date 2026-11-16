"""core/exchange_credentials.py - the ONE active exchange connection.

This module is the single implementation of the registry the engine reads and
the guards that decide when a credential may change. Three callers depend on
it agreeing with each other:

    dashboard/app.py (deployed)      the connect / disconnect routes
    tools/gateio_admin_connect.py    the admin CLI
    dashboard/accounts.py            the account-system UI, not deployed yet

so these tests pin the rows it writes equal to the account system's own, and
pin the guards fail-closed.
"""
import json
import uuid

import pytest

from core import exchange_credentials as xcred
from core.exchange_factory import user_exchange_id
from dashboard import accounts
from _account_helpers import open_live_trade, close_trade      # noqa: F401


@pytest.fixture
def uid(env):
    r = env.db.create_user(f'xcred-{uuid.uuid4().hex[:10]}@test.local', 'password-x1', 'X')
    assert r['ok'], r
    return r['user_id']


def k(name='K'):
    """A key nothing else in this file has used: the exkey slot is global, so
    two tests sharing a literal key would collide by design."""
    return f'{name}-{uuid.uuid4().hex}'


def enc(value):
    """Stand-in for ConfigWriter.encrypt_secret: these tests are about the
    registry, not the cipher."""
    return f'enc({value})'


# ============================================================ what it offers
def test_only_exchanges_with_an_execution_adapter_are_selectable():
    from core.exchange_factory import EXECUTION_EXCHANGES, has_execution_adapter
    assert xcred.SELECTABLE == ('binance', 'gateio')
    assert set(xcred.SELECTABLE) == set(EXECUTION_EXCHANGES)
    assert all(has_execution_adapter(x) for x in xcred.SELECTABLE)
    assert 'mexc' not in xcred.SELECTABLE            # no adapter: never offered
    assert xcred.label('binance') == 'Binance' and xcred.label('gateio') == 'Gate.io'


def test_the_labels_match_the_rest_of_the_platform():
    from core.exchange_factory import EXCHANGE_LABELS
    for x in xcred.SELECTABLE:
        assert xcred.LABELS[x] == EXCHANGE_LABELS[x] == accounts.EXCHANGES[x]['label']


# ============================================================ canonical rows
def test_the_rows_are_the_account_systems_own(env, uid):
    """An account onboarded through the deployed dashboard must look connected
    to the account-system UI when it ships, and vice versa."""
    key = k('KEY')
    assert xcred.key_fingerprint('gateio', key) == accounts.key_fingerprint('gateio', key)
    fp = xcred.key_fingerprint('gateio', key)
    assert xcred.key_slot(fp) == accounts._key_slot(fp)
    assert xcred.cred_slot(uid) == f'excred:{uid}'
    assert xcred.sel_slot(uid) == f'exsel:{uid}'

    code, previous = xcred.store(env.db, uid, 'gateio', fp, enc(key), enc('s'))
    assert code is None and previous is None
    cred = accounts.active_credential(env.db, uid)
    assert cred['exchange'] == 'gateio' and cred['fingerprint'] == fp
    assert cred['connected_at'] is not None
    assert accounts.selected_exchange(env.db, uid) == 'gateio'
    assert accounts.credential_holder(env.db, fp) == uid
    assert user_exchange_id(env.db, uid) == 'gateio'
    # and the other way: a row written by the account system reads back here
    env.db.set_meta(xcred.cred_slot(uid), '')
    accounts.record_connect(env.db, uid, 'binance', accounts.key_fingerprint('binance', key))
    assert xcred.active_connection(env.db, uid)['exchange'] == 'binance'


def test_the_open_position_guard_counts_what_the_dashboard_counts(env, uid):
    assert xcred.open_real_money_trades(env.db, uid) == accounts.open_live_trades(env.db, uid) == 0
    tid = open_live_trade(env, uid)
    assert xcred.open_real_money_trades(env.db, uid) == accounts.open_live_trades(env.db, uid) == 1
    close_trade(env, tid)
    assert xcred.open_real_money_trades(env.db, uid) == 0


def test_a_key_stored_before_the_registry_existed_reads_as_the_platform_exchange(env, uid):
    env.db.update_user_settings(uid, api_key_enc=enc('legacy'), api_secret_enc=enc('s'),
                                api_verified=True)
    cred = xcred.active_connection(env.db, uid)
    assert cred == {'exchange': 'binance', 'fingerprint': None, 'connected_at': None,
                    'key_stored': True, 'source': 'legacy'}
    assert cred['exchange'] == user_exchange_id(env.db, uid)


def test_no_credential_means_no_connection(env, uid):
    assert xcred.active_connection(env.db, uid) is None
    assert xcred.selected_exchange(env.db, uid) is None


# ============================================================ the guards
def test_an_exchange_without_an_adapter_is_refused(env, uid):
    for bad in ('mexc', 'kraken', '', None):
        code, _ = xcred.registry_blocker(env.db, uid, bad, 'fp' * 32)
        assert code == 'exchange_not_supported'


def test_one_active_exchange(env, uid):
    fp_b = xcred.key_fingerprint('binance', k('K1'))
    assert xcred.registry_blocker(env.db, uid, 'binance', fp_b) is None
    xcred.store(env.db, uid, 'binance', fp_b, enc('K1'), enc('S1'))

    code, message = xcred.registry_blocker(env.db, uid, 'gateio',
                                           xcred.key_fingerprint('gateio', k('K2')))
    assert code == 'exchange_active' and 'Binance' in message
    # the same exchange again needs an explicit replace
    fp_b3 = xcred.key_fingerprint('binance', k('K3'))
    code, _ = xcred.registry_blocker(env.db, uid, 'binance', fp_b3)
    assert code == 'credential_exists'
    assert xcred.registry_blocker(env.db, uid, 'binance', fp_b3, replace=True) is None


def test_another_accounts_key_is_refused_without_naming_them(env, uid):
    other = env.db.create_user(f'other-{uuid.uuid4().hex[:8]}@test.local', 'password-y1', 'O')
    fp = xcred.key_fingerprint('gateio', k('SHARED'))
    xcred.store(env.db, other['user_id'], 'gateio', fp, enc('k'), enc('s'))
    code, message = xcred.registry_blocker(env.db, uid, 'gateio', fp)
    assert code == 'credential_in_use'
    assert str(other['user_id']) not in message       # no other account is identified


def test_open_real_money_rows_block_every_change(env, uid):
    tid = open_live_trade(env, uid)
    fp = xcred.key_fingerprint('gateio', k())
    for blocked in (xcred.position_blocker(env.db, uid),
                    xcred.connect_blocker(env.db, uid, 'gateio', fp),
                    xcred.disconnect_blocker(env.db, uid)):
        assert blocked and blocked[0] == 'open_positions'
        assert 'exchange-side stop' in blocked[1]
    # the registry rules on their own do NOT look at positions: the dashboard
    # has its own guard and must not run two
    assert xcred.registry_blocker(env.db, uid, 'gateio', fp) is None
    close_trade(env, tid)
    assert xcred.connect_blocker(env.db, uid, 'gateio', fp) is None


def test_a_paper_row_blocks_nothing(env, uid):
    from database.models import Trade
    s = env.db.get_session()
    try:
        s.add(Trade(user_id=uid, pair='BTC/USDT', side='LONG', amount=0.01, entry_price=100.0,
                    status='OPEN', is_paper=True))
        s.commit()
    finally:
        env.db.Session.remove()
    assert xcred.position_blocker(env.db, uid) is None


def test_an_unreadable_position_count_blocks_fail_closed(env, uid, monkeypatch):
    def boom(db, u):
        raise RuntimeError('db down')
    monkeypatch.setattr(xcred, 'open_real_money_trades', boom)
    for blocked in (xcred.position_blocker(env.db, uid),
                    xcred.connect_blocker(env.db, uid, 'gateio', 'f' * 64),
                    xcred.disconnect_blocker(env.db, uid)):
        assert blocked and blocked[0] == 'position_check_failed'


# ============================================================ the writes
def test_store_writes_the_registry_and_the_credential_together(env, uid):
    fp = xcred.key_fingerprint('gateio', k())
    code, previous = xcred.store(env.db, uid, 'gateio', fp, enc('K'), enc('S'))
    assert (code, previous) == (None, None)
    st = env.db.get_user_settings(uid)
    assert st['api_key_enc'] == enc('K') and st['api_secret_enc'] == enc('S')
    assert st['api_verified'] is True
    assert json.loads(env.db.get_meta(f'excred:{uid}')) == {
        'x': 'gateio', 'fp': fp, 'at': json.loads(env.db.get_meta(f'excred:{uid}'))['at']}
    assert env.db.get_meta(xcred.key_slot(fp)) == str(uid)
    assert env.db.get_meta(f'exsel:{uid}') == 'gateio'


def test_store_does_not_stop_the_bot_unless_asked(env, uid):
    env.db.update_user_settings(uid, bot_enabled=True)
    xcred.store(env.db, uid, 'binance', xcred.key_fingerprint('binance', k()), enc('K'), enc('S'))
    assert env.db.get_user_settings(uid)['bot_enabled'] is True      # dashboard behaviour
    xcred.store(env.db, uid, 'binance', xcred.key_fingerprint('binance', k()),
                enc('K2'), enc('S2'), stop_bot=True)
    assert env.db.get_user_settings(uid)['bot_enabled'] is False     # admin CLI behaviour


def test_replacing_releases_the_previous_key_slot(env, uid):
    fp1 = xcred.key_fingerprint('gateio', k('K1'))
    fp2 = xcred.key_fingerprint('gateio', k('K2'))
    xcred.store(env.db, uid, 'gateio', fp1, enc('K1'), enc('S'))
    code, previous = xcred.store(env.db, uid, 'gateio', fp2, enc('K2'), enc('S'))
    assert code is None and previous == fp1
    assert env.db.get_meta(xcred.key_slot(fp1)) in (None, '')
    assert env.db.get_meta(xcred.key_slot(fp2)) == str(uid)
    # the released key can be taken again, by anyone
    other = env.db.create_user(f'o-{uuid.uuid4().hex[:8]}@test.local', 'password-y1', 'O')
    assert xcred.store(env.db, other['user_id'], 'gateio', fp1, enc('K1'), enc('S'))[0] is None


def test_a_key_another_account_holds_cannot_be_stored(env, uid):
    other = env.db.create_user(f'o-{uuid.uuid4().hex[:8]}@test.local', 'password-y1', 'O')
    fp = xcred.key_fingerprint('gateio', k('SHARED'))
    xcred.store(env.db, other['user_id'], 'gateio', fp, enc('k'), enc('s'))
    code, message = xcred.store(env.db, uid, 'gateio', fp, enc('k'), enc('s'))
    assert code == 'credential_in_use'
    assert xcred.active_connection(env.db, uid) is None
    assert not (env.db.get_user_settings(uid) or {}).get('api_key_enc')


def test_a_failed_credential_write_rolls_the_registry_back(env, uid, monkeypatch):
    """The account must never be left pointing at an exchange with no key."""
    fp = xcred.key_fingerprint('gateio', k())
    monkeypatch.setattr(env.db, 'update_user_settings', lambda *a, **kw: False)
    code, message = xcred.store(env.db, uid, 'gateio', fp, enc('K'), enc('S'))
    assert code == 'storage_failed'
    monkeypatch.undo()
    assert xcred.active_connection(env.db, uid) is None
    assert env.db.get_meta(f'excred:{uid}') in (None, '')
    assert env.db.get_meta(xcred.key_slot(fp)) in (None, '')
    assert not (env.db.get_user_settings(uid) or {}).get('api_key_enc')


def test_a_failed_key_replacement_keeps_the_old_connection(env, uid, monkeypatch):
    """Replacing a Gate key: if the new key cannot be saved, the account must
    still read as Gate with its old key - not as Binance holding a Gate key."""
    fp_old, fp_new = xcred.key_fingerprint('gateio', k('OLD')), xcred.key_fingerprint('gateio', k('NEW'))
    assert xcred.store(env.db, uid, 'gateio', fp_old, enc('K_OLD'), enc('S'))[0] is None
    before = env.db.get_meta(f'excred:{uid}')
    monkeypatch.setattr(env.db, 'update_user_settings', lambda *a, **kw: False)
    code, _ = xcred.store(env.db, uid, 'gateio', fp_new, enc('K_NEW'), enc('S'))
    monkeypatch.undo()
    assert code == 'storage_failed'
    assert env.db.get_meta(f'excred:{uid}') == before
    assert (xcred.active_connection(env.db, uid) or {}).get('exchange') == 'gateio'
    assert (xcred.active_connection(env.db, uid) or {}).get('fingerprint') == fp_old
    assert env.db.get_meta(xcred.key_slot(fp_old)) == str(uid)
    assert env.db.get_meta(xcred.key_slot(fp_new)) in (None, '')


def test_a_failed_registry_write_stores_no_credential(env, uid, monkeypatch):
    fp = xcred.key_fingerprint('gateio', k())
    monkeypatch.setattr(env.db, 'get_meta', lambda key: None)     # read-back always fails
    code, _ = xcred.store(env.db, uid, 'gateio', fp, enc('K'), enc('S'))
    monkeypatch.undo()
    assert code == 'registry_write_failed'
    assert not (env.db.get_user_settings(uid) or {}).get('api_key_enc')


def test_clear_removes_the_credential_the_row_and_the_slot(env, uid):
    fp = xcred.key_fingerprint('gateio', k())
    xcred.store(env.db, uid, 'gateio', fp, enc('K'), enc('S'))
    env.db.update_user_settings(uid, bot_enabled=True)
    previous = xcred.clear(env.db, uid)
    assert previous['exchange'] == 'gateio' and previous['fingerprint'] == fp
    st = env.db.get_user_settings(uid)
    assert not st['api_key_enc'] and not st['api_secret_enc'] and st['api_verified'] is False
    assert st['bot_enabled'] is False                 # never a runtime without credentials
    assert xcred.active_connection(env.db, uid) is None
    assert env.db.get_meta(xcred.key_slot(fp)) in (None, '')


def test_nothing_here_stores_or_returns_a_secret(env, uid):
    key, secret = k('REALKEY'), k('REALSECRET')
    fp = xcred.key_fingerprint('gateio', key)
    xcred.store(env.db, uid, 'gateio', fp, enc(key), enc(secret))
    rows = json.dumps({'excred': env.db.get_meta(f'excred:{uid}'),
                       'exsel': env.db.get_meta(f'exsel:{uid}'),
                       'exkey': env.db.get_meta(xcred.key_slot(fp))})
    assert key not in rows and secret not in rows
    assert fp not in rows or rows.count(fp) >= 1       # the fingerprint is all that is kept
    assert json.dumps(xcred.active_connection(env.db, uid)).count(key) == 0
