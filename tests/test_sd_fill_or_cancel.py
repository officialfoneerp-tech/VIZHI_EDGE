"""Supply & Demand V1: entries fill when placed or are cancelled, and the
paper book takes them the same way (2026-11-21).

A 159-day replay of the live engine on 78 Gate.io pairs (Sri's limits: 3
open, 2 on one side, 2% risk) found the whole live loss in one place: a limit
placed after the signal bar that did NOT fill at once rested and filled later,
on price's second return to a zone it had already touched - 864 trades at
-0.20R each, against +0.03R for the entries that filled on placement. And the
paper book filled every signal at its level, a fill the live order (placed
after the bar) could not get, so paper read better than live.

Fake exchange / DB only - no network, no credentials, no orders.
"""
from datetime import datetime, timedelta, timezone

from core import supply_demand as sd_mod
from core.supply_demand import SupplyDemand
from test_entry_ttl import cancel_reason
from test_live_entry_safety import FakeDB, FakeExchange, market, run, signal, strategy
from test_paper_upgrades import PaperSD, market_df, paper_db, resting_sig


def foc_strategy(zones=True):
    s = strategy({}, zones=zones)
    s.entry_fill_or_cancel = True
    return s


def placed_then_settled(cancel_ok=True, gone_after_cancel=True, in_market=True, reply=('open', 0.0, None)):
    """Place one SD entry that rests (not filled on placement), then run the
    next cycle. The order is minutes old: far inside any TTL, its zone intact."""
    ex, db = FakeExchange(), FakeDB()
    ex.config = {'risk': {'max_resting_hours': 24}}
    run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
    row = next(iter(db.rows.values()))
    assert row.status == 'PENDING'
    row.entry_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
    ex.entries[row.entry_order_id] = [reply]

    def cancel(pair, order_id):
        ex.cancels.append(order_id)
        if cancel_ok and gone_after_cancel:
            ex.entries.pop(order_id, None)
        return cancel_ok

    ex.cancel_entry_order = cancel
    res = sd_mod.run_live(foc_strategy(), 1, db, market(['AAA/USDT'] if in_market else []), ex,
                          16.79, max_open=10, can_enter=False, strategy_name='supply_demand')
    return row, ex, res, db


class TestLiveFillOrCancel:
    def test_the_strategy_is_fill_or_cancel_by_default_and_config_can_turn_it_off(self):
        assert SupplyDemand({}).entry_fill_or_cancel is True
        assert SupplyDemand({'supply_demand': {'entry_fill_or_cancel': False}}).entry_fill_or_cancel is False

    def test_an_entry_not_filled_on_placement_is_cancelled_next_cycle(self):
        row, ex, res, db = placed_then_settled()
        assert row.status == 'CANCELLED'
        assert cancel_reason(db) == 'Not filled on placement'
        assert ex.cancels == ['E1'] and res['dropped'] == ['AAA/USDT']

    def test_it_is_cancelled_even_when_the_pair_has_no_candles_this_cycle(self):
        row, ex, _res, db = placed_then_settled(in_market=False)
        assert row.status == 'CANCELLED' and cancel_reason(db) == 'Not filled on placement'

    def test_a_failed_cancel_keeps_the_row_pending(self):
        row, ex, res, _db = placed_then_settled(cancel_ok=False)
        assert row.status == 'PENDING' and ex.cancels == ['E1']
        assert any('kept PENDING' in e for e in res['errors'])

    def test_an_unconfirmed_cancel_keeps_the_row_pending(self):
        row, _ex, res, _db = placed_then_settled(gone_after_cancel=False)
        assert row.status == 'PENDING'
        assert any('unconfirmed' in e for e in res['errors'])

    def test_an_order_that_filled_meanwhile_is_kept_not_cancelled(self):
        row, ex, _res, _db = placed_then_settled(reply=('closed', row_amount(), 1.0))
        assert row.status == 'OPEN' and ex.cancels == []

    def test_a_strategy_without_the_flag_still_lets_the_order_rest(self):
        ex, db = FakeExchange(), FakeDB()
        ex.config = {'risk': {'max_resting_hours': 24}}
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        row.entry_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
        ex.entries[row.entry_order_id] = [('open', 0.0, None)]
        sd_mod.run_live(strategy({}), 1, db, market(['AAA/USDT']), ex, 16.79,
                        max_open=10, can_enter=False, strategy_name='supply_demand')
        assert row.status == 'PENDING' and ex.cancels == []


def row_amount():
    """The size run() gives signal(1.0, 0.975): 2% of 16.79 over 0.025."""
    return 16.79 * 0.02 / 0.025


def foc_paper(sig, low, high, close):
    sd = PaperSD(sig)
    sd.entry_fill_or_cancel = True
    db = paper_db()
    m = {'UB/USDT': {'df': market_df([low], [high], [close])}}
    sd_mod.run_paper(sd, 1, db, m, 1000.0, notifier=None, strategy_name='supply_demand',
                     max_margin_usage_percent=50.0)
    return db._paper_rows


class TestPaperIsLive:
    def test_a_bar_that_closed_back_away_from_the_level_opens_nothing(self):
        # a LONG at 100: the bar dipped to 98.5 but closed at 100.4 - live, the
        # limit sent after the close would rest, and be cancelled
        assert foc_paper(resting_sig(entry=100.0, stop=98.0), 98.5, 101.0, 100.4) == []

    def test_a_bar_that_closed_through_the_level_opens_at_the_close(self):
        rows = foc_paper(resting_sig(entry=100.0, stop=98.0), 99.0, 100.5, 99.6)
        assert len(rows) == 1 and rows[0].entry_price == 99.6

    def test_the_size_is_the_one_live_sends_from_the_limit(self):
        # sized on |limit - stop| as live sizes it, not on the better fill:
        # the same size the earlier paper path gives the same signal and caps
        rows = foc_paper(resting_sig(entry=100.0, stop=98.0), 99.0, 100.5, 99.6)
        db = paper_db()
        sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=98.0)), 1, db,
                         {'UB/USDT': {'df': market_df([99.0], [100.5], [99.6])}}, 1000.0, notifier=None,
                         strategy_name='supply_demand', max_margin_usage_percent=50.0)
        assert rows[0].amount == db._paper_rows[0].amount

    def test_a_short_mirrors(self):
        sig = resting_sig(side='SHORT', entry=100.0, stop=102.0, tp=95.0)
        assert foc_paper(sig, 99.0, 101.0, 99.8) == []
        rows = foc_paper(sig, 99.5, 101.0, 100.3)
        assert len(rows) == 1 and rows[0].entry_price == 100.3

    def test_a_signal_whose_bar_ran_the_stop_is_never_taken(self):
        sig = dict(resting_sig(entry=100.0, stop=98.0), stopped_on_entry_bar=True)
        assert foc_paper(sig, 97.5, 100.5, 99.0) == []

    def test_without_the_flag_paper_keeps_its_earlier_fills(self):
        db = paper_db()
        m = {'UB/USDT': {'df': market_df([98.5], [101.5], [100.2])}}
        sd_mod.run_paper(PaperSD(resting_sig()), 1, db, m, 1000.0, notifier=None,
                         strategy_name='supply_demand_v2', max_margin_usage_percent=50.0)
        assert len(db._paper_rows) == 1 and db._paper_rows[0].entry_price == 100.0


def _three(side):
    """Three candidates of one side on three pairs."""
    from test_paper_upgrades import resting_sig as rs
    sigs = {}
    for k, pair in enumerate(('AA/USDT', 'BB/USDT', 'CC/USDT')):
        if side == 'SHORT':
            sigs[pair] = dict(rs(side='SHORT', entry=100.0, stop=102.0, tp=95.0 - k), zone_key=f'z{k}')
        else:
            sigs[pair] = dict(rs(entry=100.0, stop=98.0, tp=105.0 + k), zone_key=f'z{k}')
    return sigs


class _ManySD(PaperSD):
    def __init__(self, sigs):
        self.sigs = sigs

    def check_entry(self, uid, pair, df, htf_df=None, is_paper=False):
        return dict(self.sigs[pair]) if pair in self.sigs else None


def _paper_many(sigs, **kw):
    db = paper_db()
    m = {p: {'df': market_df([99.0], [100.6], [100.3])} for p in sigs}
    sd_mod.run_paper(_ManySD(sigs), 1, db, m, 1000.0, notifier=None, strategy_name='supply_demand_v2',
                     max_open=3, max_margin_usage_percent=90.0, honest_fills=False, **kw)
    return db._paper_rows


class TestPaperOneSideCap:
    """Live caps one side of the book at half the slots (at least 2); paper
    held three shorts where the live book could hold two."""

    def test_three_slots_hold_at_most_two_of_one_side(self):
        rows = _paper_many(_three('SHORT'))
        assert len(rows) == 2 and {r.side for r in rows} == {'SHORT'}

    def test_the_best_ranked_are_the_ones_taken(self):
        rows = _paper_many(_three('LONG'))
        assert sorted(r.pair for r in rows) == ['BB/USDT', 'CC/USDT']     # the higher reward/risk

    def test_a_setting_overrides_and_zero_turns_it_off(self):
        assert len(_paper_many(_three('SHORT'), max_same_side_positions=1)) == 1
        assert len(_paper_many(_three('SHORT'), max_same_side_positions=0)) == 3

    def test_the_rejection_has_a_sentence_for_subscribers(self):
        from dashboard.reasons import plain_reason
        assert plain_reason('SAME_SIDE_CAP (2)') == ('Skipped: enough trades in this direction are '
                                                     'already open (2) - the bot spreads risk across '
                                                     'longs and shorts.')
