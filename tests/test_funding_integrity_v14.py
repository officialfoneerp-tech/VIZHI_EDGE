"""V14 — H1/H2 financial-integrity correction.

These tests exist because the V13 audit proved two HIGH defects:

* **H1** — funding reconciliation was vacuous: `_is_spot_pair()` was
  `':' not in pair`, so every staging perp (stored as `WIF/USDT`) was
  classified *spot* and could never owe funding. The paper engine also booked
  no funding at all.
* **H2** — funding evidence was a static file with no refresh path, so a newly
  listed instrument (`BAS/USDT`) stayed unresolved forever.

Both halves are pinned here: authoritative instrument metadata, authoritative
per-venue settlement discovery, a booking engine with a causal mark, and the
conservation identities that tie ledger, cash, realised P&L and equity
together. The suite is fully offline — every venue call is injected.
"""
import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from core import instrument_metadata as im
from core import funding_schedule as fs
from core.funding_provider import (FundingEvidenceError, Settlement,
                                   BinanceUsdmFunding, GateUsdtFunding)
from core.paper_funding import settle_book
from database.db_handler import DBHandler
from database.models import PaperFunding, Trade

H = 3600 * 1000
T0 = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp() * 1000)


class FakeProvider:
    """Deterministic venue: settlements and marks, or an explicit failure."""

    def __init__(self, settlements=None, marks=None, error=None,
                 mark_error=None, endpoint='fake://venue'):
        self.settlements_by_symbol = settlements or {}
        self.marks = marks or {}
        self.error = error
        self.mark_error = mark_error
        self.endpoint = endpoint
        self.calls = []

    def settlements(self, symbol, since_ms, until_ms):
        self.calls.append((symbol, since_ms, until_ms))
        if self.error:
            raise FundingEvidenceError(self.error)
        rows = self.settlements_by_symbol.get(symbol.upper())
        if rows is None:
            raise FundingEvidenceError(f'{symbol} not listed on this venue')
        return [Settlement(ms, rate, mark)
                for ms, rate, mark in rows
                if int(since_ms) <= ms <= int(until_ms)]

    def schedule(self, symbol):
        """A venue double must declare a cadence (V16.1).

        Completeness is only provable against a declared grid, so a double
        that publishes settlements but no schedule models an outage and would
        (correctly) make coverage partial.
        """
        rows = sorted(ms for ms, _, _ in
                      self.settlements_by_symbol.get(symbol.upper(), []))
        interval = 4 * H
        if len(rows) >= 2:
            diffs = {b - a for a, b in zip(rows, rows[1:])}
            if len(diffs) == 1:
                observed = next(iter(diffs))
                if observed in (H, 2 * H, 4 * H, 8 * H):
                    interval = observed
        return {'next_boundary_ms': (rows[-1] + interval) if rows else T0,
                'interval_ms': interval,
                'interval_updated_ms': None,
                'source': 'fake venue schedule', 'fetched_at': 0.0}

    def mark_close(self, symbol, settlement_ms):
        if self.mark_error:
            raise FundingEvidenceError(self.mark_error)
        return self.marks.get((symbol.upper(), int(settlement_ms)))


def _service(provider, now=T0 + 10 * H, **kw):
    """A schedule service whose clock is the test's `now` (ms -> seconds)."""
    kw.setdefault('persist', False)
    return fs.FundingScheduleService(provider_factory=lambda venue: provider,
                                     clock=lambda: now / 1000.0, **kw)


def _lookup(kind):
    def lookup(exchange, pair):
        if isinstance(kind, dict):
            k = kind.get(pair, 'swap')
        else:
            k = kind
        return {'kind': k, 'settle': 'USDT', 'symbol': pair, 'id': pair}
    return lookup


@pytest.fixture()
def dbf(tmp_path):
    return DBHandler(f"sqlite:///{(tmp_path / 'v14.db').as_posix()}")


def _user(dbf, tag='v14'):
    r = dbf.create_user(f'{tag}-{threading.get_ident()}@test.local',
                        'password-a1', 'V14')
    assert r['ok'], r
    return r['user_id']


def _trade(dbf, uid, pair='WIF/USDT', side='SHORT', amount=100.0,
           entry=T0 - 20 * H, exit_=None, strategy='adaptive',
           exchange='binance', is_paper=True, status=None):
    row = dbf.log_trade({'user_id': uid, 'pair': pair, 'side': side,
                         'entry_price': 1.0, 'amount': amount,
                         'stop_loss': 0.9, 'take_profit': 1.2,
                         'strategy': strategy, 'is_paper': is_paper,
                         'status': status or ('CLOSED' if exit_ else 'OPEN'),
                         'exchange': exchange})
    tid = int(row['id'])
    s = dbf.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.entry_time = datetime.fromtimestamp(entry / 1000, tz=timezone.utc)
        t.status = status or ('CLOSED' if exit_ else 'OPEN')
        if exit_:
            t.exit_time = datetime.fromtimestamp(exit_ / 1000, tz=timezone.utc)
        s.commit()
    finally:
        dbf.Session.remove()
    return tid


# ---------------------------------------------------------------- H1 ----
class TestInstrumentClassification:
    def test_perp_without_settle_suffix_is_classified_from_metadata(self, dbf):
        """The exact V13 defect: `WIF/USDT` is a swap, not spot."""
        uid = _user(dbf, 'h1a')
        tid = _trade(dbf, uid, pair='WIF/USDT', side='SHORT')
        # The venue says swap; the old string test said spot.
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0, instrument_lookup=_lookup('swap'),
            funding_schedules={'WIF/USDT': 4 * 3600 * 1000})
        assert rec['schedule'][0]['instrument'] == 'swap'
        assert rec['schedule'][0]['interval_h'] == 4.0
        assert rec['funding_instruments'] == ['WIF/USDT']
        assert rec['missing_count'] > 0        # a real grid now exists
        assert tid

    def test_settle_suffix_does_not_make_something_a_perp(self, dbf):
        uid = _user(dbf, 'h1b')
        _trade(dbf, uid, pair='BTC/USDT:USDT', side='LONG')
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0,
            instrument_lookup=_lookup({'BTC/USDT:USDT': 'spot'}))
        assert rec['schedule'][0]['instrument'] == 'spot'
        assert rec['funding_instruments'] == []

    def test_unknown_metadata_is_unresolved_not_pass(self, dbf):
        uid = _user(dbf, 'h1c')
        _trade(dbf, uid, pair='MYSTERY/USDT')
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0,
            instrument_lookup=lambda e, p: {'error': 'venue unavailable'})
        assert rec['coverage'] == 'unresolved'
        assert rec['ok'] is False and rec['reconciled'] is False
        assert 'instrument metadata' in rec['unresolved'][0]['reason']

    def test_metadata_lookup_is_cache_first_and_fails_closed(self, monkeypatch,
                                                            tmp_path):
        path = tmp_path / 'meta.json'
        monkeypatch.setattr(im, 'DATA_PATH', str(path))
        monkeypatch.setenv('VIZHI_METADATA_OFFLINE', '1')
        im.reset_cache()
        assert 'error' in im.lookup('binance', 'NOPE/USDT')
        im.seed('binance', 'WIF/USDT', {'symbol': 'WIF/USDT', 'swap': True})
        assert im.lookup('binance', 'WIF/USDT')['kind'] == 'swap'
        im.seed('binance', 'PAXG/USDT', {'symbol': 'PAXG/USDT', 'spot': True})
        assert im.lookup('binance', 'PAXG/USDT')['kind'] == 'spot'
        im.reset_cache()


# ---------------------------------------------------------------- H2 ----
class TestScheduleDiscovery:
    def test_interval_change_points_are_derived_from_venue_times(self):
        times = [T0 + i * 8 * H for i in range(4)]
        times += [times[-1] + i * 4 * H for i in range(1, 4)]
        times += [times[-1] + i * 1 * H for i in range(1, 4)]
        segs = fs.segments_from_settlements(times)
        intervals = [s['interval_ms'] // H for s in segs]
        assert intervals == [8, 4, 1]
        # the earliest segment extends backwards: a trade can be entered
        # before the first observed settlement of its own listing
        assert segs[0]['from_ms'] == 0
        assert segs[1]['from_ms'] == times[3]
        assert segs[2]['from_ms'] == times[6]

    def test_unknown_gap_never_becomes_a_guessed_interval(self):
        times = [T0, T0 + 8 * H, T0 + 16 * H, T0 + 16 * H + 3 * H,
                 T0 + 16 * H + 6 * H, T0 + 16 * H + 9 * H]
        segs = fs.segments_from_settlements(times)
        assert all(s['interval_ms'] in fs.KNOWN_INTERVALS_MS for s in segs)
        # The 3h diff is not a known cadence, so no segment is built from it.
        assert segs

    def test_a_trade_entered_before_the_first_settlement_still_resolves(self):
        provider = FakeProvider({'NEWUSDT': []})
        # Four settlements, the first one an hour AFTER the trade's entry.
        rows = [(T0 + 1 * H + i * 4 * H, 0.0001, 1.0) for i in range(4)]
        provider = FakeProvider({'NEW/USDT': rows})
        svc = _service(provider, now=T0 + 20 * H)
        ev = svc.resolve('binance-usdm', 'NEW/USDT:USDT', T0)
        assert ev and ev['interval_ms'] == 4 * H

    def test_new_listing_is_discovered_without_a_captured_file(self):
        provider = FakeProvider({'BAS/USDT': [(T0 + i * 4 * H, 0.00005, 0.0111)
                                             for i in range(6)]})
        svc = _service(provider, now=T0 + 30 * H)
        ev = svc.resolve('binance-usdm', 'BAS/USDT:USDT', T0 + 20 * H)
        assert ev and ev['interval_ms'] == 4 * H

    def test_two_samples_are_not_enough_to_claim_a_schedule(self):
        provider = FakeProvider({'NEWUSDT': [(T0, 0.0001, 1.0),
                                             (T0 + 8 * H, 0.0001, 1.0)]})
        svc = _service(provider, now=T0 + 10 * H)
        assert svc.resolve('binance-usdm', 'NEW/USDT:USDT', T0 + 10 * H) is None
        cov = svc.coverage('binance-usdm', 'NEW/USDT:USDT', T0 + 10 * H)
        assert cov['status'] == 'unresolved'

    def test_provider_failure_is_reported_and_retried_bounded(self):
        provider = FakeProvider(error='HTTP 503')
        clock = {'t': T0}
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: provider, clock=lambda: clock['t'],
            persist=False, retry_base_s=60, retry_max_s=600)
        assert svc.resolve('binance-usdm', 'BTC/USDT', T0) is None
        first = len(provider.calls)
        # Inside the backoff window the provider is not hammered.
        clock['t'] += 10
        assert svc.resolve('binance-usdm', 'BTC/USDT', T0) is None
        assert len(provider.calls) == first
        clock['t'] += 3600
        svc.resolve('binance-usdm', 'BTC/USDT', T0)
        assert len(provider.calls) > first

    def test_stale_evidence_is_distinguished_from_absence(self):
        provider = FakeProvider({'BTC/USDT': [(T0 + i * 8 * H, 0.0001, 1.0)
                                             for i in range(6)]})
        clock = {'t': T0 + 48 * H}
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: provider,
            clock=lambda: clock['t'] / 1000.0,
            persist=False, ttl_s=60, max_age_s=3600)
        svc.refresh('binance-usdm', 'BTC/USDT', T0, T0 + 48 * H)
        cov = svc.coverage('binance-usdm', 'BTC/USDT', clock['t'])
        assert cov['status'] == 'fresh' and cov['ok']
        clock['t'] += 300_000      # +300 s
        assert svc.coverage('binance-usdm', 'BTC/USDT', clock['t'])['status']             == 'stale'
        # Beyond the maximum usable age the evidence expires (fail-closed) and
        # is reported as expired, never as "no instrument".
        clock['t'] += 7200_000     # +2 h
        cov2 = svc.coverage('binance-usdm', 'BTC/USDT', clock['t'])
        assert cov2['status'] == 'expired' and cov2['ok'] is False
        # With the venue unreachable, expired evidence cannot be refreshed and
        # the pair stays unresolved (fail-closed) rather than served stale.
        dead = fs.FundingScheduleService(
            provider_factory=lambda v: FakeProvider(error='offline'),
            clock=lambda: clock['t'] / 1000.0, persist=False,
            ttl_s=60, max_age_s=3600)
        assert dead.resolve('binance-usdm', 'BTC/USDT', clock['t']) is None

    def test_cache_is_bounded(self):
        prov = FakeProvider({'BTC/USDT': [(T0 + i * 8 * H, 0.0, 1.0)
                                         for i in range(6)]})
        svc = _service(prov, max_entries=5)
        for i in range(30):
            svc.refresh('binance-usdm', f'SYM{i}USDT', T0, T0 + 48 * H)
        svc._evict()
        assert len(svc._cache) <= 5

    def test_cache_persists_and_reloads(self, tmp_path):
        path = tmp_path / 'schedules.json'
        provider = FakeProvider({'BTC/USDT': [(T0 + i * 8 * H, 0.0001, 1.0)
                                             for i in range(6)]})
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: provider,
            clock=lambda: (T0 + 48 * H) / 1000.0, cache_path=str(path),
            max_age_s=10 * 24 * 3600)
        svc.refresh('binance-usdm', 'BTC/USDT', T0, T0 + 48 * H)
        svc._flush_disk()
        reloaded = fs.FundingScheduleService(
            provider_factory=lambda v: FakeProvider(error='offline'),
            clock=lambda: (T0 + 49 * H) / 1000.0, cache_path=str(path),
            max_age_s=10 * 24 * 3600)
        ev = reloaded.resolve('binance-usdm', 'BTC/USDT', T0 + 49 * H)
        assert ev and ev['interval_ms'] == 8 * H

    def test_providers_are_independent_and_never_fall_back(self):
        binance = FakeProvider({'BTC/USDT': [(T0 + i * 8 * H, 0.0, 1.0)
                                            for i in range(6)]})
        gate = FakeProvider(error='gate is down')
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: binance if v == 'binance-usdm' else gate,
            clock=lambda: (T0 + 48 * H) / 1000.0, persist=False)
        assert svc.resolve('binance-usdm', 'BTC/USDT', T0 + 48 * H)
        assert svc.resolve('gate-usdt', 'BTC/USDT', T0 + 48 * H) is None
        assert 'gate' not in {c[0] for c in binance.calls}

    def test_binance_provider_parses_and_paginates(self):
        pages = {}

        def transport(url, params):
            start = params['startTime']
            rows = [{'symbol': 'BTC/USDT',
                     'fundingTime': T0 + i * 8 * H,
                     'fundingRate': '0.0001',
                     'markPrice': '100.0'} for i in range(2)]
            if start <= T0:
                # Pretend the page is full to force a second request.
                rows = [{'symbol': 'BTC/USDT', 'fundingTime': T0 + i * H,
                         'fundingRate': '0.0001', 'markPrice': '100.0'}
                        for i in range(1000)]
            pages[len(pages)] = rows
            return rows

        prov = BinanceUsdmFunding(transport=transport, sleep=lambda s: None,
                                  clock=lambda: 0.0)
        got = prov.settlements('BTC/USDT:USDT', T0, T0 + 100 * H)
        assert got and all(isinstance(g, Settlement) for g in got)
        assert got[0].mark == pytest.approx(100.0)

    def test_binance_provider_rejects_conflicting_evidence(self):
        def transport(url, params):
            return [{'fundingTime': T0, 'fundingRate': '0.0001',
                     'markPrice': '1'},
                    {'fundingTime': T0, 'fundingRate': '0.0002',
                     'markPrice': '1'}]

        prov = BinanceUsdmFunding(transport=transport, sleep=lambda s: None)
        with pytest.raises(FundingEvidenceError):
            prov.settlements('BTC/USDT', T0, T0 + H)

    def test_provider_retries_transient_then_fails_closed(self):
        calls = {'n': 0}

        def transport(url, params):
            calls['n'] += 1
            raise OSError('boom')

        prov = BinanceUsdmFunding(transport=transport, sleep=lambda s: None,
                                  clock=lambda: 0.0, retries=3)
        with pytest.raises(FundingEvidenceError):
            prov.settlements('BTC/USDT', T0, T0 + H)
        assert calls['n'] == 3

    def test_gate_provider_uses_its_own_contract_and_seconds(self):
        seen = {}

        def transport(url, params):
            seen.update(params)
            return [{'t': (T0 // 1000) + i * 4 * 3600, 'r': '0.00002'}
                    for i in range(6)]

        prov = GateUsdtFunding(transport=transport, sleep=lambda s: None,
                               clock=lambda: 0.0)
        got = prov.settlements('BAS/USDT:USDT', T0, T0 + 24 * H)
        assert seen['contract'] == 'BAS_USDT'
        assert got[0].ms == T0


# ---------------------------------------------------------------- H1b ----
class TestFundingBooking:
    def _svc(self, provider):
        return _service(provider)

    def test_long_pays_and_short_receives_at_the_venue_mark(self, dbf):
        uid = _user(dbf, 'book1')
        long_id = _trade(dbf, uid, pair='WIF/USDT', side='LONG', amount=100.0,
                         entry=T0)
        short_id = _trade(dbf, uid, pair='WIF/USDT', side='SHORT', amount=100.0,
                          entry=T0)
        # mark 2.0 at settlement -> notional 200; rate 0.001 -> 0.20
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 2.0)]})
        out = settle_book(dbf, uid, 'adaptive', now_ms=T0 + 6 * H,
                          service=self._svc(provider),
                          instrument_lookup=_lookup('swap'))
        assert out['booked'] == 2 and out['coverage'] == 'complete'
        amounts = {r.trade_id: r.amount for r in
                   dbf.get_session().query(PaperFunding).all()}
        assert amounts[long_id] == pytest.approx(-0.2)
        assert amounts[short_id] == pytest.approx(0.2)
        dbf.Session.remove()
        assert dbf.paper_funding_total(uid, 'adaptive') == pytest.approx(0.0)

    def test_negative_funding_reverses_direction(self, dbf):
        uid = _user(dbf, 'book2')
        tid = _trade(dbf, uid, pair='WIF/USDT', side='LONG', amount=10.0,
                     entry=T0)
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, -0.0005, 100.0)]})
        settle_book(dbf, uid, 'adaptive', now_ms=T0 + 5 * H,
                    service=self._svc(provider),
                    instrument_lookup=_lookup('swap'))
        row = dbf.get_session().query(PaperFunding).filter_by(
            trade_id=tid).one()
        assert row.amount == pytest.approx(+0.5)     # a long RECEIVES
        dbf.Session.remove()

    def test_replay_restart_and_duplicate_reply_book_once(self, dbf):
        uid = _user(dbf, 'book3')
        _trade(dbf, uid, pair='WIF/USDT', side='SHORT', entry=T0)
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0),
                                             (T0 + 4 * H, 0.001, 1.0)]})
        for _ in range(3):
            out = settle_book(dbf, uid, 'adaptive', now_ms=T0 + 6 * H,
                              service=self._svc(provider),
                              instrument_lookup=_lookup('swap'))
        assert out['booked'] == 0
        assert out['already_booked'] == 1     # de-duplicated to one settlement
        s = dbf.get_session()
        try:
            assert s.query(PaperFunding).count() == 1
        finally:
            dbf.Session.remove()

    def test_missing_causal_mark_books_nothing_and_reports_a_gap(self, dbf):
        uid = _user(dbf, 'book4')
        _trade(dbf, uid, pair='WIF/USDT', side='SHORT', entry=T0)
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, None)]},
                                marks={})
        out = settle_book(dbf, uid, 'adaptive', now_ms=T0 + 6 * H,
                          service=self._svc(provider),
                          instrument_lookup=_lookup('swap'))
        assert out['booked'] == 0
        assert out['gap_count'] == 1
        assert out['coverage'] == 'partial'
        assert dbf.paper_funding_total(uid, 'adaptive') == 0.0

    def test_venue_unreadable_never_books_zero_labeled_complete(self, dbf):
        uid = _user(dbf, 'book5')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        provider = FakeProvider(error='HTTP 500')
        out = settle_book(dbf, uid, 'adaptive', now_ms=T0 + 6 * H,
                          service=self._svc(provider),
                          instrument_lookup=_lookup('swap'))
        assert out['booked'] == 0
        assert out['coverage'] == 'unresolved'
        assert out['ok'] is False
        rows = dbf.funding_coverage_rows(uid, 'adaptive')
        assert rows and rows[0]['status'] == 'unresolved'

    def test_spot_instrument_is_never_charged(self, dbf):
        uid = _user(dbf, 'book6')
        _trade(dbf, uid, pair='PAXG/USDT', entry=T0)
        provider = FakeProvider({'PAXG/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        out = settle_book(dbf, uid, 'adaptive', now_ms=T0 + 6 * H,
                          service=self._svc(provider),
                          instrument_lookup=_lookup({'PAXG/USDT': 'spot'}))
        assert out['booked'] == 0
        # A01: coverage is reported per (venue, pair, account) scope, so the
        # spot book is addressable and cannot be confused with a same-pair
        # derivative book on another venue.
        spot = [v for k, v in out['pairs'].items() if k.startswith('PAXG/USDT@')]
        assert spot and spot[0]['status'] == 'not_applicable', out['pairs']

    def test_closed_position_still_owes_funding_published_late(self, dbf):
        """Delayed settlement: the venue published after the close."""
        uid = _user(dbf, 'book7')
        tid = _trade(dbf, uid, pair='WIF/USDT', side='SHORT', amount=50.0,
                     entry=T0, exit_=T0 + 10 * H)
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0),
                                             (T0 + 8 * H, 0.001, 1.0),
                                             (T0 + 12 * H, 0.001, 1.0)]})
        out = settle_book(dbf, uid, 'adaptive', now_ms=T0 + 10 * H,
                          service=self._svc(provider),
                          instrument_lookup=_lookup('swap'))
        assert out['booked'] == 2      # 4h and 8h, never the 12h one
        got = [r.settlement_ms for r in dbf.get_session().query(
            PaperFunding).filter_by(trade_id=tid).all()]
        dbf.Session.remove()
        assert sorted(got) == [T0 + 4 * H, T0 + 8 * H]

    def test_settlement_exactly_at_entry_or_exit(self, dbf):
        uid = _user(dbf, 'book8')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0 + 4 * H,
               exit_=T0 + 8 * H)
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0),
                                             (T0 + 8 * H, 0.001, 1.0)]})
        out = settle_book(dbf, uid, 'adaptive', now_ms=T0 + 9 * H,
                          service=self._svc(provider),
                          instrument_lookup=_lookup('swap'))
        # entry < settlement <= exit: only the exit boundary counts
        assert out['booked'] == 1

    def test_books_are_isolated_by_user_and_strategy(self, dbf):
        u1 = _user(dbf, 'iso1')
        u2 = _user(dbf, 'iso2')
        t1 = _trade(dbf, u1, pair='WIF/USDT', entry=T0)
        t2 = _trade(dbf, u2, pair='WIF/USDT', entry=T0)
        t3 = _trade(dbf, u1, pair='WIF/USDT', entry=T0, strategy='supply_demand')
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        out = settle_book(dbf, u1, 'adaptive', now_ms=T0 + 6 * H,
                          service=self._svc(provider),
                          instrument_lookup=_lookup('swap'))
        assert out['booked'] == 1
        ids = {r.trade_id for r in dbf.get_session().query(PaperFunding).all()}
        dbf.Session.remove()
        assert ids == {t1}
        assert t2 not in ids and t3 not in ids

    def test_non_paper_trade_is_refused(self, dbf):
        uid = _user(dbf, 'live1')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0, is_paper=False)
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        out = settle_book(dbf, uid, 'adaptive', now_ms=T0 + 6 * H,
                          service=self._svc(provider),
                          instrument_lookup=_lookup('swap'))
        assert out['booked'] == 0
        assert dbf.paper_funding_total(uid, 'adaptive') == 0.0

    def test_books_keep_their_own_exchange_venue(self, dbf):
        """A Gate book never uses Binance evidence (and vice versa)."""
        uid = _user(dbf, 'venue1')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0, exchange='gateio')
        binance = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        gate = FakeProvider(error='gate down')
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: binance if v == 'binance-usdm' else gate,
            clock=lambda: T0 + 6 * H, persist=False)
        out = settle_book(dbf, uid, 'adaptive', now_ms=T0 + 6 * H,
                          service=svc, instrument_lookup=_lookup('swap'))
        assert out['booked'] == 0
        assert out['coverage'] == 'unresolved'
        assert binance.calls == []


    def test_venue_clock_jitter_is_not_a_missing_settlement(self, dbf):
        """Binance's fundingTime is a few hundred ms after the boundary.

        Comparing a recorded settlement to an idealised grid with `==`
        reported every real settlement as BOTH missing and unexpected. The
        comparison now allows the venue's own clock tolerance.
        """
        uid = _user(dbf, 'jitter')
        tid = _trade(dbf, uid, pair='WIF/USDT', side='SHORT', amount=10.0,
                     entry=T0, exit_=T0 + 8 * H)
        provider = FakeProvider({'WIF/USDT': [
            (T0 + 4 * H + 743, 0.001, 1.0),      # venue jitter: +743 ms
            (T0 + 8 * H + 61, 0.001, 1.0)]})
        settle_book(dbf, uid, 'adaptive', now_ms=T0 + 9 * H,
                    service=_service(provider),
                    instrument_lookup=_lookup('swap'))
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0, instrument_lookup=_lookup('swap'),
            funding_schedules={'WIF/USDT': 4 * 3600 * 1000})
        assert rec['missing_count'] == 0, rec['missing_settlements']
        assert rec['unexpected_settlements'] == []
        assert rec['reconciled'] is True
        assert tid


# ---------------------------------------------------------------- H3 ----
class TestFinancialConservation:
    def test_equity_delta_equals_ledger_total_and_pnl_is_untouched(self, dbf):
        uid = _user(dbf, 'cons1')
        tid = _trade(dbf, uid, pair='WIF/USDT', side='SHORT', amount=100.0,
                     entry=T0, exit_=T0 + 12 * H)
        start = 1000.0
        before_equity = dbf.paper_momentum_equity(uid, start, strategy='adaptive')
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0),
                                             (T0 + 8 * H, 0.001, 1.0),
                                             (T0 + 12 * H, 0.001, 1.0)]})
        settle_book(dbf, uid, 'adaptive', now_ms=T0 + 13 * H,
                    service=_service(provider),
                    instrument_lookup=_lookup('swap'))
        ledger = dbf.paper_funding_total(uid, 'adaptive')
        after = dbf.paper_momentum_equity(uid, start, strategy='adaptive')
        assert ledger == pytest.approx(0.3)          # 3 * 0.1
        assert after - before_equity == pytest.approx(ledger)
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0, instrument_lookup=_lookup('swap'),
            funding_schedules={'WIF/USDT': 4 * 3600 * 1000})
        assert rec['rows'] == 3
        assert rec['reconciled'] is True
        assert rec['ok'] is True, rec
        assert rec['equity_delta_from_funding'] == pytest.approx(ledger)
        # The trade row itself was never rewritten by funding booking.
        s = dbf.get_session()
        try:
            assert s.query(Trade).filter_by(id=tid).one().pnl is None
        finally:
            dbf.Session.remove()

    def test_cash_plus_realised_plus_funding_is_an_exact_identity(self, dbf):
        uid = _user(dbf, 'cons2')
        row = dbf.log_trade({'user_id': uid, 'pair': 'WIF/USDT', 'side': 'LONG',
                             'entry_price': 1.0, 'amount': 100.0,
                             'stop_loss': 0.9, 'take_profit': 1.2,
                             'strategy': 'adaptive', 'is_paper': True,
                             'status': 'OPEN'})
        tid = int(row['id'])
        dbf.close_trade(tid, 1.2, 19.98, 'Take Profit', fees=0.02)
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        settle_book(dbf, uid, 'adaptive', now_ms=T0 + 5 * H,
                    service=_service(provider),
                    instrument_lookup=_lookup('swap'))
        # The trade's entry/exit are "now", so no settlement crossed it.
        assert dbf.paper_funding_total(uid, 'adaptive') == pytest.approx(0.0)
        equity = dbf.paper_momentum_equity(uid, 1000.0, strategy='adaptive')
        assert equity == pytest.approx(1000.0 + 19.98)

    def test_concurrent_booking_of_the_same_settlement_applies_once(self, tmp_path):
        path = tmp_path / 'conc.db'
        setup = DBHandler(f'sqlite:///{path}')
        uid = _user(setup, 'conc')
        _trade(setup, uid, pair='WIF/USDT', entry=T0)
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        results = []
        barrier = threading.Barrier(2)

        def worker():
            db = DBHandler(f'sqlite:///{path}')
            barrier.wait(timeout=10)
            try:
                out = settle_book(db, uid, 'adaptive', now_ms=T0 + 6 * H,
                                  service=_service(provider),
                                  instrument_lookup=_lookup('swap'))
                results.append(out['booked'])
            except Exception:                  # pragma: no cover - reported
                results.append(-1)
            finally:
                db.Session.remove()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        s = setup.get_session()
        try:
            assert s.query(PaperFunding).count() == 1
        finally:
            setup.Session.remove()
        assert sum(results) == 1
