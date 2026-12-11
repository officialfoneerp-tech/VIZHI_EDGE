"""V14 — the new funding/integrity paths on disposable MariaDB.

SQLite and MariaDB disagree about more than syntax: `SKIP LOCKED`, TEXT
columns, UNIQUE-key error classes and the DATETIME mapping all differ. Every
V14 addition that touches money is exercised here as well, on the same
throwaway schemas the existing MariaDB tests use.

Skipped unless the disposable URLs are set (never a live database):

    STAGING_DATABASE_URL=mysql+pymysql://…@127.0.0.1:43367/vizhi_edge_staging
    AUDIT_DEFECT_DB_URL=mysql+pymysql://…@127.0.0.1:43367/vizhi_defect_test
"""
import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.engine import make_url

from database.db_handler import DBHandler
from database.models import FundingCoverage, PaperFunding, Trade
from core.paper_funding import settle_book

URL = os.environ.get('AUDIT_DEFECT_DB_URL')
pytestmark = pytest.mark.skipif(not URL, reason='AUDIT_DEFECT_DB_URL not set')

H = 3600 * 1000
T0 = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp() * 1000)


class FakeProvider:
    def __init__(self, rows):
        self.rows = rows

    def settlements(self, symbol, since_ms, until_ms):
        from core.funding_provider import Settlement
        return [Settlement(ms, rate, mark) for ms, rate, mark in self.rows
                if int(since_ms) <= ms <= int(until_ms)]

    def schedule(self, symbol):
        rows = sorted(ms for ms, _rate, _mark in self.rows)
        interval = 4 * H
        return {'next_boundary_ms': (rows[-1] + interval) if rows else T0,
                'interval_ms': interval, 'interval_updated_ms': None,
                'source': 'fake venue schedule', 'fetched_at': 0.0}

    def mark_close(self, symbol, ms):
        return None


def _service(provider):
    from core.funding_schedule import FundingScheduleService
    return FundingScheduleService(provider_factory=lambda v: provider,
                                  clock=lambda: (T0 + 12 * H) / 1000.0,
                                  persist=False)


def _lookup(exchange, pair):
    return {'kind': 'swap', 'settle': 'USDT', 'symbol': pair, 'id': pair}


@pytest.fixture()
def db():
    target = make_url(URL)
    assert (target.host, target.port) == ('127.0.0.1', 43367), \
        'refusing to touch a non-disposable MariaDB'
    handler = DBHandler(URL)
    # Start from a clean schema: this database is disposable by contract.
    from database.models import Base
    Base.metadata.drop_all(handler.engine)
    handler = DBHandler(URL)
    yield handler
    Base.metadata.drop_all(handler.engine)
    handler.Session.remove()


def _user(db, tag):
    return db.create_user(f'{tag}@v14.test', 'password-a1', 'V14')['user_id']


def _trade(db, uid, side='SHORT', amount=100.0, entry=T0, exit_=None,
           pair='WIF/USDT'):
    row = db.log_trade({'user_id': uid, 'pair': pair, 'side': side,
                        'entry_price': 1.0, 'amount': amount,
                        'stop_loss': 0.9, 'take_profit': 1.2,
                        'strategy': 'adaptive', 'is_paper': True,
                        'exchange': 'binance', 'status': 'OPEN'})
    tid = int(row['id'])
    s = db.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.entry_time = datetime.fromtimestamp(entry / 1000, tz=timezone.utc)
        if exit_:
            t.exit_time = datetime.fromtimestamp(exit_ / 1000, tz=timezone.utc)
            t.status = 'CLOSED'
        s.commit()
    finally:
        db.Session.remove()
    return tid


def test_booking_conserves_money_on_mariadb(db):
    uid = _user(db, 'v14maria-a')
    tid = _trade(db, uid, side='SHORT', amount=100.0, entry=T0,
                 exit_=T0 + 12 * H)
    provider = FakeProvider([(T0 + 4 * H, 0.001, 1.0),
                             (T0 + 8 * H, 0.001, 1.0),
                             (T0 + 12 * H, 0.001, 1.0)])
    out = settle_book(db, uid, 'adaptive', now_ms=T0 + 13 * H,
                      service=_service(provider), instrument_lookup=_lookup)
    assert out['booked'] == 3 and out['coverage'] == 'complete'
    ledger = db.paper_funding_total(uid, 'adaptive')
    before = db.paper_momentum_equity(uid, 1000.0, strategy='adaptive',
                                      include_funding=False)
    after = db.paper_momentum_equity(uid, 1000.0, strategy='adaptive')
    assert after - before == pytest.approx(ledger)
    assert ledger == pytest.approx(0.3)
    # idempotent replay on the same dialect
    again = settle_book(db, uid, 'adaptive', now_ms=T0 + 14 * H,
                        service=_service(provider), instrument_lookup=_lookup)
    assert again['booked'] == 0 and again['already_booked'] == 3
    s = db.get_session()
    try:
        assert s.query(PaperFunding).filter_by(trade_id=tid).count() == 3
    finally:
        db.Session.remove()


def test_coverage_ledger_upserts_one_row_per_scope(db):
    uid = _user(db, 'v14maria-b')
    _trade(db, uid)
    provider = FakeProvider([(T0 + 4 * H, 0.001, 1.0)] * 1)
    for now in (T0 + 6 * H, T0 + 7 * H, T0 + 8 * H):
        settle_book(db, uid, 'adaptive', now_ms=now,
                    service=_service(provider), instrument_lookup=_lookup)
    s = db.get_session()
    try:
        rows = s.query(FundingCoverage).filter_by(user_id=uid).all()
        assert len(rows) == 1
        assert rows[0].pair == 'WIF/USDT'
        assert rows[0].checked_ms == T0 + 8 * H
    finally:
        db.Session.remove()


def test_read_only_handler_does_not_migrate_mariadb():
    # A MariaDB DSN cannot use PRAGMA query_only, but the read-only flag still
    # has to prevent create_all/_migrate from touching a served schema.
    from database.models import Base
    handler = DBHandler(URL)
    Base.metadata.drop_all(handler.engine)
    handler.Session.remove()
    ro = DBHandler(URL, read_only=True)
    from sqlalchemy import inspect
    tables = inspect(ro.engine).get_table_names()
    assert 'funding_coverage' not in tables
    ro.Session.remove()
    # and a normal open restores the schema for the next test
    w = DBHandler(URL)
    tables = inspect(w.engine).get_table_names()
    assert 'funding_coverage' in tables
    w.Session.remove()


def test_reconciliation_reports_unresolved_not_pass_on_mariadb(db):
    uid = _user(db, 'v14maria-c')
    _trade(db, uid)
    rec = db.paper_funding_reconciliation(
        uid, 'adaptive', since_ms=0,
        instrument_lookup=lambda e, p: {'error': 'venue unavailable'},
        funding_service=_service(FakeProvider([])))
    assert rec['coverage'] == 'unresolved'
    assert rec['ok'] is False
