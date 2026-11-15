"""Regression tests for the three live blockers (run_live safety).

Fully isolated: fake exchange + fake DB. No credentials, no network, no
real database, no orders. Run from the project root:

    venv/bin/python -m unittest tests.test_live_safety -v
"""
import math
import types
import unittest

from core import supply_demand as sd_mod


# ------------------------------------------------------------------ fakes

class FakeRules:
    """UB/USDT-like precision: amount step 1 (truncate), price tick 1e-5 (round).
    Mirrors ccxt: amount_to_precision truncates, price_to_precision rounds."""
    def format_amount(self, symbol, amount):
        return float(math.floor(float(amount)))

    def format_price(self, symbol, price):
        return round(float(price), 5)


class FakeInner:
    def __init__(self, open_orders=None):
        self.open_orders = open_orders or []

    def fetch_open_orders(self, symbol=None):
        return list(self.open_orders)

    def fetch_my_trades(self, symbol, limit=20):
        return []


class FakeExchange:
    dry_run = False

    def __init__(self, positions=None, open_orders=None, sl_ok=True, tp_ok=True,
                 close_ok=True, entry_status=('closed', 100.0, 1.0)):
        self.positions = positions or []
        self.exchange = FakeInner(open_orders)
        self.rules = FakeRules()
        self.sl_ok, self.tp_ok, self.close_ok = sl_ok, tp_ok, close_ok
        self.entry_status = entry_status
        self.calls = []
        self._live_orders = set()

    @staticmethod
    def normalize_symbol(s):
        return (s or '').split(':')[0]

    def fetch_positions_cached(self, max_age_s=30):
        return self.positions

    def fetch_entry_order(self, pair, oid):
        self.calls.append(('fetch_entry_order', pair, oid))
        return self.entry_status

    def cancel_entry_order(self, pair, oid):
        self.calls.append(('cancel_entry_order', pair, oid))
        return True

    def cancel_order(self, oid, pair):
        self.calls.append(('cancel_order', pair, oid))
        return True

    def place_stop_loss_order(self, pair, side, amount, price):
        self.calls.append(('sl', pair, amount, price))
        if not self.sl_ok:
            return None
        self._live_orders.add('SL1')
        return 'SL1'

    def place_take_profit_order(self, pair, side, amount, price):
        self.calls.append(('tp', pair, amount, price))
        if not self.tp_ok:
            return None
        self._live_orders.add('TP1')
        return 'TP1'

    def fetch_order_status(self, oid, pair):
        return {'status': 'open'} if oid in self._live_orders else None

    def close_position(self, pair, side, amount):
        self.calls.append(('close_position', pair, side, amount))
        return {'id': 'CLOSE1'} if self.close_ok else False


def trade(**kw):
    base = dict(id=1, pair='UB/USDT', side='LONG', amount=100.0, entry_price=1.0,
                stop_loss=0.9, take_profit=1.2, stop_order_id=None, tp_order_id=None,
                strategy='supply_demand', is_paper=False, entry_order_id=None,
                zone_key=None)
    base.update(kw)
    return types.SimpleNamespace(**base)


class FakeDB:
    def __init__(self, open_trades=None, pending=None):
        self.open_trades = open_trades or []
        self.pending = pending or []
        self.calls = []

    def get_open_trades(self, user_id=None, include_paper=False):
        return list(self.open_trades)

    def get_pending_trades(self, user_id=None, strategy=None):
        return list(self.pending)

    def __getattr__(self, name):
        # Record any mutating call (cancel_pending, set_entry_order_id,
        # promote_pending, update_stop_loss, ...) for assertions.
        def rec(*a, **k):
            self.calls.append((name, a))
            if name == 'promote_pending':
                tid, px, amt = a
                t = next(p for p in self.pending if p.id == tid)
                return {'id': t.id, 'pair': t.pair, 'side': t.side, 'amount': amt,
                        'stop_loss': t.stop_loss, 'take_profit': t.take_profit,
                        'zone_key': None}
            return None
        return rec

    def called(self, name):
        return [c for c in self.calls if c[0] == name]


class FakeSD:
    risk_percent = 1.0

    def __init__(self):
        self.check_entry_calls = 0

    def zones_for(self, df):
        return ['zone']

    def record_fill(self, key):
        pass

    def start_cooldown(self, *a):
        pass

    def check_entry(self, *a, **k):
        self.check_entry_calls += 1
        return None


def run(ex, db, can_enter=False, sd=None):
    return sd_mod.run_live(sd or FakeSD(), 1, db, {}, ex, 1000.0,
                           notifier=None, can_enter=can_enter,
                           strategy_name='supply_demand')


POS = [{'symbol': 'UB/USDT:USDT', 'contracts': 100.0}]


# ------------------------------------------------------------------ tests

class Blocker1_StopFailureSafety(unittest.TestCase):

    def test_fill_then_sl_fails_is_flattened_and_safe_mode(self):
        pend = trade(entry_order_id='E1')
        ex = FakeExchange(positions=POS, sl_ok=False)
        db = FakeDB(pending=[pend])
        res = run(ex, db)
        closes = [c for c in ex.calls if c[0] == 'close_position']
        self.assertEqual(len(closes), 1, 'exposed fill must be closed')
        self.assertEqual(closes[0][1:], ('UB/USDT', 'LONG', 100.0))
        self.assertEqual(res['safe_mode_trigger'], 'UNPROTECTED_POSITION_FLATTENED')

    def test_sl_fails_and_close_fails_raises_safe_mode(self):
        pend = trade(entry_order_id='E1')
        ex = FakeExchange(positions=POS, sl_ok=False, close_ok=False)
        res = run(ex, FakeDB(pending=[pend]))
        self.assertEqual(res['safe_mode_trigger'], 'UNPROTECTED_POSITION_CLOSE_FAILED')
        self.assertTrue(any('EXPOSED' in e or 'STOP FAILED' in e for e in res['errors']))

    def test_open_position_without_stop_step2_flattens(self):
        ex = FakeExchange(positions=POS, sl_ok=False)
        res = run(ex, FakeDB(open_trades=[trade()]))
        self.assertTrue(any(c[0] == 'close_position' for c in ex.calls))
        self.assertEqual(res['safe_mode_trigger'], 'UNPROTECTED_POSITION_FLATTENED')

    def test_sl_ok_tp_fails_keeps_position_no_safe_mode(self):
        pend = trade(entry_order_id='E1')
        ex = FakeExchange(positions=POS, sl_ok=True, tp_ok=False)
        res = run(ex, FakeDB(pending=[pend]))
        self.assertFalse(any(c[0] == 'close_position' for c in ex.calls),
                         'a position with a verified stop must not be dumped')
        self.assertIsNone(res['safe_mode_trigger'])
        self.assertTrue(any('TP missing' in e for e in res['errors']))

    def test_tp_missing_is_retried_in_step2(self):
        ex = FakeExchange(positions=POS)
        ex._live_orders.add('SLX')
        t = trade(stop_order_id='SLX', tp_order_id=None)
        run(ex, FakeDB(open_trades=[t]))
        self.assertTrue(any(c[0] == 'tp' for c in ex.calls), 'TP must be retried')
        self.assertFalse(any(c[0] == 'sl' for c in ex.calls), 'live stop must be kept')

    def test_happy_path_brackets_no_close(self):
        pend = trade(entry_order_id='E1')
        ex = FakeExchange(positions=POS)
        res = run(ex, FakeDB(pending=[pend]))
        self.assertEqual(res['bracketed'], ['UB/USDT'])
        self.assertFalse(any(c[0] == 'close_position' for c in ex.calls))
        self.assertIsNone(res['safe_mode_trigger'])


class Blocker2_LostOrderRounding(unittest.TestCase):
    # DB row holds raw sizing output; the resting order holds exchange-rounded
    # values (real UB/USDT example: 68917.2345 -> 68917, 0.14197512 -> 0.14198).
    RAW_AMT, RAW_PX = 68917.2345, 0.14197512

    def pending(self):
        return trade(amount=self.RAW_AMT, entry_price=self.RAW_PX, entry_order_id=None)

    def order(self, oid='O1', amt=68917.0, px=0.14198, side='buy'):
        return {'id': oid, 'side': side, 'type': 'limit', 'amount': amt, 'price': px}

    def test_old_raw_compare_would_have_missed(self):
        self.assertGreater(abs(68917.0 - self.RAW_AMT), 1e-6)
        self.assertGreater(abs(0.14198 - self.RAW_PX), 1e-6)

    def test_rounded_order_is_adopted_not_cancelled(self):
        ex = FakeExchange(open_orders=[self.order()], entry_status=('open', 0.0, None))
        db = FakeDB(pending=[self.pending()])
        res = run(ex, db)
        self.assertEqual(db.called('set_entry_order_id'), [('set_entry_order_id', (1, 'O1'))])
        self.assertEqual(db.called('cancel_pending'), [])
        self.assertIsNone(res['safe_mode_trigger'])

    def test_unmatched_same_side_limit_preserves_pending_and_safe(self):
        ex = FakeExchange(open_orders=[self.order(px=0.15)])
        db = FakeDB(pending=[self.pending()])
        res = run(ex, db)
        self.assertEqual(db.called('cancel_pending'), [], 'never cancel on a guess')
        self.assertEqual(res['safe_mode_trigger'], 'AMBIGUOUS_LOST_ORDER')

    def test_two_matches_is_ambiguous(self):
        ex = FakeExchange(open_orders=[self.order('O1'), self.order('O2')])
        db = FakeDB(pending=[self.pending()])
        res = run(ex, db)
        self.assertEqual(db.called('cancel_pending'), [])
        self.assertEqual(db.called('set_entry_order_id'), [])
        self.assertEqual(res['safe_mode_trigger'], 'AMBIGUOUS_LOST_ORDER')

    def test_other_side_order_ignored_then_confirmed_absent(self):
        ex = FakeExchange(open_orders=[self.order(side='sell')])
        db = FakeDB(pending=[self.pending()])
        res = run(ex, db)
        self.assertEqual(len(db.called('cancel_pending')), 1)
        self.assertIsNone(res['safe_mode_trigger'])

    def test_truly_absent_and_no_position_is_cancelled(self):
        db = FakeDB(pending=[self.pending()])
        res = run(FakeExchange(), db)
        self.assertEqual(len(db.called('cancel_pending')), 1)
        self.assertIsNone(res['safe_mode_trigger'])


class Blocker3_SafeModeTriggerSurvives(unittest.TestCase):

    def test_untracked_position_from_lost_order_is_returned(self):
        db = FakeDB(pending=[trade(entry_order_id=None)])
        res = run(FakeExchange(positions=POS), db)
        self.assertEqual(res['safe_mode_trigger'], 'UNTRACKED_POSITION_FROM_LOST_ORDER')
        self.assertEqual(db.called('cancel_pending'), [])

    def test_ambiguous_trigger_survives_later_steps_and_can_enter_false(self):
        o = {'id': 'O1', 'side': 'buy', 'type': 'limit', 'amount': 100.0, 'price': 1.0}
        o2 = dict(o, id='O2')
        ex = FakeExchange(open_orders=[o, o2])
        res = run(ex, FakeDB(pending=[trade()]), can_enter=False)
        self.assertEqual(res['safe_mode_trigger'], 'AMBIGUOUS_LOST_ORDER')

    def test_trigger_survives_dry_run_guard_return(self):
        o = {'id': 'O1', 'side': 'buy', 'type': 'limit', 'amount': 100.0, 'price': 1.0}
        ex = FakeExchange(open_orders=[o, dict(o, id='O2')])
        ex.dry_run = True
        sd = FakeSD()
        res = run(ex, FakeDB(pending=[trade()]), can_enter=True, sd=sd)
        self.assertEqual(res['safe_mode_trigger'], 'AMBIGUOUS_LOST_ORDER')
        self.assertEqual(sd.check_entry_calls, 0, 'dry_run guard must still stop entries')

    def test_size_increase_trigger(self):
        big = [{'symbol': 'UB/USDT:USDT', 'contracts': 150.0}]
        ex = FakeExchange(positions=big)
        ex._live_orders.update({'SLX', 'TPX'})
        t = trade(stop_order_id='SLX', tp_order_id='TPX')
        res = run(ex, FakeDB(open_trades=[t]))
        self.assertEqual(res['safe_mode_trigger'], 'ORPHAN_POSITION_SIZE_INCREASE')

    def test_first_reason_wins(self):
        # lost order became a position (step 1) AND the stop cannot be placed
        # on another open row (step 2): the earliest fault is recorded.
        pend = trade(id=2, pair='UB/USDT', entry_order_id=None)
        other = trade(id=3, pair='XX/USDT')
        pos = POS + [{'symbol': 'XX/USDT:USDT', 'contracts': 100.0}]
        ex = FakeExchange(positions=pos, sl_ok=False)
        res = run(ex, FakeDB(open_trades=[other], pending=[pend]))
        self.assertEqual(res['safe_mode_trigger'], 'UNTRACKED_POSITION_FROM_LOST_ORDER')
        self.assertTrue(any('UNPROTECTED_POSITION_FLATTENED' in e for e in res['errors']))

    def test_caller_persists_trigger(self):
        """main.py hands the trigger to UserRuntime._trigger_safe_mode, which
        must persist SAFE to the DB."""
        from core.user_runtime import UserRuntime
        rt = UserRuntime.__new__(UserRuntime)
        rt.user_id, rt.health_status = 1, 'READY'
        rt.safe_mode_reason = rt.last_safe_mode_reason = None
        db = FakeDB()
        rt._trigger_safe_mode('AMBIGUOUS_LOST_ORDER', 'x', None, db)
        self.assertEqual(rt.health_status, 'SAFE')
        self.assertEqual(db.called('set_user_health_status'),
                         [('set_user_health_status', (1, 'SAFE', 'AMBIGUOUS_LOST_ORDER'))])

    def test_main_wires_trigger_to_safe_mode(self):
        from pathlib import Path
        src = (Path(__file__).resolve().parent.parent / 'main.py').read_text(encoding='utf-8')
        self.assertIn("res.get('safe_mode_trigger')", src)
        self.assertIn('rt._trigger_safe_mode(trigger', src)
        self.assertIn("rt.health_status != 'SAFE'", src)   # entry gate


class CloseIsReduceOnly(unittest.TestCase):
    def test_close_position_sends_reduce_only_market(self):
        from core.exchange_handler import ExchangeHandler
        h = ExchangeHandler.__new__(ExchangeHandler)
        h.public_only, h.dry_run = False, False
        h.rules = FakeRules()
        sent = []

        class Inner:
            def create_order(self, *a, **k):
                sent.append((a, k))
                return {'id': 'C'}
        h.exchange = Inner()
        h.get_exchange_symbol = lambda s: s + ':USDT'
        self.assertTrue(h.close_position('UB/USDT', 'LONG', 100.4))
        (a, k), = sent
        self.assertEqual(a[:4], ('UB/USDT:USDT', 'market', 'sell', 100.0))
        self.assertEqual(k.get('params'), {'reduceOnly': True})


if __name__ == '__main__':
    unittest.main()
