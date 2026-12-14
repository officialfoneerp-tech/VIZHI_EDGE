"""V15 security/operational regressions (S01–S10).

These pin confirmed defects found by the final independent audits. Each test
fails against the pre-V15 code and uses only throwaway state.
"""
import os
import ssl
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from database.db_handler import DBHandler
from database.models import PaperFunding, Subscription, Trade, UserSettings

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def dbf(tmp_path):
    return DBHandler(f"sqlite:///{(tmp_path / 'sec15.db').as_posix()}")


def _user(dbf, tag='s15'):
    return dbf.create_user(f'{tag}@test.local', 'password-a1', 'S')['user_id']


def test_the_trading_loop_does_not_rebind_the_runtime_registry():
    lines = [ln.strip() for ln in (ROOT / 'main.py').read_text().splitlines()]
    assert not any(ln.startswith('registry, lc_err = load_lifecycle')
                   for ln in lines)
    assert any(ln.startswith('lifecycle_registry, lc_err = load_lifecycle')
               for ln in lines)


def test_drawdown_calls_never_pass_nan_as_equity():
    src = (ROOT / 'main.py').read_text()
    assert "float('nan')" not in src
    assert "getattr(rt, 'marked_equity', None)" in src


def test_funding_worker_is_bound_to_the_engine_database():
    import re
    src = (ROOT / 'main.py').read_text()
    # V16.5: the call sites also pass config (so paper.funding_budget_s is
    # reachable), but every one of them must still bind the engine's own db.
    calls = [c for c in re.findall(r'funding_worker\(([^)]*)\)', src)
             if 'config=None, db=None' not in c]      # the definition itself
    assert len(calls) >= 2, calls
    assert all('db=db' in call for call in calls), calls
    # V16.5 round-3 audit R3-3: the call must also carry the config, otherwise
    # `paper.funding_budget_s` can never reach the worker (the original H1).
    assert all('config=config' in call for call in calls), calls
    assert 'FundingWorker(DBHandler(), service=None' not in src


def test_realized_curve_handles_sqlite_text_and_datetime(dbf):
    uid = _user(dbf, 'curve')
    row = dbf.log_trade({'user_id': uid, 'pair': 'WIF/USDT', 'side': 'SHORT',
                         'entry_price': 1.0, 'amount': 100.0,
                         'stop_loss': 0.9, 'take_profit': 0.8,
                         'strategy': 'adaptive', 'is_paper': True,
                         'exchange': 'binance', 'status': 'OPEN'})
    tid = int(row['id'])
    s = dbf.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.status = 'CLOSED'
        t.exit_time = datetime.now(timezone.utc)
        t.pnl = -1.0
        s.add(PaperFunding(
            user_id=uid, trade_id=tid, strategy='adaptive', pair='WIF/USDT',
            side='SHORT', settlement_ms=1, rate=0.001, notional=100.0,
            amount=-0.1, settlement_id=f'{tid}:1'))
        s.commit()
    finally:
        dbf.Session.remove()
    curve = dbf.realized_pnl_curve(uid, strategy='adaptive', paper=True)
    assert curve is not None, 'SQLite text/datetime sort must not crash'
    assert curve and curve[0] == pytest.approx(-0.1)


def test_rate_limit_count_sums_the_boundary_bucket(dbf):
    key = 'e:boundary@test.local'
    t = datetime(2026, 1, 1, 0, 14, 59)
    for _ in range(2):
        ok, _n = dbf.rate_limit_hit(key, 6, 900, now=t)
        assert ok
    # Two seconds later is the next bucket; the lockout must not vanish.
    assert dbf.rate_limit_count(key, 900, now=t + timedelta(seconds=2)) >= 2


def test_reading_settings_does_not_create_a_row(dbf):
    s = dbf.get_session()
    try:
        before = s.query(UserSettings).count()
    finally:
        dbf.Session.remove()
    got = dbf.get_user_settings(999999)
    assert got['paper_mode'] is True
    s = dbf.get_session()
    try:
        assert s.query(UserSettings).count() == before
    finally:
        dbf.Session.remove()


def test_service_guard_covers_every_mutating_verb(monkeypatch):
    from tools import staging_deploy
    called = []
    monkeypatch.setattr(staging_deploy, 'run',
                        lambda *a, **k: called.append(a) or
                        SimpleNamespace(returncode=0, stdout='', stderr=''))
    for verb in ('reload', 'kill', 'disable', 'mask', 'try-restart'):
        proc = staging_deploy.sudo(verb, 'vizhi-c2-paper.service')
        assert proc.returncode != 0, verb
        assert 'REFUSED' in proc.stderr, verb
    assert called == []


def test_smtp_starttls_verifies_the_server_certificate(monkeypatch):
    from dashboard import mailer
    captured = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            captured['host'] = host

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            captured['context'] = context

        def login(self, user, password):
            pass

        def send_message(self, msg):
            pass

    monkeypatch.setenv('SMTP_HOST', 'smtp.example.test')
    monkeypatch.setenv('SMTP_SECURITY', 'starttls')
    monkeypatch.setenv('SMTP_USER', 'u')
    monkeypatch.setenv('SMTP_PASSWORD', 'p')
    monkeypatch.setattr(mailer.smtplib, 'SMTP', FakeSMTP)
    assert mailer.send('to@example.test', 's', 'b') is True
    ctx = captured['context']
    assert ctx is not None
    assert ctx.verify_mode != ssl.CERT_NONE
    assert ctx.check_hostname is True


def test_generated_encryption_key_is_private(tmp_path, monkeypatch):
    from core.config_writer import ConfigWriter
    if os.path.exists('/etc/tradingbot/encryption.key'):
        pytest.skip('production key present; dev path not exercised')
    monkeypatch.chdir(tmp_path)
    ConfigWriter(config_path=str(tmp_path / 'config.yaml'))
    mode = stat.S_IMODE(os.stat(tmp_path / '.encryption.key').st_mode)
    assert mode == 0o600, oct(mode)


def test_account_entry_budget_counts_other_strategies(dbf):
    from core.user_runtime import UserRuntime
    uid = _user(dbf, 'budget')
    dbf.log_trade({'user_id': uid, 'pair': 'BBB/USDT', 'side': 'LONG',
                   'entry_price': 100.0, 'amount': 6.0, 'stop_loss': 90.0,
                   'take_profit': 120.0, 'strategy': 'supply_demand_v2',
                   'is_paper': False, 'exchange': 'binance',
                   'status': 'OPEN'})
    fake = SimpleNamespace(user_id=uid)
    out = UserRuntime.account_entry_budget(
        fake, dbf, 'supply_demand', max_open=2,
        max_same_side_positions=2, max_total_stop_risk_pct=10.0,
        equity=1000.0, paper=False)
    assert out['ok'] is True, out
    assert out['max_open'] == 1, out          # one slot already used
    # 6 % of equity is already at risk, so only 4 % remains, not 10 %.
    assert out['max_total_stop_risk_pct'] == pytest.approx(4.0), out
    tight = UserRuntime.account_entry_budget(
        fake, dbf, 'supply_demand', max_open=1,
        max_same_side_positions=1, max_total_stop_risk_pct=10.0,
        equity=1000.0, paper=False)
    assert tight['ok'] is False and tight['reason'] == 'account_slots_full'


def test_a_paper_runtime_never_sets_real_position_mode(monkeypatch):
    from core import user_runtime
    calls = []

    class FakeExchange:
        exchange_id = 'binance'

        def __init__(self, *a, **k):
            pass

        def ensure_one_way_position_mode(self):
            calls.append('set_position_mode')

    monkeypatch.setattr(user_runtime, 'ExchangeHandler', FakeExchange)
    rt = user_runtime.UserRuntime(
        1, 'p@example.test', {'exchange': 'binance', 'risk': {}},
        'key', 'secret', {'paper_mode': True, 'risk_per_trade_percent': 2})
    assert rt.paper is True
    assert calls == [], 'a simulated runtime must not write account state'


def test_my_paper_drawdown_uses_the_whole_closed_book(env, client_for):
    uid = env.db.create_user('v15curve@test.local', 'password-a1', 'C')['user_id']
    env.db.update_user_settings(uid, paper_mode=True, strategy_mode='adaptive',
                                bot_enabled=False)
    now = datetime.now(timezone.utc)
    rows = []
    for i in range(201):
        rows.append(Trade(
            user_id=uid, pair='WIF/USDT', side='SHORT', amount=1.0,
            entry_price=1.0, exit_price=0.0, stop_loss=1.1,
            take_profit=0.8, pnl=-1.0, fees=0.0, status='CLOSED',
            strategy='adaptive', is_paper=True, exchange='binance',
            entry_time=now - timedelta(hours=201 - i),
            exit_time=now - timedelta(hours=200 - i)))
    s = env.db.get_session()
    try:
        s.add_all(rows)
        s.commit()
    finally:
        env.db.Session.remove()
    doc = client_for(uid).get('/api/my_paper').get_json()
    assert doc['closed'] == 201, doc
    assert len(doc['curve']) == 201, len(doc['curve'])
    assert doc['max_drawdown'] > 99.0, doc
    assert doc['curve'][-1]['equity'] == doc['equity_realised']


def test_closed_paper_api_does_not_subtract_fees_twice(env, client_for):
    uid = env.db.create_user('v15fee@test.local', 'password-a1', 'F')['user_id']
    now = datetime.now(timezone.utc)
    s = env.db.get_session()
    try:
        s.add(Trade(user_id=uid, pair='WIF/USDT', side='SHORT', amount=1.0,
                    entry_price=1.0, exit_price=0.9, stop_loss=1.1,
                    take_profit=0.8, pnl=9.85, fees=0.15, status='CLOSED',
                    strategy='adaptive', is_paper=True, exchange='binance',
                    entry_time=now - timedelta(hours=2), exit_time=now))
        s.commit()
    finally:
        env.db.Session.remove()
    doc = client_for(uid).get('/api/closed_paper').get_json()
    assert doc['trades'][0]['net_pnl'] == pytest.approx(9.85), doc


def test_email_verification_is_not_granted_by_a_pending_payment(dbf):
    from dashboard import accounts
    uid = _user(dbf, 'verify')
    s = dbf.get_session()
    try:
        s.add(Subscription(user_id=uid, plan='monthly', status='pending',
                           expires_at=datetime.now(timezone.utc) + timedelta(days=30),
                           amount=999.0, notes='payment method=usdt ref=x'))
        s.commit()
    finally:
        dbf.Session.remove()
    user = dbf.get_user(uid)
    assert accounts.email_verified(dbf, user) is False
