"""V16 Phase 1 — funding evidence integrity.

The V15 window recorded 16 `funding_observability` failures whose stored
reason was *"venue published no settlements in the window"*. The venue had
answered successfully; the positions were simply held across a period with no
funding boundary (Binance settles XAU/TUT/ZK every 4 h, and the samples were
taken between boundaries). The engine could not tell a **verified
zero-settlement window** from **missing evidence**, so it failed closed on
legitimate data.

These tests pin the corrected contract:

* an empty in-window answer is `no_settlement` only when the venue itself
  declares its cadence and the first boundary after entry falls after the
  holding window;
* every other empty answer stays `unresolved` (no schedule, a boundary that
  should have settled, a schedule that disagrees with observed settlements);
* a position that predates its instrument's listing is a data defect;
* both venues are verified independently with no cross-venue fallback.

The suite is fully offline: every venue call is injected.
"""
import threading
from datetime import datetime, timezone

import pytest

from core import funding_schedule as fs
from core import instrument_metadata as im
from core.funding_provider import (BinanceUsdmFunding, FundingEvidenceError,
                                   GateUsdtFunding, Settlement)
from core.paper_funding import settle_book
from database.db_handler import DBHandler
from database.models import Trade

H = 3600 * 1000
T0 = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp() * 1000)


class FakeProvider:
    """One venue: in-window settlements and a declared settlement schedule."""

    def __init__(self, settlements=None, next_boundary_ms=None,
                 interval_ms=4 * H, schedule_error=None, endpoint='fake://v'):
        self.rows = settlements or {}
        self.next_boundary_ms = next_boundary_ms
        self.interval_ms = interval_ms
        self.schedule_error = schedule_error
        self.endpoint = endpoint
        self.schedule_calls = 0

    def settlements(self, symbol, since_ms, until_ms):
        if symbol.upper() not in self.rows and 'unlisted' in self.rows:
            raise FundingEvidenceError(f'{symbol} not listed on this venue')
        rows = self.rows.get(symbol.upper(), [])
        return [Settlement(ms, rate, mark)
                for ms, rate, mark in rows
                if int(since_ms) <= int(ms) <= int(until_ms)]

    def schedule(self, symbol):
        self.schedule_calls += 1
        if self.schedule_error:
            raise FundingEvidenceError(self.schedule_error)
        return {'next_boundary_ms': self.next_boundary_ms,
                'interval_ms': self.interval_ms,
                'source': 'fake venue schedule',
                'fetched_at': 0.0}

    def mark_close(self, symbol, settlement_ms):
        return None


def _service(provider, now_ms, **kw):
    kw.setdefault('persist', False)
    return fs.FundingScheduleService(
        provider_factory=lambda venue: provider,
        clock=lambda: now_ms / 1000.0,
        schedule_ttl_s=0,            # always ask the fake venue
        retry_base_s=0,
        **kw)


def _lookup(kind='swap', listed_ms=None):
    def lookup(exchange, pair):
        return {'kind': kind, 'settle': 'USDT', 'symbol': pair, 'id': pair,
                'listed_ms': listed_ms}
    return lookup


@pytest.fixture()
def dbf(tmp_path):
    return DBHandler(f"sqlite:///{(tmp_path / 'v16.db').as_posix()}")


def _user(dbf, tag='v16'):
    r = dbf.create_user(f'{tag}-{threading.get_ident()}@test.local',
                        'password-a1', 'V16')
    assert r['ok'], r
    return r['user_id']


def _trade(dbf, uid, pair='TUT/USDT', side='SHORT', amount=100.0,
           entry=T0, exit_=None, strategy='adaptive', exchange='binance'):
    row = dbf.log_trade({'user_id': uid, 'pair': pair, 'side': side,
                         'entry_price': 1.0, 'amount': amount,
                         'stop_loss': 0.9, 'take_profit': 1.2,
                         'strategy': strategy, 'is_paper': True,
                         'status': 'CLOSED' if exit_ else 'OPEN',
                         'exchange': exchange})
    tid = int(row['id'])
    s = dbf.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.entry_time = datetime.fromtimestamp(entry / 1000, tz=timezone.utc)
        t.status = 'CLOSED' if exit_ else 'OPEN'
        if exit_:
            t.exit_time = datetime.fromtimestamp(exit_ / 1000,
                                                 tz=timezone.utc)
        s.commit()
    finally:
        dbf.Session.remove()
    return tid


class TestVerifiedZeroWindow:
    def test_no_boundary_in_holding_window_is_verified_zero(self):
        # Position opened 22:00; the venue settles every 4 h at 00/04/08...;
        # the sample is taken at 22:12, before the next boundary.
        p = FakeProvider(settlements={}, next_boundary_ms=T0 + 2 * H)
        svc = _service(p, now_ms=T0 + 12 * 60 * 1000)
        v = svc.verify_window('binance-usdm', 'TUT/USDT', T0, T0 + 12 * 60 * 1000)
        assert v['status'] == 'no_settlement'
        assert v['interval_ms'] == 4 * H
        assert v['next_boundary_ms'] == T0 + 2 * H
        assert 'next funding boundary' in v['reason']
        assert v['settlements'] == []

    def test_schedule_agrees_with_a_boundary_already_passed(self):
        # Entry at 20:00:07, boundary 20:00 is before entry, next is 00:00.
        entry = T0 + 20 * H + 7000
        until = T0 + 20 * H + 12 * 60 * 1000
        p = FakeProvider(settlements={}, next_boundary_ms=T0 + 24 * H)
        svc = _service(p, now_ms=until)
        v = svc.verify_window('binance-usdm', 'XAU/USDT', entry, until)
        assert v['status'] == 'no_settlement'

    def test_empty_window_without_a_schedule_stays_unresolved(self):
        p = FakeProvider(settlements={},
                         schedule_error='schedule endpoint unavailable')
        svc = _service(p, now_ms=T0 + 12 * 60 * 1000)
        v = svc.verify_window('binance-usdm', 'TUT/USDT', T0,
                              T0 + 12 * 60 * 1000)
        assert v['status'] == 'unresolved'
        assert 'schedule' in v['reason']

    def test_boundary_that_should_have_settled_is_unresolved(self):
        # Next boundary 00:00 is inside (22:00, 00:05] but no rate was
        # published: never assume zero.
        until = T0 + 24 * H + 5 * 60 * 1000
        p = FakeProvider(settlements={}, next_boundary_ms=T0 + 24 * H)
        svc = _service(p, now_ms=until)
        v = svc.verify_window('binance-usdm', 'TUT/USDT', T0, until)
        assert v['status'] == 'unresolved'
        assert 'published rate' in v['reason']

    def test_schedule_disagreeing_with_observed_settlements_fails_closed(self):
        # The cache already knows a settlement at 20:00; the declared cadence
        # (next 01:00, 4 h) cannot reproduce it, so the schedule is not used.
        p = FakeProvider(settlements={'TUT/USDT': [(T0 + 20 * H, 0.0001, 1.0)]},
                         next_boundary_ms=T0 + 25 * H)
        svc = _service(p, now_ms=T0 + 22 * H + 12 * 60 * 1000)
        wide = svc.evidence('binance-usdm', 'TUT/USDT', T0 + 18 * H,
                            T0 + 23 * H)
        assert len(wide[0]) == 1
        v = svc.verify_window('binance-usdm', 'TUT/USDT', T0 + 22 * H,
                              T0 + 22 * H + 12 * 60 * 1000)
        assert v['status'] == 'unresolved'
        assert 'disagrees' in v['reason']

    def test_published_settlements_are_settled(self):
        p = FakeProvider(settlements={'TUT/USDT': [(T0, 0.0001, 1.0)]},
                         next_boundary_ms=T0 + 4 * H)
        svc = _service(p, now_ms=T0 + 1 * H)
        v = svc.verify_window('binance-usdm', 'TUT/USDT', T0 - H,
                              T0 + 1 * H)
        assert v['status'] == 'settled'
        assert len(v['settlements']) == 1

    def test_interval_changed_after_the_window_fails_closed(self):
        # Today's cadence says 4 h, but the venue changed to 4 h only after
        # the window: it cannot prove where the boundaries were then.
        p = FakeProvider(settlements={}, next_boundary_ms=T0 + 2 * H)
        p.schedule = lambda symbol: {
            'next_boundary_ms': T0 + 2 * H, 'interval_ms': 4 * H,
            'interval_updated_ms': T0 + 30 * 24 * H,
            'source': 'fake venue schedule', 'fetched_at': 0.0}
        svc = _service(p, now_ms=T0 + 12 * 60 * 1000)
        v = svc.verify_window('binance-usdm', 'TUT/USDT', T0,
                              T0 + 12 * 60 * 1000)
        assert v['status'] == 'unresolved'
        assert 'interval changed' in v['reason']

    def test_interval_changed_before_the_window_still_verifies(self):
        p = FakeProvider(settlements={}, next_boundary_ms=T0 + 2 * H)
        p.schedule = lambda symbol: {
            'next_boundary_ms': T0 + 2 * H, 'interval_ms': 4 * H,
            'interval_updated_ms': T0 - 30 * 24 * H,
            'source': 'fake venue schedule', 'fetched_at': 0.0}
        svc = _service(p, now_ms=T0 + 12 * 60 * 1000)
        v = svc.verify_window('binance-usdm', 'TUT/USDT', T0,
                              T0 + 12 * 60 * 1000)
        assert v['status'] == 'no_settlement'

    def test_evidence_error_is_unresolved(self):
        class Broken(FakeProvider):
            def settlements(self, *a, **k):
                raise FundingEvidenceError('venue timed out')
        svc = _service(Broken(next_boundary_ms=T0 + 2 * H),
                       now_ms=T0 + 12 * 60 * 1000)
        v = svc.verify_window('binance-usdm', 'TUT/USDT', T0,
                              T0 + 12 * 60 * 1000)
        assert v['status'] == 'unresolved'
        assert 'timed out' in v['reason']

    def test_declared_schedule_is_used_for_coverage_but_not_history(self):
        p = FakeProvider(settlements={}, next_boundary_ms=T0 + 2 * H)
        svc = _service(p, now_ms=T0 + H)
        now_cov = svc.coverage('binance-usdm', 'TUT/USDT')
        assert now_cov['ok'] is True
        assert now_cov['interval_h'] == 4.0
        assert now_cov['declared'] is True
        # A historical instant cannot borrow today's declared cadence.
        hist = svc.coverage('binance-usdm', 'TUT/USDT',
                            at_ms=T0 - 30 * 24 * H)
        assert hist['ok'] is False
        assert hist['status'] == 'unresolved'


class TestBookingWithVerifiedZero:
    def test_verified_zero_is_complete_with_provenance(self, dbf):
        uid = _user(dbf)
        _trade(dbf, uid, pair='TUT/USDT', entry=T0)
        now = T0 + 12 * 60 * 1000
        p = FakeProvider(settlements={}, next_boundary_ms=T0 + 2 * H)
        svc = _service(p, now_ms=now)
        res = settle_book(dbf, uid, 'adaptive', now_ms=now, service=svc,
                          instrument_lookup=_lookup('swap'))
        assert res['coverage'] == 'complete'
        rows = dbf.funding_coverage_rows(uid, 'adaptive')
        assert len(rows) == 1
        row = rows[0]
        assert row['status'] == 'no_settlement'
        assert row['verified_zero'] is True
        assert row['interval_ms'] == 4 * H
        assert row['next_boundary_ms'] == T0 + 2 * H
        assert row['expected_settlements'] == 0
        assert row['booked_total'] == 0
        assert row['schedule_source'] == 'fake venue schedule'
        assert dbf.paper_funding_count(uid, 'adaptive') == 0

    def test_unverifiable_zero_is_unresolved_and_books_nothing(self, dbf):
        uid = _user(dbf)
        _trade(dbf, uid, pair='TUT/USDT', entry=T0)
        now = T0 + 12 * 60 * 1000
        p = FakeProvider(settlements={},
                         schedule_error='premiumIndex unavailable')
        svc = _service(p, now_ms=now)
        res = settle_book(dbf, uid, 'adaptive', now_ms=now, service=svc,
                          instrument_lookup=_lookup('swap'))
        assert res['coverage'] == 'unresolved'
        row = dbf.funding_coverage_rows(uid, 'adaptive')[0]
        assert row['status'] == 'unresolved'
        assert row['verified_zero'] is False
        assert dbf.paper_funding_count(uid, 'adaptive') == 0

    def test_entry_before_listing_is_a_data_defect(self, dbf):
        uid = _user(dbf)
        _trade(dbf, uid, pair='TUT/USDT', entry=T0)
        p = FakeProvider(settlements={}, next_boundary_ms=T0 + 2 * H)
        svc = _service(p, now_ms=T0 + 12 * 60 * 1000)
        res = settle_book(dbf, uid, 'adaptive',
                          now_ms=T0 + 12 * 60 * 1000, service=svc,
                          instrument_lookup=_lookup('swap', listed_ms=T0 + H))
        assert res['coverage'] == 'unresolved'
        row = dbf.funding_coverage_rows(uid, 'adaptive')[0]
        assert 'predates' in row['reason']
        assert row['listing_ms'] == T0 + H

    def test_boundary_without_a_rate_makes_coverage_partial(self, dbf):
        # One settlement published, a second boundary inside the window has no
        # rate: the book is not complete.
        uid = _user(dbf)
        entry = T0 - 4 * H
        _trade(dbf, uid, pair='TUT/USDT', entry=entry)
        now = T0 + 5 * H
        p = FakeProvider(settlements={'TUT/USDT': [(T0, 0.0001, 1.0)]},
                         next_boundary_ms=T0 + 8 * H)
        svc = _service(p, now_ms=now)
        res = settle_book(dbf, uid, 'adaptive', now_ms=now, service=svc,
                          instrument_lookup=_lookup('swap'))
        row = dbf.funding_coverage_rows(uid, 'adaptive')[0]
        assert row['status'] == 'partial'
        assert row['expected_settlements'] == 2
        assert row['booked_total'] == 1
        assert res['coverage'] == 'partial'


class TestVenueScheduleParsing:
    def test_binance_premium_index_and_funding_interval(self):
        calls = []

        def transport(url, params):
            calls.append((url, dict(params)))
            if 'premiumIndex' in url:
                return {'symbol': 'TUTUSDT', 'nextFundingTime': T0 + 2 * H,
                        'lastFundingRate': '0.00005'}
            if 'fundingInfo' in url:
                return [{'symbol': 'TUTUSDT', 'fundingIntervalHours': 4}]
            raise AssertionError(url)

        p = BinanceUsdmFunding(transport=transport, sleep=lambda s: None)
        s = p.schedule('TUT/USDT:USDT')
        assert s['next_boundary_ms'] == T0 + 2 * H
        assert s['interval_ms'] == 4 * H
        assert 'premiumIndex' in s['source']
        assert any('premiumIndex' in c[0] for c in calls)
        assert any('fundingInfo' in c[0] for c in calls)
        # A symbol absent from fundingInfo keeps the documented 8 h default.
        p._info = {}
        p._info_at = 1e18
        assert p._intervals().get('BTCUSDT') is None

    def test_binance_rejects_a_missing_next_boundary(self):
        def transport(url, params):
            if 'premiumIndex' in url:
                return {'symbol': 'TUTUSDT', 'nextFundingTime': 0}
            return []
        p = BinanceUsdmFunding(transport=transport, sleep=lambda s: None)
        with pytest.raises(FundingEvidenceError):
            p.schedule('TUT/USDT')

    def test_gate_contract_detail(self):
        seen = []

        def transport(url, params):
            seen.append(url)
            assert url.endswith('/BTC_USDT')
            return {'name': 'BTC_USDT', 'funding_next_apply': (T0 + 2 * H)
                    // 1000, 'funding_interval': 28800}

        p = GateUsdtFunding(transport=transport, sleep=lambda s: None)
        s = p.schedule('BTC/USDT')
        assert s['next_boundary_ms'] == T0 + 2 * H
        assert s['interval_ms'] == 8 * H
        assert 'gate-usdt' in s['source']
        assert seen == ['https://api.gateio.ws/api/v4/futures/usdt/contracts/'
                        'BTC_USDT']

    def test_gate_rejects_an_unusable_schedule(self):
        def transport(url, params):
            return {'name': 'BTC_USDT', 'funding_next_apply': 0,
                    'funding_interval': 0}
        p = GateUsdtFunding(transport=transport, sleep=lambda s: None)
        with pytest.raises(FundingEvidenceError):
            p.schedule('BTC/USDT')

    def test_gate_zero_window_is_verified_independently(self):
        class GateProvider(FakeProvider):
            def schedule(self, symbol):
                self.schedule_calls += 1
                return {'next_boundary_ms': T0 + 2 * H,
                        'interval_ms': 8 * H,
                        'source': 'gate-usdt futures contract detail',
                        'fetched_at': 0.0}
        p = GateProvider(settlements={})
        svc = _service(p, now_ms=T0 + 12 * 60 * 1000)
        v = svc.verify_window('gate-usdt', 'BTC/USDT', T0,
                              T0 + 12 * 60 * 1000)
        assert v['status'] == 'no_settlement'
        assert v['schedule_source'].startswith('gate-usdt')
        assert p.schedule_calls == 1
        # No fallback: the service only ever asked its own venue provider.
        assert svc._declared[('gate-usdt', 'BTC/USDT')]['value']


class TestListingMetadata:
    def test_onboard_date_is_extracted(self):
        assert im._listed_ms({'info': {'onboardDate': str(T0)}}) == T0
        assert im._listed_ms({'created': T0}) == T0
        assert im._listed_ms({'info': {}}) is None
        assert im._listed_ms({'created': '2026-12-01T00:00:00Z'}) == T0

    def test_store_keeps_the_listing_time(self):
        rec = im._store('binanceusdm', 'TUT/USDT',
                        {'swap': True, 'symbol': 'TUT/USDT:USDT',
                         'id': 'TUTUSDT', 'settle': 'USDT',
                         'info': {'onboardDate': str(T0)}})
        assert rec['listed_ms'] == T0


class TestBoundaryArithmetic:
    def test_first_boundary_after(self):
        nxt = T0 + 2 * H
        assert fs.first_boundary_after(T0, 4 * H, nxt) == nxt
        assert fs.first_boundary_after(nxt, 4 * H, nxt) == nxt + 4 * H
        assert fs.first_boundary_after(nxt - 1, 4 * H, nxt) == nxt
        assert fs.first_boundary_after(T0, 0, nxt) is None
        assert fs.first_boundary_after(T0, 4 * H, 0) is None
        # A past instant must resolve backwards, not borrow today's boundary.
        assert fs.first_boundary_after(T0, 4 * H, T0 + 8 * H) == T0 + 4 * H
        assert fs.first_boundary_after(T0 + 5 * H, 4 * H,
                                       T0 + 8 * H) == T0 + 8 * H
        assert fs.first_boundary_after(T0 + 9 * H, 4 * H,
                                       T0 + 8 * H) == T0 + 12 * H

    def test_boundaries_between(self):
        nxt = T0 + 2 * H
        assert fs.boundaries_between(T0, T0 + 5 * H, 4 * H, nxt) == 1
        assert fs.boundaries_between(T0, T0 + 2 * H, 4 * H, nxt) == 1
        assert fs.boundaries_between(T0, T0, 4 * H, nxt) == 0
        assert fs.boundaries_between(T0, T0 + 12 * H, 4 * H, nxt) == 3
        assert fs.boundaries_between(T0, T0 + H, 0, nxt) is None
