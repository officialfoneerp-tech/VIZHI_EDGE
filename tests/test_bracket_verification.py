"""SL/TP verification: a bracket order is only treated as missing on a
DEFINITIVE exchange answer. A read error must never duplicate a live stop or
flatten a protected position.

Real ExchangeHandler.fetch_order_status + real run_live over a fake ccxt client
that raises real ccxt exception types. Placement / close calls are recorded,
never sent. No network, no credentials. Run from the project root:

    PYTHONDONTWRITEBYTECODE=1 venv/bin/python -m unittest tests.test_bracket_verification -v
"""
import types
import unittest

import ccxt

from core import supply_demand as sd_mod
from core.exchange_handler import ExchangeHandler

NF = lambda: ccxt.OrderNotFound('-2013 Order does not exist.')
TIMEOUT = lambda: ccxt.RequestTimeout('timed out')
ALGO = lambda st, **kw: dict({'algoId': 1, 'algoStatus': st, 'triggerPrice': '0.013', 'avgFillPrice': '0'}, **kw)


class Inner:
    """ccxt-like client. Regular fetch_order raises `regular` (an algoId is not
    a regular order). Algo replies per id: list consumed per call, last one
    sticky; Exception instances are raised."""
    def __init__(self, regular=None, algo=None):
        self.regular = regular or NF
        self.algo = {k: list(v) for k, v in (algo or {}).items()}
        self.algo_calls = 0

    def fetch_order(self, oid, symbol):
        raise self.regular()

    def market(self, symbol):
        return {'id': symbol.replace('/', '').split(':')[0]}

    def fapiPrivateGetAlgoOrder(self, params):
        self.algo_calls += 1
        q = self.algo.get(str(params['algoId']))
        if q is None:
            raise NF()
        v = q.pop(0) if len(q) > 1 else q[0]
        if isinstance(v, BaseException):
            raise v
        return v

    def fetch_my_trades(self, *a, **k):
        return []


def handler(inner, exchange_id='binance'):
    h = ExchangeHandler.__new__(ExchangeHandler)
    h.dry_run, h.public_only, h.exchange_id, h.market_type = False, False, exchange_id, 'futures'
    h.exchange = inner
    return h


# ------------------------------------------------------------------ classification
class FetchOrderStatusClassification(unittest.TestCase):
    def st(self, regular=None, reply=None, missing=False):
        algo = {} if missing else {'77': [reply]}
        return handler(Inner(regular=regular, algo=algo)).fetch_order_status('77', 'TRUTH/USDT')['status']

    def test_algo_states(self):
        for algo_status, want in (('NEW', 'open'), ('WORKING', 'open'), ('PENDING', 'open'),
                                  ('TRIGGERING', 'open'), ('TRIGGERED', 'closed'), ('FINISHED', 'closed'),
                                  ('FILLED', 'closed'), ('CANCELED', 'stale'), ('CANCELLED', 'stale'),
                                  ('EXPIRED', 'stale'), ('REJECTED', 'stale'), ('FAILED', 'stale')):
            with self.subTest(algo_status=algo_status):
                self.assertEqual(self.st(reply=ALGO(algo_status)), want)

    def test_missing_empty_unrecognised_status_is_unknown(self):
        for reply in ({'algoId': 1}, ALGO(''), ALGO(None), ALGO('SOMETHING_NEW'), 'garbage', None):
            with self.subTest(reply=reply):
                self.assertEqual(self.st(reply=reply), 'unknown')

    def test_not_found_on_both_is_gone(self):
        self.assertEqual(self.st(missing=True), 'gone')

    def test_timeout_on_both_is_unknown(self):
        self.assertEqual(self.st(regular=TIMEOUT, reply=TIMEOUT()), 'unknown')

    def test_regular_timeout_then_algo_new_is_open(self):
        self.assertEqual(self.st(regular=TIMEOUT, reply=ALGO('NEW')), 'open')

    def test_regular_not_found_then_algo_transient_is_unknown(self):
        for exc in (TIMEOUT(), ccxt.NetworkError('reset'), ccxt.RateLimitExceeded('-1003'),
                    ccxt.AuthenticationError('-2015'), ccxt.ExchangeError('-1000'), ValueError('x')):
            with self.subTest(exc=type(exc).__name__):
                self.assertEqual(self.st(reply=exc), 'unknown')

    def test_regular_timeout_then_algo_not_found_is_unknown(self):
        self.assertEqual(self.st(regular=TIMEOUT, missing=True), 'unknown')

    def test_dry_run_and_no_id_unchanged(self):
        h = handler(Inner())
        self.assertIsNone(h.fetch_order_status(None, 'TRUTH/USDT'))
        h.dry_run = True
        self.assertIsNone(h.fetch_order_status('77', 'TRUTH/USDT'))


# ------------------------------------------------------------------ run_live harness
class Ex:
    dry_run = False

    def __init__(self, inner, position=3086.0, sl_ids=('SLN',), tp_ids=('TPN',), placed_state=None,
                 close_ok=True, entry=('closed', 3086.0, 0.012932)):
        self.inner, self.exchange = inner, inner
        self.h = handler(inner)
        self.position = position
        self.sl_ids, self.tp_ids = list(sl_ids), list(tp_ids)
        self.placed_state = placed_state or {}          # new id -> list of algo replies
        self.close_ok, self.entry = close_ok, entry
        self.sl_placed, self.tp_placed, self.closes, self.cancels = [], [], [], []
        self.rules = types.SimpleNamespace(format_amount=lambda s, a: float(a), format_price=lambda s, p: float(p))

    normalize_symbol = staticmethod(ExchangeHandler.normalize_symbol)

    def fetch_order_status(self, oid, symbol):
        return self.h.fetch_order_status(oid, symbol)

    def fetch_positions_cached(self, max_age_s=30):
        return [{'symbol': 'TRUTH/USDT:USDT', 'contracts': self.position}] if self.position else []

    def fetch_entry_order(self, *a):
        return self.entry

    def cancel_entry_order(self, *a):
        self.cancels.append(a)
        return True

    def cancel_order(self, *a):
        self.cancels.append(a)
        return True

    def _place(self, ids, record, args):
        record.append(args)
        oid = ids.pop(0) if ids else None
        if oid is not None:
            self.inner.algo[oid] = list(self.placed_state.get(oid, [ALGO('NEW')]))
        return oid

    def place_stop_loss_order(self, *a):
        return self._place(self.sl_ids, self.sl_placed, a)

    def place_take_profit_order(self, *a):
        return self._place(self.tp_ids, self.tp_placed, a)

    def close_position(self, *a):
        self.closes.append(a)
        return {'id': 'CLOSE'} if self.close_ok else False


class DB:
    """Persists bracket ids / status across cycles like the real DB would."""
    def __init__(self, open_rows=(), pending=()):
        self.rows = {r.id: r for r in list(open_rows) + list(pending)}
        self.calls = []

    def get_open_trades(self, user_id=None, include_paper=False):
        return [r for r in self.rows.values() if r.status == 'OPEN']

    def get_pending_trades(self, user_id=None, strategy=None):
        return [r for r in self.rows.values() if r.status == 'PENDING']

    def promote_pending(self, tid, px, amt):
        self.calls.append(('promote_pending', tid))
        r = self.rows[tid]
        r.status, r.entry_price, r.amount = 'OPEN', px, amt
        return {'id': r.id, 'pair': r.pair, 'side': r.side, 'amount': amt, 'entry_price': px,
                'stop_loss': r.stop_loss, 'take_profit': r.take_profit, 'zone_key': None}

    def update_stop_loss(self, tid, sl, oid=None):
        self.calls.append(('update_stop_loss', tid, oid))
        if oid is not None:
            self.rows[tid].stop_order_id = oid

    def set_tp_order_id(self, tid, oid):
        self.calls.append(('set_tp_order_id', tid, oid))
        self.rows[tid].tp_order_id = oid

    def clear_bracket_ids(self, tid, clear_sl, clear_tp):
        self.calls.append(('clear_bracket_ids', tid, clear_sl, clear_tp))
        if clear_sl:
            self.rows[tid].stop_order_id = None
        if clear_tp:
            self.rows[tid].tp_order_id = None

    def __getattr__(self, name):
        def rec(*a, **k):
            self.calls.append((name,) + a)
        return rec

    def called(self, name):
        return [c for c in self.calls if c[0] == name]


def row(**kw):
    base = dict(id=1128, pair='TRUTH/USDT', side='SHORT', amount=3086.0, entry_price=0.012932,
                stop_loss=0.0130363, take_profit=0.0127806, stop_order_id=None, tp_order_id=None,
                entry_order_id='1776036591', strategy='supply_demand', is_paper=False,
                status='OPEN', zone_key=None)
    base.update(kw)
    return types.SimpleNamespace(**base)


SD = types.SimpleNamespace(zones_for=lambda df: ['z'], record_fill=lambda k: None,
                           start_cooldown=lambda *a: None, check_entry=lambda *a, **k: None, risk_percent=1.0)


def cycle(ex, db):
    return sd_mod.run_live(SD, 1, db, {}, ex, 16.0, can_enter=False, strategy_name='supply_demand')


# ------------------------------------------------------------------ step 1.5
class Step15KeepsUnknown(unittest.TestCase):
    def test_unknown_sl_and_tp_are_kept_no_replacement_no_close(self):
        inner = Inner(algo={'SL1': [TIMEOUT()], 'TP1': [ALGO('')]})
        ex, r = Ex(inner), row(stop_order_id='SL1', tp_order_id='TP1')
        db = DB(open_rows=[r])
        with self.assertLogs('core.supply_demand', 'WARNING') as logs:
            res = cycle(ex, db)
        self.assertEqual(db.called('clear_bracket_ids'), [])
        self.assertEqual((r.stop_order_id, r.tp_order_id), ('SL1', 'TP1'))
        self.assertEqual((ex.sl_placed, ex.tp_placed, ex.closes), ([], [], []))
        self.assertIsNone(res['safe_mode_trigger'])
        line = '\n'.join(logs.output)
        for part in ('#1128', 'TRUTH/USDT', 'SL SL1', 'TP TP1', 'id kept, no replacement'):
            self.assertIn(part, line)

    def test_duplicate_prevention_over_several_failing_cycles(self):
        inner = Inner(algo={'SL1': [TIMEOUT()], 'TP1': [ccxt.NetworkError('reset')]})
        ex, r = Ex(inner), row(stop_order_id='SL1', tp_order_id='TP1')
        db = DB(open_rows=[r])
        for _ in range(3):
            cycle(ex, db)
        self.assertEqual((ex.sl_placed, ex.tp_placed, ex.closes), ([], [], []))

    def test_recovers_open_then_definitive_gone_replaces_exactly_once(self):
        inner = Inner(algo={'SL1': [TIMEOUT()], 'TP1': [ALGO('NEW')]})
        ex, r = Ex(inner), row(stop_order_id='SL1', tp_order_id='TP1')
        db = DB(open_rows=[r])
        cycle(ex, db)                                      # unknown -> kept
        inner.algo['SL1'] = [ALGO('NEW')]
        cycle(ex, db)                                      # open -> nothing
        self.assertEqual(ex.sl_placed, [])
        del inner.algo['SL1']                              # now definitively gone
        cycle(ex, db)
        self.assertEqual(len(ex.sl_placed), 1)             # exactly one replacement
        self.assertEqual(r.stop_order_id, 'SLN')
        self.assertEqual(ex.tp_placed, [])                 # live TP untouched
        self.assertEqual(ex.closes, [])

    def test_definitive_states_still_clear_and_replace(self):
        for reply in (ALGO('CANCELED'), ALGO('EXPIRED'), ALGO('FINISHED'), ALGO('TRIGGERED')):
            with self.subTest(reply=reply['algoStatus']):
                inner = Inner(algo={'SL1': [reply], 'TP1': [ALGO('NEW')]})
                ex, r = Ex(inner), row(stop_order_id='SL1', tp_order_id='TP1')
                cycle(ex, DB(open_rows=[r]))
                self.assertEqual(len(ex.sl_placed), 1)
                self.assertEqual(r.stop_order_id, 'SLN')

    def test_triggering_is_treated_as_live(self):
        inner = Inner(algo={'SL1': [ALGO('TRIGGERING')], 'TP1': [ALGO('NEW')]})
        ex, r = Ex(inner), row(stop_order_id='SL1', tp_order_id='TP1')
        cycle(ex, DB(open_rows=[r]))
        self.assertEqual((ex.sl_placed, ex.closes), ([], []))


# ------------------------------------------------------------------ bracket() existing check
class BracketExistingCheck(unittest.TestCase):
    def test_unknown_existing_sl_kept_when_tp_needs_placing(self):
        # step 2 enters bracket() because the TP is missing; the stored SL
        # cannot be read -> it must be kept, not duplicated.
        inner = Inner(algo={'SL1': [TIMEOUT()]})
        ex, r = Ex(inner), row(stop_order_id='SL1', tp_order_id=None)
        res = cycle(ex, DB(open_rows=[r]))
        self.assertEqual(ex.sl_placed, [])                 # no duplicate stop
        self.assertEqual(len(ex.tp_placed), 1)             # target placed
        self.assertEqual(r.stop_order_id, 'SL1')
        self.assertEqual(ex.closes, [])                    # SL unverified -> no flatten
        self.assertIsNone(res['safe_mode_trigger'])


# ------------------------------------------------------------------ fresh fill
class FreshFill(unittest.TestCase):
    def fill(self, **ex_kw):
        inner = Inner()
        ex = Ex(inner, **ex_kw)
        r = row(status='PENDING')
        db = DB(pending=[r])
        return ex, r, db, cycle(ex, db)

    def test_sl_placed_but_unverifiable_does_not_flatten(self):
        ex, r, db, res = self.fill(placed_state={'SLN': [TIMEOUT()]})
        self.assertEqual(ex.closes, [])
        self.assertIsNone(res['safe_mode_trigger'])
        self.assertEqual((r.status, r.stop_order_id, r.tp_order_id), ('OPEN', 'SLN', 'TPN'))
        self.assertTrue(any('unverified' in e for e in res['errors']))
        self.assertEqual(res['bracketed'], [])
        # next cycle the read works: verified, nothing re-placed
        ex.inner.algo['SLN'] = [ALGO('NEW')]
        res2 = cycle(ex, db)
        self.assertEqual((len(ex.sl_placed), len(ex.tp_placed), ex.closes), (1, 1, []))
        self.assertIsNone(res2['safe_mode_trigger'])

    def test_tp_placed_but_unverifiable_is_kept(self):
        ex, r, db, res = self.fill(placed_state={'TPN': [ccxt.RateLimitExceeded('-1003')]})
        self.assertEqual(ex.closes, [])
        self.assertIsNone(res['safe_mode_trigger'])
        self.assertEqual(r.tp_order_id, 'TPN')
        ex.inner.algo['TPN'] = [ccxt.RateLimitExceeded('-1003')]
        cycle(ex, db)
        self.assertEqual(len(ex.tp_placed), 1)             # no replacement TP while unknown

    def test_happy_path_unchanged(self):
        ex, r, db, res = self.fill()
        self.assertEqual(res['bracketed'], ['TRUTH/USDT'])
        self.assertEqual(ex.closes, [])

    def test_no_returned_sl_id_still_flattens(self):
        ex, r, db, res = self.fill(sl_ids=(None,))
        self.assertGreaterEqual(len(ex.closes), 1)            # emergency close happened (step 2 may retry on the same cycle - pre-existing)
        self.assertEqual(res['safe_mode_trigger'], 'UNPROTECTED_POSITION_FLATTENED')

    def test_definitive_bad_sl_state_after_placement_still_flattens(self):
        for reply in (ALGO('CANCELED'), ALGO('REJECTED'), ALGO('FINISHED')):
            with self.subTest(reply=reply['algoStatus']):
                ex, r, db, res = self.fill(placed_state={'SLN': [reply]})
                self.assertGreaterEqual(len(ex.closes), 1)            # emergency close happened (step 2 may retry on the same cycle - pre-existing)
                self.assertEqual(res['safe_mode_trigger'], 'UNPROTECTED_POSITION_FLATTENED')

    def test_sl_not_found_right_after_placement_waits_one_cycle(self):
        # Placed (the exchange returned an id) but the exchange does not find
        # it. In the placement cycle that is propagation lag (seen live on
        # 2026-09-29): no flatten, id kept. The NEXT cycle's 'gone' is
        # definitive and the existing emergency behaviour applies.
        inner = Inner()
        ex = Ex(inner)
        orig = ex._place

        def place_then_vanish(ids, record, args):
            oid = orig(ids, record, args)
            if record is ex.sl_placed:
                inner.algo.pop(oid, None)
            return oid
        ex._place = place_then_vanish
        r = row(status='PENDING')
        db = DB(pending=[r])
        res = cycle(ex, db)
        self.assertEqual(ex.closes, [])
        self.assertIsNone(res['safe_mode_trigger'])
        self.assertEqual(r.stop_order_id, 'SLN')
        res2 = cycle(ex, db)                                  # still not found: definitive now
        self.assertGreaterEqual(len(ex.closes), 1)            # replacement got no id -> emergency close
        self.assertEqual(res2['safe_mode_trigger'], 'UNPROTECTED_POSITION_FLATTENED')

    def test_close_failure_path_unchanged(self):
        ex, r, db, res = self.fill(sl_ids=(None,), close_ok=False)
        self.assertEqual(res['safe_mode_trigger'], 'UNPROTECTED_POSITION_CLOSE_FAILED')


if __name__ == '__main__':
    unittest.main()
