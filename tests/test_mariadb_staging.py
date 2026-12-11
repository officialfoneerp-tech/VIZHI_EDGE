"""MariaDB staging integration — skipped unless STAGING_DATABASE_URL is set.

This is the real dialect path: MySQL/MariaDB returns DATETIME as datetime,
SUM/AVG as Decimal, and enforces column widths. It also runs a real
mysqldump -> restore round trip against a disposable staging database.

    STAGING_DATABASE_URL=mysql+pymysql://vizhi_stage:pw@127.0.0.1:3306/vizhi_edge_staging \
        PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_mariadb_staging.py -q
"""
import gzip
import os
import pathlib
import uuid

import pytest
from sqlalchemy import text

from database.db_handler import DBHandler


URL = os.environ.get('STAGING_DATABASE_URL')
pytestmark = pytest.mark.skipif(not URL, reason='STAGING_DATABASE_URL not set')


@pytest.fixture(scope='module')
def stage():
    db = DBHandler(URL)
    # ensure_schema twice: a migration must be safe to re-run
    db2 = DBHandler(URL)
    assert db2.engine is not None
    return db


def test_round_trip_users_trades_reports_and_signals(stage):
    db = stage
    tag = uuid.uuid4().hex[:8]
    admin = db.create_user(f'stage-admin-{tag}@test.local', 'password-a1', 'Admin', role='admin')
    assert admin['ok'], admin
    uid = db.create_user(f'stage-{tag}@test.local', 'password-b1', 'Stage', trial_days=30)
    assert uid['ok'], uid
    uid = uid['user_id']
    assert db.verify_login(f'stage-{tag}@test.local', 'password-b1')['id'] == uid
    assert db.active_subscription(uid)
    assert db.update_user_settings(uid, paper_mode=True, strategy_mode='supply_demand',
                                   bot_enabled=True, risk_per_trade_percent=2.0)
    st = db.get_user_settings(uid)
    assert st['strategy_mode'] == 'supply_demand' and st['paper_mode'] is True

    t = db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                      'amount': 0.01, 'entry_price': 60000.0, 'stop_loss': 58200.0,
                      'take_profit': 64500.0, 'strategy': 'supply_demand',
                      'is_paper': False, 'entry_atr': 600.0,
                      'zone_key': 'stage-key', 'signal_score': 71.0,
                      'entry_reason': 'staging round trip', 'market_regime': 'UP'})
    assert t and t['id']
    db.close_trade(t['id'], 64500.0, 45.0, 'Take Profit', fees=3.0)
    rows = db.strategy_trades(uid, 'supply_demand', False)
    assert len(rows) == 1
    assert isinstance(rows[0]['entry_time'], str) and isinstance(rows[0]['exit_time'], str)
    assert db.get_todays_trades(user_id=uid)
    assert db.get_open_trades(user_id=uid, include_paper=True) == []
    paper = db.log_trade({'user_id': uid, 'pair': 'ETH/USDT', 'side': 'LONG',
                          'amount': 0.1, 'entry_price': 3000.0, 'stop_loss': 2900.0,
                          'take_profit': 3250.0, 'strategy': 'supply_demand',
                          'is_paper': True, 'entry_atr': 30.0, 'zone_key': 'stage-paper'})
    db.close_trade(paper['id'], 3250.0, 25.0, 'Take Profit', fees=1.0)
    assert isinstance(db.paper_momentum_equity(uid, 250.0, strategy='supply_demand'), float)
    assert db.get_full_report(user_id=uid)['total_trades'] == 1

    ev = db.log_signal_event({'user_id': uid, 'symbol': 'BTC/USDT', 'side': 'LONG',
                              'strategy': 'supply_demand', 'timeframe': '1h',
                              'entry_price': 60000.0, 'stop_loss': 58200.0,
                              'take_profit': 64500.0, 'signal_status': 'DETECTED',
                              'source_candle_time': '2026-12-04T00:00:00+00:00'})
    assert ev and ev['id']
    assert db.get_recent_signals(limit=5, user_id=uid)
    db.cancel_pending(t['id'], 'staging cleanup')


def test_real_mysqldump_and_restore_round_trip(stage, tmp_path, monkeypatch):
    from tools import backup_db, restore_db
    import yaml
    # A unique marker in the database before the dump.
    marker = f'restore-{uuid.uuid4().hex[:8]}@test.local'
    assert stage.create_user(marker, 'password-c1', 'Restore')['ok']
    env = tmp_path / '.env'
    env.write_text(f'DATABASE_URL={URL}\n')
    monkeypatch.setattr(backup_db, 'ROOT', tmp_path)
    monkeypatch.setattr(backup_db, 'DEST', tmp_path / 'backups')
    assert backup_db.main() == 0
    dump = next((tmp_path / 'backups').glob('*.sql.gz'))
    with gzip.open(dump, 'rb') as f:
        assert b'CREATE TABLE `trades`' in f.read()
    out = restore_db.restore(dump, URL, yes=True)
    # The target is whatever database DATABASE_URL names: a disposable test
    # schema must not be required to be called `vizhi_edge_staging`.
    assert out['target'].endswith('/' + URL.rsplit('/', 1)[-1])
    # The restored copy still holds the marker account.
    assert DBHandler(URL).verify_login(marker, 'password-c1')
    # The import replaced the schema underneath the module-scoped engine's
    # pooled connections. Drop them so later tests do not run against
    # connections whose tables were replaced (order-dependent false failures).
    stage.engine.dispose()


def test_rate_limit_counter_is_atomic_on_mariadb(stage):
    key = f'stage-rate-{uuid.uuid4().hex[:10]}'
    try:
        ok1, n1 = stage.rate_limit_hit(key, 2, 60)
        ok2, n2 = DBHandler(URL).rate_limit_hit(key, 2, 60)
        ok3, n3 = stage.rate_limit_hit(key, 2, 60)
        assert (ok1, n1) == (True, 1)
        assert (ok2, n2) == (True, 2)
        assert (ok3, n3) == (False, 3)
        assert stage.rate_limit_count(key, 60) == 3
    finally:
        stage.rate_limit_clear(key, 60)


def test_v16_funding_coverage_columns_migrate_on_mariadb(stage):
    """The V16 provenance columns must be addable to an existing MariaDB.

    SQLite's `ALTER TABLE ADD COLUMN` is permissive; MariaDB rejects a missing
    VARCHAR length and enforces types. The deploy rehearsal only exercises the
    SQLite path, so the real dialect is pinned here on a disposable schema.
    """
    from sqlalchemy import text
    columns = ['booked_total', 'verified_zero', 'interval_ms',
               'next_boundary_ms', 'window_since_ms', 'window_until_ms',
               'schedule_source', 'listing_ms']
    with stage.engine.begin() as con:
        existing = {r[0] for r in con.execute(
            text('SHOW COLUMNS FROM funding_coverage'))}
        for column in columns:
            if column in existing:
                con.execute(text(
                    f'ALTER TABLE funding_coverage DROP COLUMN {column}'))
    db = DBHandler(URL)          # runs the additive migration
    try:
        with db.engine.connect() as con:
            after = {r[0] for r in con.execute(
                text('SHOW COLUMNS FROM funding_coverage'))}
        assert set(columns) <= after
        # Re-running the migration is safe (create_all + idempotent ALTERs).
        DBHandler(URL)
    finally:
        db.Session.remove()
        db.engine.dispose()
