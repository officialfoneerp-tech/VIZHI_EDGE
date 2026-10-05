"""The admin Gate.io onboarding tool (tools/gateio_admin_connect.py).

It is the only way to connect Gate.io until the account-system UI ships, so it
has to carry the guards the dashboard carries - by itself, because production
has no dashboard/accounts.py. These tests pin that:

  * a verified key is stored ENCRYPTED and the user's one connection slot
    points at Gate.io, in exactly the shape the engine reads;
  * a key that fails verification, a second exchange, a key another account
    holds, an unreadable position count and an open real-money row each refuse
    and write NOTHING;
  * Live permission, paper/real mode and Gate.io's global LIVE switch are
    never touched;
  * the registry it writes is byte-identical to dashboard/accounts.py's, so
    the deployed engine and the undeployed UI agree with it;
  * the key and secret never reach stdout, the audit log, the database or the
    logs in the clear.

Gate.io is the REST simulator behind a real ccxt client. No network, no real
credentials, no orders.
"""
import importlib.util
import json
import logging
import pathlib
import uuid

import pytest
from sqlalchemy import text

import gate_sim as gs
from core.gateio_handler import GateioHandler
from dashboard import accounts
from test_public_accounts import open_live_trade, close_trade, actions      # noqa: F401

ROOT = pathlib.Path(__file__).resolve().parents[1]
CFG = {'market_type': 'futures', 'dry_run': True, 'exchange': 'binance',
       'risk': {'leverage': {'default': 10}, 'margin_mode': 'isolated'}}


@pytest.fixture(scope='module')
def tool():
    """tools/gateio_admin_connect.py imported without running it."""
    spec = importlib.util.spec_from_file_location(
        'gateio_admin_connect', ROOT / 'tools' / 'gateio_admin_connect.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def gate_live_off(monkeypatch):
    """Gate.io LIVE is globally disabled - onboarding must not depend on it,
    and must not turn it on."""
    monkeypatch.delenv('LIVE_ENABLED_EXCHANGES', raising=False)
    monkeypatch.delenv('LIVE_DISABLED_EXCHANGES', raising=False)


@pytest.fixture
def uid(env):
    """A fresh account, nothing connected."""
    email = f'gate-admin-{uuid.uuid4().hex[:10]}@test.local'
    r = env.db.create_user(email, 'password-x1', 'Gate Admin Test')
    assert r['ok'], r
    return r['user_id']


def email_of(env, uid):
    return env.db.get_user(uid)['email']


def gate_key(kind=gs.GOOD_KEY):
    return f'{kind}-{uuid.uuid4().hex}'


def factory_for(sim):
    def make(cfg, **kw):
        return GateioHandler(cfg, client_class=sim.client_class(), **kw)
    return make


def run_connect(tool, env, uid, *, sim=None, key=None, secret=None, **kw):
    sim = sim or gs.GateSim()
    key = key or gate_key()
    secret = secret or ('gatesecret-' + uuid.uuid4().hex)
    kw.setdefault('email', email_of(env, uid))
    r = tool.connect(env.db, CFG, uid, key, secret, handler_factory=factory_for(sim), **kw)
    return r, key, secret, sim


def meta_rows(env, uid):
    """Every bot_state row this tool could have written."""
    with env.db.engine.connect() as c:
        rows = c.execute(text("SELECT key, value FROM bot_state WHERE key LIKE :a OR key LIKE :b "
                              "OR key LIKE :d"),
                         {'a': f'excred:{uid}', 'b': f'exsel:{uid}', 'd': 'exkey:%'}).all()
    return {k: v for k, v in rows}


def settings_of(env, uid):
    st = env.db.get_user_settings(uid) or {}
    return {k: st.get(k) for k in ('api_key_enc', 'api_secret_enc', 'api_verified',
                                   'bot_enabled', 'paper_mode', 'health_status')}


def nothing_stored(env, uid):
    st = settings_of(env, uid)
    return (not st['api_key_enc'] and not st['api_secret_enc'] and not st['api_verified']
            and env.db.get_meta(f'excred:{uid}') in (None, '')
            and env.db.get_meta(f'exsel:{uid}') in (None, ''))


# ====================================================== a valid connection
def test_a_verified_key_is_stored_encrypted_and_points_the_user_at_gateio(tool, env, uid, caplog):
    caplog.set_level(logging.DEBUG)
    from core.config_writer import ConfigWriter
    from core.exchange_factory import user_exchange_id
    cw = ConfigWriter()

    r, key, secret, sim = run_connect(tool, env, uid, apply=True)
    assert r.ok and r.applied and r.code is None, (r.code, r.error)

    # the exchange was asked, and only asked
    assert sim.calls('GET', '/futures/usdt/accounts')
    assert not sim.calls('POST')

    st = env.db.get_user_settings(uid)
    assert st['api_verified'] and st['api_key_enc'] and st['api_secret_enc']
    assert key not in st['api_key_enc'] and secret not in st['api_secret_enc']
    assert cw.decrypt_secret(st['api_key_enc']) == key
    assert cw.decrypt_secret(st['api_secret_enc']) == secret

    # the registry the ENGINE reads
    assert user_exchange_id(env.db, uid) == 'gateio'
    stored = json.loads(env.db.get_meta(f'excred:{uid}'))
    assert stored['x'] == 'gateio'
    assert stored['fp'] == tool.key_fingerprint('gateio', key)
    assert key not in json.dumps(stored) and secret not in json.dumps(stored)
    assert env.db.get_meta(f'exsel:{uid}') == 'gateio'
    assert env.db.get_meta(tool.key_slot(stored['fp'])) == str(uid)

    assert 'connect_exchange' in actions(env, None, like=f'user={uid} %')
    for haystack in (json.dumps(r.checks), json.dumps(r.report), caplog.text,
                     json.dumps(meta_rows(env, uid))):
        assert key not in haystack and secret not in haystack
    assert r.report['fingerprint'] == tool.key_fingerprint('gateio', key)[:12]


def test_preflight_runs_every_check_and_writes_nothing(tool, env, uid):
    r, key, secret, sim = run_connect(tool, env, uid, apply=False)
    assert r.ok and not r.applied and r.report['stored'] is False
    assert sim.calls('GET', '/futures/usdt/accounts')       # the key WAS verified
    assert nothing_stored(env, uid)
    assert [n for n, s, _ in r.checks if s == 'FAIL'] == []


# ====================================================== bad credentials
@pytest.mark.parametrize('kind, sim_kw, code', [
    ('gatekey-BAD', {}, 'gateio_auth'),
    (gs.NO_FUTURES_KEY, {}, 'gateio_futures_permission'),
    (gs.READONLY_KEY, {}, 'gateio_read_only'),
    (gs.GOOD_KEY, {'dual_mode': True}, 'gateio_hedge_mode'),
])
def test_a_key_that_fails_verification_is_not_stored(tool, env, uid, caplog, kind, sim_kw, code):
    caplog.set_level(logging.DEBUG)
    r, key, secret, _ = run_connect(tool, env, uid, apply=True, sim=gs.GateSim(**sim_kw),
                                    key=gate_key(kind))
    assert not r.ok and r.code == code, (r.code, r.error)
    assert 'Gate.io' in r.error
    assert nothing_stored(env, uid)
    # a safe message only: no exchange error text, no credentials
    body = json.dumps(r.checks) + r.error
    for raw in ('INVALID_KEY', 'FORBIDDEN', 'READ_ONLY', '"label"', key, secret):
        assert raw not in body
    assert secret not in caplog.text


def test_a_gate_outage_is_not_reported_as_a_bad_key(tool, env, uid):
    import ccxt
    sim = gs.GateSim()
    sim.inject('GET', '/futures/usdt/accounts', ccxt.RequestTimeout)
    r, *_ = run_connect(tool, env, uid, apply=True, sim=sim)
    assert not r.ok and r.code == 'gateio_network'
    assert nothing_stored(env, uid)


def test_missing_environment_credentials_refuse_before_anything_else(tool, env, uid):
    r = tool.connect(env.db, CFG, uid, '', '', apply=True)
    assert not r.ok and r.code == 'credentials_missing'
    assert 'GATEIO_API_KEY' in r.error
    assert nothing_stored(env, uid)


# ====================================================== one active exchange
def test_a_binance_connection_is_never_replaced_silently(tool, env, uid):
    """The deployed dashboard stores a Binance key with no registry row: the
    engine reads that account as Binance, so Gate.io must be refused."""
    from core.exchange_factory import user_exchange_id
    env.db.update_user_settings(uid, api_key_enc='enc-binance-key',
                                api_secret_enc='enc-binance-secret', api_verified=True)
    before = settings_of(env, uid)

    r, *_ = run_connect(tool, env, uid, apply=True)
    assert not r.ok and r.code == 'exchange_active'
    assert 'Binance' in r.error
    assert settings_of(env, uid) == before                  # the Binance key is untouched
    assert env.db.get_meta(f'excred:{uid}') in (None, '')
    assert user_exchange_id(env.db, uid) == 'binance'


def test_a_registered_other_exchange_also_refuses(tool, env, uid):
    accounts.record_connect(env.db, uid, 'binance', accounts.key_fingerprint('binance', 'K1'))
    env.db.update_user_settings(uid, api_key_enc='enc', api_secret_enc='enc', api_verified=True)
    r, *_ = run_connect(tool, env, uid, apply=True)
    assert not r.ok and r.code == 'exchange_active'
    assert json.loads(env.db.get_meta(f'excred:{uid}'))['x'] == 'binance'


def test_a_second_gate_key_needs_replace(tool, env, uid):
    r1, key1, _, _ = run_connect(tool, env, uid, apply=True)
    assert r1.ok
    before = settings_of(env, uid)
    r2, key2, _, _ = run_connect(tool, env, uid, apply=True)
    assert not r2.ok and r2.code == 'credential_exists'
    assert settings_of(env, uid) == before
    assert json.loads(env.db.get_meta(f'excred:{uid}'))['fp'] == tool.key_fingerprint('gateio', key1)


def test_replace_swaps_the_key_and_stops_the_bot(tool, env, uid):
    r1, key1, _, _ = run_connect(tool, env, uid, apply=True)
    env.db.update_user_settings(uid, bot_enabled=True)
    r2, key2, _, _ = run_connect(tool, env, uid, apply=True, replace=True)
    assert r2.ok and r2.applied and r2.report['replacing'] is True
    assert json.loads(env.db.get_meta(f'excred:{uid}'))['fp'] == tool.key_fingerprint('gateio', key2)
    assert not env.db.get_user_settings(uid)['bot_enabled']
    # the old key's slot is released, the new one is held
    assert env.db.get_meta(tool.key_slot(tool.key_fingerprint('gateio', key1))) in (None, '')
    assert env.db.get_meta(tool.key_slot(tool.key_fingerprint('gateio', key2))) == str(uid)


def test_a_key_another_account_holds_is_refused(tool, env, uid):
    other = env.db.create_user(f'other-{uuid.uuid4().hex[:8]}@test.local', 'password-y1', 'O')
    r1, key, _, _ = run_connect(tool, env, other['user_id'], apply=True)
    assert r1.ok
    r2, *_ = run_connect(tool, env, uid, apply=True, key=key)
    assert not r2.ok and r2.code == 'credential_in_use'
    assert str(other['user_id']) in r2.error
    assert nothing_stored(env, uid)


# ====================================================== the real-money guard
def test_a_connection_is_refused_while_real_money_rows_are_open(tool, env, uid):
    tid = open_live_trade(env, uid)
    r, *_ = run_connect(tool, env, uid, apply=True)
    assert not r.ok and r.code == 'open_positions'
    assert nothing_stored(env, uid)
    close_trade(env, tid)


def test_replacing_a_key_is_refused_while_real_money_rows_are_open(tool, env, uid):
    r1, key1, _, _ = run_connect(tool, env, uid, apply=True)
    before = settings_of(env, uid)
    tid = open_live_trade(env, uid)
    r2, *_ = run_connect(tool, env, uid, apply=True, replace=True)
    assert not r2.ok and r2.code == 'open_positions'
    assert settings_of(env, uid) == before
    assert json.loads(env.db.get_meta(f'excred:{uid}'))['fp'] == tool.key_fingerprint('gateio', key1)
    close_trade(env, tid)


def test_disconnect_is_refused_while_real_money_rows_are_open(tool, env, uid):
    r1, key1, _, _ = run_connect(tool, env, uid, apply=True)
    before = settings_of(env, uid)
    tid = open_live_trade(env, uid)
    r = tool.disconnect(env.db, uid, email=email_of(env, uid), apply=True)
    assert not r.ok and r.code == 'open_positions'
    assert settings_of(env, uid) == before
    assert tool.active_connection(env.db, uid)['exchange'] == 'gateio'
    close_trade(env, tid)


def test_a_paper_row_does_not_block_anything(tool, env, uid):
    from database.models import Trade
    s = env.db.get_session()
    try:
        s.add(Trade(user_id=uid, pair='BTC/USDT', side='LONG', amount=0.01, entry_price=100.0,
                    status='OPEN', is_paper=True))
        s.commit()
    finally:
        env.db.Session.remove()
    r, *_ = run_connect(tool, env, uid, apply=True)
    assert r.ok and r.applied


def test_an_unreadable_position_count_blocks_every_write(tool, env, uid, monkeypatch):
    def boom(db, u):
        raise RuntimeError('db down')
    # the guard now lives in the canonical module both callers share
    monkeypatch.setattr('core.exchange_credentials.open_real_money_trades', boom)
    r, *_ = run_connect(tool, env, uid, apply=True)
    assert not r.ok and r.code == 'position_check_failed'
    assert nothing_stored(env, uid)
    d = tool.disconnect(env.db, uid, apply=True)
    assert not d.ok and d.code in ('position_check_failed', 'no_connection')


def test_disconnect_clears_the_credential_and_the_registry(tool, env, uid):
    r1, key, _, _ = run_connect(tool, env, uid, apply=True)
    assert r1.ok
    plan = tool.disconnect(env.db, uid, email=email_of(env, uid), apply=False)
    assert plan.ok and not plan.applied
    assert env.db.get_user_settings(uid)['api_key_enc']         # preflight wrote nothing

    r = tool.disconnect(env.db, uid, email=email_of(env, uid), apply=True)
    assert r.ok and r.applied
    st = env.db.get_user_settings(uid)
    assert not st['api_key_enc'] and not st['api_secret_enc'] and not st['api_verified']
    assert not st['bot_enabled']
    assert tool.active_connection(env.db, uid) is None
    assert env.db.get_meta(tool.key_slot(tool.key_fingerprint('gateio', key))) in (None, '')
    # the freed key can be connected again, by this user or another
    again, *_ = run_connect(tool, env, uid, apply=True, key=key)
    assert again.ok


def test_disconnect_with_nothing_connected_refuses(tool, env, uid):
    r = tool.disconnect(env.db, uid, apply=True)
    assert not r.ok and r.code == 'no_connection'


# ====================================================== scope of the tool
def test_only_gateio_is_accepted(tool, env, uid):
    for other in ('binance', 'mexc', 'kraken', ''):
        r = tool.connect(env.db, CFG, uid, gate_key(), 'gatesecret-' + uuid.uuid4().hex,
                         exchange=other, apply=True)
        assert not r.ok and r.code == 'exchange_not_supported', other
        assert nothing_stored(env, uid)


@pytest.mark.parametrize('key, secret', [
    (' ' + gs.GOOD_KEY, 'gatesecret-0123456789abcdef'),      # a copy-paste with whitespace
    (gs.GOOD_KEY, 'gatesecret-0123456789abcdef '),
    ('short', 'gatesecret-0123456789abcdef'),                # not an APIv4 credential
    (gs.GOOD_KEY, 'tiny'),
])
def test_a_malformed_credential_never_reaches_the_exchange(tool, env, uid, key, secret):
    sim = gs.GateSim()
    r = tool.connect(env.db, CFG, uid, key, secret, email=email_of(env, uid), apply=True,
                     handler_factory=factory_for(sim))
    assert not r.ok and r.code == 'credentials_invalid'
    assert not sim.requests                                  # nothing was sent to Gate.io
    assert nothing_stored(env, uid)


def test_the_email_must_match_the_user_id(tool, env, uid):
    r, *_ = run_connect(tool, env, uid, apply=True, email='someone-else@test.local')
    assert not r.ok and r.code == 'user_mismatch'
    assert nothing_stored(env, uid)


def test_an_unknown_user_refuses(tool, env):
    r = tool.connect(env.db, CFG, 999999, gate_key(), 'gatesecret-' + uuid.uuid4().hex, apply=True)
    assert not r.ok and r.code == 'user_not_found'


def test_connecting_does_not_grant_live_permission_or_change_the_mode(tool, env, uid):
    before_live = env.db.get_meta(f'live:{uid}')
    before_paper = env.db.get_user_settings(uid)['paper_mode']
    r, *_ = run_connect(tool, env, uid, apply=True)
    assert r.ok and r.applied
    assert env.db.get_meta(f'live:{uid}') == before_live
    assert env.db.get_user_settings(uid)['paper_mode'] == before_paper
    assert accounts.live_state(env.db, env.db.get_user(uid))['allowed'] is False
    assert ('live/mode untouched', 'PASS') in [(n, s) for n, s, _ in r.checks]


def test_gate_live_stays_globally_disabled(tool, env, uid):
    """Connecting is allowed while Gate.io LIVE is off - it simply cannot
    trade. The tool must neither require nor flip the switch."""
    from core.exchange_factory import live_execution_enabled
    r, *_ = run_connect(tool, env, uid, apply=True)
    assert r.ok and r.report['gate_live_enabled'] is False
    assert live_execution_enabled('gateio', CFG) is False
    assert CFG.get('live_enabled_exchanges') is None
    src = (ROOT / 'tools' / 'gateio_admin_connect.py').read_text(encoding='utf-8')
    for forbidden in ('save_config', 'live_enabled_exchanges =', 'LIVE_ENABLED_EXCHANGES ='):
        assert forbidden not in src


def test_the_tool_does_not_import_the_undeployed_account_system(tool):
    """Production has no dashboard/accounts.py (the account-system UI is not
    deployed), so importing it would make the tool unrunnable where it has to
    run."""
    src = (ROOT / 'tools' / 'gateio_admin_connect.py').read_text(encoding='utf-8')
    assert 'from dashboard' not in src and 'import dashboard' not in src


# ====================================================== canonical agreement
def test_the_registry_it_writes_is_the_account_systems_own(tool, env, uid):
    """The undeployed UI and this tool must write the SAME rows, or an account
    onboarded here would look unconnected once the UI ships."""
    key = gate_key()
    assert tool.key_fingerprint('gateio', key) == accounts.key_fingerprint('gateio', key)
    fp = tool.key_fingerprint('gateio', key)
    assert tool.key_slot(fp) == accounts._key_slot(fp)
    assert tool.cred_slot(uid) == f'excred:{uid}'
    assert tool.sel_slot(uid) == f'exsel:{uid}'

    # the same JSON shape, read back by the account system itself
    r, key, _, _ = run_connect(tool, env, uid, apply=True, key=key)
    assert r.ok
    cred = accounts.active_credential(env.db, uid)
    assert cred['exchange'] == 'gateio'
    assert cred['fingerprint'] == accounts.key_fingerprint('gateio', key)
    assert cred['connected_at'] is not None
    assert accounts.selected_exchange(env.db, uid) == 'gateio'
    assert accounts.credential_holder(env.db, cred['fingerprint'], exclude_uid=None) == uid
    assert accounts.admin_overview(env.db)[uid]['exchange'] == 'gateio'


def test_the_open_position_guard_counts_what_the_dashboard_counts(tool, env, uid):
    assert tool.open_real_money_trades(env.db, uid) == accounts.open_live_trades(env.db, uid) == 0
    tid = open_live_trade(env, uid)
    assert tool.open_real_money_trades(env.db, uid) == accounts.open_live_trades(env.db, uid) == 1
    close_trade(env, tid)
    assert tool.open_real_money_trades(env.db, uid) == 0


def test_active_connection_agrees_with_the_engine(tool, env, uid):
    from core.exchange_factory import user_exchange_id
    assert tool.active_connection(env.db, uid) is None
    r, *_ = run_connect(tool, env, uid, apply=True)
    assert tool.active_connection(env.db, uid)['exchange'] == user_exchange_id(env.db, uid) == 'gateio'


# ====================================================== the CLI
def cli(tool, env, argv, monkeypatch, key=None, secret=None, sim=None):
    """main() against the test database, with Gate.io simulated."""
    sim = sim or gs.GateSim()
    monkeypatch.setenv('GATEIO_API_KEY', key or gate_key())
    monkeypatch.setenv('GATEIO_API_SECRET', secret or ('gatesecret-' + uuid.uuid4().hex))
    real_verify = tool.verify_credentials
    monkeypatch.setattr(tool, 'verify_credentials',
                        lambda cfg, u, k, s, hf=None: real_verify(cfg, u, k, s, factory_for(sim)))
    url = str(env.db.engine.url)
    return tool.main(argv + ['--database-url', url])


def test_apply_needs_the_typed_confirmation_and_the_email(tool, env, uid, monkeypatch, capsys):
    rc = cli(tool, env, ['--connect', '--user-id', str(uid), '--apply'], monkeypatch)
    assert rc == 2
    assert 'REFUSED' in capsys.readouterr().out
    assert nothing_stored(env, uid)

    rc = cli(tool, env, ['--connect', '--user-id', str(uid), '--apply',
                         '--confirmed', 'yes', '--email', email_of(env, uid)], monkeypatch)
    assert rc == 2 and nothing_stored(env, uid)


def test_the_cli_default_is_a_read_only_preflight(tool, env, uid, monkeypatch, capsys):
    key = gate_key()
    rc = cli(tool, env, ['--connect', '--user-id', str(uid), '--email', email_of(env, uid)],
             monkeypatch, key=key)
    out = capsys.readouterr().out
    assert rc == 0 and 'PREFLIGHT PASS (nothing written)' in out
    assert 'preflight (read-only)' in out
    assert nothing_stored(env, uid)
    assert key not in out


def test_the_cli_applies_only_with_the_confirmation(tool, env, uid, monkeypatch, capsys):
    key, secret = gate_key(), 'gatesecret-' + uuid.uuid4().hex
    rc = cli(tool, env, ['--connect', '--user-id', str(uid), '--email', email_of(env, uid),
                         '--apply', '--confirmed', 'CONNECT'], monkeypatch, key=key, secret=secret)
    out = capsys.readouterr().out
    assert rc == 0 and 'APPLIED' in out
    assert env.db.get_user_settings(uid)['api_verified']
    assert tool.active_connection(env.db, uid)['exchange'] == 'gateio'
    # nothing secret on screen, and the key only as a fingerprint
    assert key not in out and secret not in out
    assert tool.key_fingerprint('gateio', key)[:12] in out
    assert 'disabled' in out                                   # Gate.io LIVE state is stated


def test_the_status_command_needs_no_credentials(tool, env, uid, monkeypatch, capsys):
    monkeypatch.delenv('GATEIO_API_KEY', raising=False)
    monkeypatch.delenv('GATEIO_API_SECRET', raising=False)
    rc = tool.main(['--status', '--user-id', str(uid), '--database-url', str(env.db.engine.url)])
    out = capsys.readouterr().out
    assert rc == 0
    assert 'active connection' in out and 'none' in out
    assert 'Gate.io LIVE globally' in out and 'disabled' in out


def test_a_database_password_is_never_printed(tool):
    assert tool.redact_db_url('mysql+pymysql://bot:s3cret@10.0.0.1/trading') == \
        'mysql+pymysql://***@10.0.0.1/trading'
    assert tool.redact_db_url('sqlite:///database/tradingbot.db') == 'sqlite:///database/tradingbot.db'


def test_the_printer_cannot_emit_a_secret(tool, capsys):
    p = tool.Printer(secrets=('SUPERSECRET',))
    p('key is SUPERSECRET')
    p.flush()
    out = capsys.readouterr().out
    assert 'SUPERSECRET' not in out and 'redacted' in out
