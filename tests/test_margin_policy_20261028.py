"""Owner margin policy 2026-10-28: trade from a $10 wallet, all stops at once
lose <= 10 % of equity, 10x - the same rules for live and paper.

  * slots_within_total_risk caps open slots to total-risk / per-trade risk;
  * a signal too big for a margin cap is taken SMALLER (never larger), and
    rejected only when the smaller size would be under the exchange minimum;
  * run_paper applies the same per-trade + total caps and the same shrink.
"""
import unittest

import pandas as pd

from core import supply_demand as sd_mod
from core.supply_demand import fit_notional_to_margin, slots_within_total_risk
from tests.test_live_safety import FakeDB
from tests.test_paper_upgrades import PaperSD, market_df, paper_db, resting_sig
from tests.test_risk_guards import EntrySD, RunExchange, entry_sig


class TotalStopRiskSlots(unittest.TestCase):
    def test_slots(self):
        self.assertEqual(slots_within_total_risk(10, 3.0, 10.0), 3)    # 9 % at most
        self.assertEqual(slots_within_total_risk(10, 2.0, 10.0), 5)
        self.assertEqual(slots_within_total_risk(2, 3.0, 10.0), 2)     # never raises max_open
        self.assertEqual(slots_within_total_risk(10, 20.0, 10.0), 1)   # never below one
        self.assertEqual(slots_within_total_risk(10, 3.0, 0), 10)      # 0 = off
        self.assertEqual(slots_within_total_risk(10, 3.0, None), 10)


class FitToMargin(unittest.TestCase):
    def test_shrinks_to_cap(self):
        fit = fit_notional_to_margin(60.0, 10.0, 3.0, 5.0)              # $10 wallet, 30 % cap
        self.assertAlmostEqual(fit, 3.0 / 1.001 * 10.0, places=6)
        self.assertLess(fit, 60.0)

    def test_never_grows(self):
        self.assertEqual(fit_notional_to_margin(8.0, 10.0, 3.0, 5.0), 8.0)

    def test_under_minimum_is_none(self):
        self.assertIsNone(fit_notional_to_margin(60.0, 10.0, 0.3, 5.0))  # $1 wallet
        self.assertIsNone(fit_notional_to_margin(60.0, 10.0, 0.0, 5.0))


class TenDollarWallet(RunExchange):
    def get_margin_snapshot(self):
        return {'wallet': 10.0, 'available': 10.0, 'position_margin': 0.0, 'order_margin': 0.0}


def run_ten(sig, **kw):
    ex, db = TenDollarWallet(), FakeDB()
    market = {'UB/USDT': {'df': pd.DataFrame({'close': [100.0]})}}
    sd = EntrySD(sig)
    sd.risk_percent = 3.0
    res = sd_mod.run_live(sd, 1, db, market, ex, 10.0, notifier=None, can_enter=True,
                          strategy_name='supply_demand', max_margin_utilization_pct=80.0,
                          max_margin_per_trade_pct=30.0, margin_reserve_pct=5.0,
                          max_total_stop_risk_pct=10.0, **kw)
    return ex, db, res


class LiveTenDollarWallet(unittest.TestCase):
    def test_normal_stop_trades_at_full_risk(self):
        # 3 % of $10 = $0.30 risk, 1.2 % stop -> $25 notional, $2.50 margin (< $3 cap)
        ex, db, _ = run_ten(entry_sig(side='LONG', entry=100.0, stop=98.8, tp=103.0))
        (pend,) = db.called('create_pending')
        self.assertAlmostEqual(pend[1][0]['amount'] * 100.0, 25.0, places=6)

    def test_tight_stop_is_taken_smaller_not_rejected(self):
        # 0.5 % stop would need $60 notional ($6 margin) - cut to the $3 per-trade cap
        ex, db, _ = run_ten(entry_sig(side='LONG', entry=100.0, stop=99.5, tp=101.5))
        (pend,) = db.called('create_pending')
        notional = pend[1][0]['amount'] * 100.0
        self.assertAlmostEqual(notional, 3.0 / 1.001 * 10.0, places=6)
        risk_dollars = pend[1][0]['amount'] * 0.5
        self.assertLessEqual(risk_dollars, 0.30)                     # risk only goes down

    def test_too_small_wallet_still_rejected(self):
        class OneDollar(TenDollarWallet):
            def get_margin_snapshot(self):
                return {'wallet': 1.0, 'available': 1.0, 'position_margin': 0.0, 'order_margin': 0.0}
        db = FakeDB()
        sd = EntrySD(entry_sig(side='LONG', entry=100.0, stop=99.5, tp=101.5))
        sd.risk_percent = 30.0          # big enough to clear $5 before the margin step
        sd_mod.run_live(sd, 1, db, {'UB/USDT': {'df': pd.DataFrame({'close': [100.0]})}}, OneDollar(), 1.0,
                        notifier=None, can_enter=True, strategy_name='supply_demand',
                        max_margin_utilization_pct=80.0, max_margin_per_trade_pct=30.0,
                        margin_reserve_pct=5.0)
        self.assertEqual(db.called('create_pending'), [])


class PaperParity(unittest.TestCase):
    def _run(self, sig, equity=10.0):
        db = paper_db()
        m = {'UB/USDT': {'df': market_df([99.0], [101.0], [100.0])}}
        sd = PaperSD(sig)
        sd.risk_percent = 3.0
        sd_mod.run_paper(sd, 1, db, m, equity, notifier=None, strategy_name='supply_demand_v2',
                         max_margin_usage_percent=80.0, max_margin_per_trade_pct=30.0,
                         max_total_stop_risk_pct=10.0, margin_leverage=10.0, honest_fills=False)
        return db

    def test_paper_shrinks_like_live(self):
        db = self._run(resting_sig(entry=100.0, stop=99.5, tp=101.5))
        (row,) = db._paper_rows
        self.assertAlmostEqual(row.amount * 100.0, 3.0 / 1.001 * 10.0, places=6)

    def test_paper_normal_stop_full_risk(self):
        db = self._run(resting_sig(entry=100.0, stop=98.8, tp=103.0))
        (row,) = db._paper_rows
        self.assertAlmostEqual(row.amount * 100.0, 25.0, places=6)


if __name__ == '__main__':
    unittest.main()
