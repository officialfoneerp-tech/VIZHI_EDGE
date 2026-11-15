"""Offline tests for the 2026-10-27 risk-hardening guards.

Covers, without network, credentials or real orders:
  1. Binance stop/TP orders pin an explicit trigger basis (workingType).
  2. setup_futures_symbol verifies the leverage the exchange actually set
     (set_leverage reply, else one Binance read-back) and fails closed on a
     mismatch; an unreadable reply alone does not block.
  3. run_live holds an entry whose stop sits inside the liquidation buffer
     (LIQ_TOO_CLOSE), and lets a safely-distanced stop through.
  4. run_live caps same-side exposure (SAME_SIDE_CAP) and still admits the
     opposite side.
  5. The losing-streak hold (UserRuntime.losing_streak_reached) trips only
     when the last N real closes are all losses.

Run from the project root: venv/bin/python -m unittest tests.test_risk_guards -v
"""
import math
import types
import unittest

import pandas as pd

from core import supply_demand as sd_mod
from core.exchange_handler import ExchangeHandler
from core.user_runtime import UserRuntime
from tests.test_live_safety import FakeDB, FakeExchange, FakeRules, trade


# ------------------------------------------------------------------ fakes

class CapturingInner:
    """Stands in for the ccxt client: records create_order params."""

    def __init__(self):
        self.orders = []

    def create_order(self, symbol, otype, side, amount, price, params):
        self.orders.append({'symbol': symbol, 'type': otype, 'side': side,
                            'amount': amount, 'price': price, 'params': dict(params)})
        return {'id': 'X1'}


def bare_handler(exchange_id='binance', inner=None):
    """An ExchangeHandler without __init__: only the attributes the methods
    under test touch. Keeps ccxt out of the test entirely."""
    h = ExchangeHandler.__new__(ExchangeHandler)
    h.dry_run = False
    h.market_type = 'futures'
    h.exchange_id = exchange_id
    h.exchange = inner if inner is not None else CapturingInner()
    h.rules = FakeRules()
    h.margin_mode = 'isolated'
    h._leverage_cache = {}
    h.leverage_config = {'default': 10}
    h.get_exchange_symbol = lambda s: s
    return h


class LeverageInner(CapturingInner):
    """set_leverage returns `reply`; read-back returns `readback` (None = raise)."""

    def __init__(self, reply=None, readback=None):
        super().__init__()
        self.reply = reply
        self.readback = readback
        self.set_calls = []

    def set_margin_mode(self, mode, symbol):
        pass

    def set_leverage(self, leverage, symbol):
        self.set_calls.append(leverage)
        return self.reply

    def market(self, symbol):
        return {'id': symbol.replace('/', '')}

    def fapiPrivateGetLeverage(self, params):
        if self.readback is None:
            raise RuntimeError('read-back unavailable')
        return {'leverage': self.readback}


class EntrySD:
    """FakeSD whose check_entry returns one prepared signal."""

    risk_percent = 1.0
    _last_bar = {}
    _cooldown = {}

    def __init__(self, sig):
        self.sig = sig

    def zones_for(self, df):
        return ['zone']

    def record_fill(self, key):
        pass

    def start_cooldown(self, *a):
        pass

    def check_entry(self, *a, **k):
        return dict(self.sig)


def entry_sig(side='LONG', entry=100.0, stop=95.0, tp=115.0):
    return {'side': side, 'entry_price': entry, 'stop_loss': stop,
            'take_profit': tp, 'risk': abs(entry - stop), 'reward': abs(tp - entry),
            'entry_atr': 1.0, 'zone_key': 'k', 'stopped_on_entry_bar': False,
            'reward': abs(tp - entry)}


class QuoteInner:
    """Public ticker source for the entry path (margin snapshot + prices)."""

    def fetch_ticker(self, symbol):
        return {'last': 100.0, 'close': 100.0}

    def fetch_open_orders(self, symbol=None):
        return []

    def fetch_my_trades(self, symbol, limit=20):
        return []


class RunExchange(FakeExchange):
    """FakeExchange plus everything the entry step touches."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.exchange = QuoteInner()
        self.lev = 10.0

    def _calculate_dynamic_leverage(self, atr_pct):
        return self.lev

    def setup_futures_symbol(self, pair, atr_pct=None):
        return True

    def get_margin_snapshot(self):
        return {'wallet': 1000.0, 'available': 1000.0,
                'position_margin': 0.0, 'order_margin': 0.0}

    def place_limit_entry(self, pair, side, amount, price, **kw):
        self.calls.append(('entry', pair, side, amount, price))
        return {'id': 'E9'}


def run_entries(ex, db, sig, **kw):
    df = pd.DataFrame({'close': [100.0]})
    market = {'UB/USDT': {'df': df}}
    return sd_mod.run_live(EntrySD(sig), 1, db, market, ex, 1000.0,
                           notifier=None, can_enter=True,
                           strategy_name='supply_demand', **kw)


class PendingRow:
    """create_pending stand-in with the fields the promote path reads."""

    def __init__(self, tid, pair, side, amount, entry, stop, tp):
        self.id, self.pair, self.side = tid, pair, side
        self.amount, self.entry_price = amount, entry
        self.stop_loss, self.take_profit = stop, tp
        self.zone_key = None


# ------------------------------------------------------------- 1. workingType

class WorkingTypeTests(unittest.TestCase):

    def test_stop_pins_last_price_trigger(self):
        inner = CapturingInner()
        h = bare_handler(inner=inner)
        h.place_stop_loss_order('UB/USDT', 'LONG', 10.0, 0.95)
        p = inner.orders[0]['params']
        self.assertEqual(p.get('workingType'), 'CONTRACT_PRICE')
        self.assertTrue(p.get('reduceOnly'))

    def test_tp_pins_last_price_trigger(self):
        inner = CapturingInner()
        h = bare_handler(inner=inner)
        h.place_take_profit_order('UB/USDT', 'LONG', 10.0, 1.15)
        self.assertEqual(inner.orders[0]['params'].get('workingType'), 'CONTRACT_PRICE')


# ------------------------------------------------------- 2. leverage verify

class LeverageVerifyTests(unittest.TestCase):

    def test_reply_confirms_ok(self):
        inner = LeverageInner(reply={'leverage': 10})
        h = bare_handler(inner=inner)
        self.assertTrue(h.setup_futures_symbol('UB/USDT', None))

    def test_reply_mismatch_fails_closed(self):
        inner = LeverageInner(reply={'leverage': 20})
        h = bare_handler(inner=inner)
        self.assertFalse(h.setup_futures_symbol('UB/USDT', None))
        self.assertNotIn('UB/USDT', h._leverage_cache)

    def test_readback_catches_mismatch(self):
        inner = LeverageInner(reply=None, readback=20)
        h = bare_handler(inner=inner)
        self.assertFalse(h.setup_futures_symbol('UB/USDT', None))

    def test_readback_confirms_ok(self):
        inner = LeverageInner(reply=None, readback=10)
        h = bare_handler(inner=inner)
        self.assertTrue(h.setup_futures_symbol('UB/USDT', None))

    def test_unreadable_reply_does_not_block(self):
        inner = LeverageInner(reply=None, readback=None)
        h = bare_handler(inner=inner)
        self.assertTrue(h.setup_futures_symbol('UB/USDT', None))


# ---------------------------------------------- 3+4. liq buffer & side cap

class LiqBufferTests(unittest.TestCase):

    def test_far_stop_inside_liq_buffer_is_held(self):
        # 10x, mmr 0.5% -> liq ~9.5% away; a 12% stop is past the 80% line.
        ex = RunExchange()
        db = FakeDB()
        res = run_entries(ex, db, entry_sig(side='LONG', stop=88.0))
        self.assertEqual(db.called('create_pending'), [])
        self.assertTrue(any(r[0] == 'create_shadow_signal' and
                            (r[1][0].get('discard_reason') if r[1] else None) is not None
                            for r in db.calls) or res['errors'],
                        'a shadow or an error must record the hold')
        self.assertTrue(any('LIQ_TOO_CLOSE' in str(c) for c in db.calls))

    def test_near_stop_passes_and_places(self):
        # 5% stop is comfortably inside the 7.6% buffered liq distance.
        ex = RunExchange()
        db = FakeDB()
        run_entries(ex, db, entry_sig(side='LONG', stop=95.0))
        pend = db.called('create_pending')
        self.assertEqual(len(pend), 1, 'a safe stop must place the entry')


class SameSideCapTests(unittest.TestCase):

    def _two_shorts(self):
        a = trade(id=1, side='SHORT', pair='A/USDT')
        b = trade(id=2, side='SHORT', pair='B/USDT')
        return [a, b]

    def test_third_short_is_capped(self):
        ex = RunExchange()
        db = FakeDB(open_trades=self._two_shorts())
        run_entries(ex, db, entry_sig(side='SHORT', entry=100.0, stop=105.0, tp=90.0))
        pend = db.called('create_pending')
        self.assertEqual(len(pend), 0, 'cap=2 on max_open=3 must hold a third SHORT')
        self.assertTrue(any('SAME_SIDE_CAP' in str(c) for c in db.calls))

    def test_opposite_side_still_admitted(self):
        ex = RunExchange()
        db = FakeDB(open_trades=self._two_shorts())
        run_entries(ex, db, entry_sig(side='LONG', stop=95.0))
        self.assertEqual(len(db.called('create_pending')), 1)

    def test_explicit_cap_zero_disables(self):
        ex = RunExchange()
        db = FakeDB(open_trades=self._two_shorts())
        run_entries(ex, db, entry_sig(side='SHORT', entry=100.0, stop=105.0, tp=90.0),
                    max_same_side_positions=0)
        self.assertEqual(len(db.called('create_pending')), 1)


# --------------------------------------------------- 5. losing streak hold

def runtime_with(streak_limit, pnls):
    rt = UserRuntime.__new__(UserRuntime)
    rt.user_id = 5
    rt.paper = False
    rt.credentialless = False
    rt.config = {'risk': {'losing_streak_limit': streak_limit}}
    rt.losing_streak_held = False
    db = types.SimpleNamespace(
        get_recent_real_close_pnls=lambda user_id, limit: list(pnls))
    return rt, db


class LosingStreakTests(unittest.TestCase):

    def test_all_losses_trip(self):
        rt, db = runtime_with(3, [-1.0, -2.0, -0.5])
        self.assertTrue(rt.losing_streak_reached(db))

    def test_a_win_breaks_it(self):
        rt, db = runtime_with(3, [-1.0, 0.5, -0.5])
        self.assertFalse(rt.losing_streak_reached(db))

    def test_zero_pnl_breaks_it(self):
        rt, db = runtime_with(2, [-1.0, 0.0])
        self.assertFalse(rt.losing_streak_reached(db))

    def test_short_history_does_not_trip(self):
        rt, db = runtime_with(3, [-1.0, -2.0])
        self.assertFalse(rt.losing_streak_reached(db))

    def test_limit_zero_is_off(self):
        rt, db = runtime_with(0, [-1.0, -2.0, -3.0])
        self.assertFalse(rt.losing_streak_reached(db))

    def test_absent_limit_is_off(self):
        rt = UserRuntime.__new__(UserRuntime)
        rt.user_id = 5
        rt.paper = False
        rt.credentialless = False
        rt.config = {'risk': {}}
        db = types.SimpleNamespace(
            get_recent_real_close_pnls=lambda user_id, limit: [-1.0] * 9)
        self.assertFalse(rt.losing_streak_reached(db))

    def test_paper_accounts_ignored(self):
        rt, db = runtime_with(3, [-1.0, -2.0, -0.5])
        rt.paper = True
        self.assertFalse(rt.losing_streak_reached(db))

    def test_bad_data_fails_open(self):
        rt, db = runtime_with(3, [-1.0, -2.0, -0.5])

        def boom(user_id, limit):
            raise RuntimeError('db down')
        db.get_recent_real_close_pnls = boom
        self.assertFalse(rt.losing_streak_reached(db))


if __name__ == '__main__':
    unittest.main()
