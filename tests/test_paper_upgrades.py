"""Paper-book upgrades (2026-10-28) — offline tests.

1. Honest paper fills: run_paper only takes a candidate when the last closed
   bar traded THROUGH the entry level; candidates still resting are skipped.
2. Break-even stop: manage_paper moves the stop to entry once price reached
   breakeven_at_r since entry; 0 disables; a trade that then hits the
   break-even stop books about zero instead of a full -1R.

Run: venv/bin/python -m pytest tests/test_paper_upgrades.py -q
"""
import types
import unittest

import pandas as pd

from core import supply_demand as sd_mod
from tests.test_live_safety import FakeDB, FakeRules


class PaperRules(FakeRules):
    pass


class PaperExchange:
    dry_run = False
    exchange_id = 'binance'
    market_type = 'futures'

    def __init__(self):
        self.rules = PaperRules()

    @staticmethod
    def normalize_symbol(s):
        return (s or '').split(':')[0]

    def get_margin_snapshot(self):
        return {'wallet': 1000.0, 'available': 1000.0,
                'position_margin': 0.0, 'order_margin': 0.0}

    def _calculate_dynamic_leverage(self, atr_pct):
        return 10.0

    def place_limit_entry(self, *a, **k):
        return {'id': 'E1'}


class PaperSD:
    risk_percent = 2.0
    paper_start_equity = 100.0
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


def market_df(lows, highs, closes, atr=1.0):
    n = len(closes)
    ts = pd.to_datetime([1729000000000 + i * 3600000 for i in range(n)], unit='ms')
    return pd.DataFrame({'timestamp': ts, 'open': closes, 'high': highs,
                         'low': lows, 'close': closes, 'volume': [1.0] * n,
                         'atr': [atr] * n})


def resting_sig(side='LONG', entry=100.0, stop=98.0, tp=106.0):
    return {'side': side, 'entry_price': entry, 'stop_loss': stop,
            'take_profit': tp, 'risk': abs(entry - stop),
            'reward': abs(tp - entry), 'entry_atr': 1.0, 'zone_key': 'k',
            'zone': 'Demand 99.0-100.0', 'stopped_on_entry_bar': False}


def paper_db():
    db = FakeDB()
    db._paper_rows = []

    def log_trade(data):
        row = types.SimpleNamespace(
            id=700 + len(db._paper_rows), pair=data['pair'], side=data['side'],
            amount=data['amount'], entry_price=data['entry_price'],
            stop_loss=data['stop_loss'], take_profit=data['take_profit'],
            original_stop_loss=data['stop_loss'], is_paper=True,
            entry_time=None, strategy=data.get('strategy'), zone_key=None,
            exit_reason=None, pnl=None)
        db._paper_rows.append(row)
        return {'id': row.id}

    db.log_trade = log_trade

    def get_open_trades(user_id=None, include_paper=False):
        return [r for r in db._paper_rows if r.pnl is None]

    db.get_open_trades = get_open_trades
    return db


def run_paper_once(db, sig, **kw):
    m = {'UB/USDT': {'df': market_df([99.0], [101.0], [100.0])}}
    k = {'max_margin_usage_percent': 50.0}
    k.update(kw)
    return sd_mod.run_paper(PaperSD(sig), 1, db, m, 1000.0, notifier=None,
                            strategy_name='supply_demand_v2', **k)


class TestHonestFills(unittest.TestCase):

    def test_resting_candidate_is_skipped(self):
        db = paper_db()
        run_paper_once(db, resting_sig(entry=99.0, stop=98.0))
        self.assertEqual(len(db._paper_rows), 0)

    def test_traded_through_opens(self):
        db = paper_db()
        m = {'UB/USDT': {'df': market_df([98.5], [101.5], [100.2])}}
        sd_mod.run_paper(PaperSD(resting_sig()), 1, db, m, 1000.0, notifier=None,
                         strategy_name='supply_demand_v2',
                         max_margin_usage_percent=50.0)
        self.assertEqual(len(db._paper_rows), 1)

    def test_gate_disabled_opens_immediately(self):
        db = paper_db()
        run_paper_once(db, resting_sig(entry=100.0, stop=98.0), honest_fills=False)
        self.assertEqual(len(db._paper_rows), 1)


def be_db():
    db = paper_db()
    db._paper_rows.append(types.SimpleNamespace(
        id=900, pair='UB/USDT', side='LONG', amount=10.0,
        entry_price=100.0, stop_loss=98.0, original_stop_loss=98.0,
        take_profit=110.0, is_paper=True, entry_time=None,
        strategy='supply_demand_v2', zone_key=None, pnl=None))
    return db, db._paper_rows[0]


def be_market(highs, lows):
    n = len(highs)
    ts = pd.to_datetime([1729003600000 + i * 3600000 for i in range(n)], unit='ms')
    return {'UB/USDT': {'df': pd.DataFrame({
        'timestamp': ts, 'open': [100.5] * n, 'high': highs, 'low': lows,
        'close': [100.5] * n, 'volume': [1.0] * n, 'atr': [1.0] * n})}}


class TestBreakEven(unittest.TestCase):

    def test_stop_moves_to_entry_at_1r(self):
        db, t = be_db()
        sd_mod.manage_paper(PaperSD(resting_sig()), 1, db,
                            be_market([103.0], [100.5]),
                            strategy_name='supply_demand_v2', breakeven_at_r=1.0)
        self.assertEqual(t.stop_loss, 100.0)

    def test_no_move_below_threshold(self):
        db, t = be_db()
        sd_mod.manage_paper(PaperSD(resting_sig()), 1, db,
                            be_market([101.0], [100.5]),
                            strategy_name='supply_demand_v2', breakeven_at_r=1.0)
        self.assertEqual(t.stop_loss, 98.0)

    def test_breakeven_hit_books_zero_not_loss(self):
        db, t = be_db()
        mp = lambda highs, lows: sd_mod.manage_paper(
            PaperSD(resting_sig()), 1, db, be_market(highs, lows),
            strategy_name='supply_demand_v2', breakeven_at_r=1.0)
        r1 = mp([103.0], [100.5])   # pass 1: 1.5R reached -> stop moves to entry
        r2 = mp([100.5], [99.9])    # pass 2: the break-even stop prints
        self.assertFalse(r1, 'nothing may close in the break-even pass')
        self.assertEqual(len(r2), 1, 'the protected stop closes the trade')
        self.assertEqual(r2[0][1], 'Stop Loss')
        # gross is zero (exit AT entry); only the round-trip fees remain
        # (1.0 USDT here) instead of the full -20 USDT (-1R = -2 risk x 10).
        self.assertGreater(r2[0][2], -2.0, 'fees only, not a full -1R loss')
        self.assertLess(r2[0][2], 0.0)

    def test_disabled_keeps_original_stop(self):
        db, t = be_db()
        sd_mod.manage_paper(PaperSD(resting_sig()), 1, db,
                            be_market([103.0], [100.5]),
                            strategy_name='supply_demand_v2', breakeven_at_r=0)
        self.assertEqual(t.stop_loss, 98.0)


if __name__ == '__main__':
    unittest.main()
