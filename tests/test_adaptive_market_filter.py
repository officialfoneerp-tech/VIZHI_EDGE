"""Adaptive's market filter: a setup is taken only while the market leader's
higher-timeframe trend is strong, and only in the leader's direction.

No exchange, no database: synthetic candles through the real strategy.
"""
import pandas as pd

from core import supply_demand as sd_mod
from core.adaptive_strategy import AdaptiveStrategy
from tests.test_paper_upgrades import PaperSD, paper_db, resting_sig

LEADER = 'BTC/USDT'


def candles(closes, start_ms=1729000000000, step_ms=3600000):
    ts = pd.to_datetime([start_ms + i * step_ms for i in range(len(closes))], unit='ms')
    return pd.DataFrame({'timestamp': ts, 'open': closes, 'high': [c + 0.5 for c in closes],
                         'low': [c - 0.5 for c in closes], 'close': closes, 'volume': [1.0] * len(closes)})


def trending(n=200, step=1.0):
    return candles([100.0 + i * step for i in range(n)])


def choppy(n=200):
    return candles([100.0 + (i % 2) for i in range(n)])


def leader_market(htf, df):
    return {LEADER: {'htf': htf, 'df': df}}


def strategy(**mf):
    return AdaptiveStrategy({'adaptive': {'market_filter': mf}} if mf else {})


def test_the_filter_is_on_by_default_with_the_tested_settings():
    s = AdaptiveStrategy({})
    assert (s.mf_enabled, s.mf_leader, s.mf_min_adx, s.mf_require_direction, s.mf_direction_bars) == \
        (True, 'BTC/USDT', 35.0, True, 168)


def test_a_strong_leader_trend_allows_only_its_own_direction():
    s = strategy()
    s.prepare_market(1, leader_market(trending(), trending(250)))        # leader rising hard
    assert s.market_allows(1, 'LONG') == (True, None)
    ok, why = s.market_allows(1, 'SHORT')
    assert ok is False and 'direction' in why
    s.prepare_market(1, leader_market(trending(step=-0.4), trending(250, step=-0.3)))   # leader falling hard
    assert s.market_allows(1, 'SHORT')[0] is True and s.market_allows(1, 'LONG')[0] is False


def test_a_weak_leader_trend_allows_nothing():
    s = strategy()
    s.prepare_market(1, leader_market(choppy(), trending(250)))
    for side in ('LONG', 'SHORT'):
        ok, why = s.market_allows(1, side)
        assert ok is False and 'too weak' in why


def test_direction_can_be_switched_off_separately():
    s = strategy(require_leader_direction=False)
    s.prepare_market(1, leader_market(trending(), trending(250)))
    assert s.market_allows(1, 'LONG')[0] and s.market_allows(1, 'SHORT')[0]


def test_no_reading_means_no_trade():
    """Fail closed: a filter that cannot see the market does not wave trades through."""
    s = strategy()
    assert s.market_allows(1, 'LONG')[0] is False                         # never prepared
    for market in ({}, {LEADER: {}}, {LEADER: {'htf': trending(10), 'df': trending(250)}},
                   {LEADER: {'htf': trending(), 'df': trending(100)}}, None):
        s.prepare_market(1, market)
        ok, why = s.market_allows(1, 'LONG')
        assert ok is False and why


def test_a_broken_frame_does_not_raise_and_does_not_allow():
    s = strategy()
    s.prepare_market(1, {LEADER: {'htf': 'not a frame', 'df': trending(250)}})
    assert s.market_allows(1, 'LONG')[0] is False


def test_switched_off_it_allows_everything_and_reads_nothing():
    s = strategy(enabled=False)
    s.prepare_market(1, None)
    assert s.market_allows(1, 'LONG') == (True, None) and s.market_allows(1, 'SHORT') == (True, None)
    assert s._market_state == {}


def test_each_account_is_judged_on_its_own_market():
    """A Gate account reads Gate's leader, a Binance account Binance's."""
    s = strategy()
    s.prepare_market(1, leader_market(trending(), trending(250)))
    s.prepare_market(2, leader_market(choppy(), trending(250)))
    assert s.market_allows(1, 'LONG')[0] is True
    assert s.market_allows(2, 'LONG')[0] is False


def test_check_entry_drops_a_setup_the_market_does_not_allow(monkeypatch):
    s = strategy()
    sig = {'side': 'LONG', 'entry_price': 100.0, 'stop_loss': 98.0, 'take_profit': 104.4}
    monkeypatch.setattr(s, '_check_entry', lambda *a, **k: dict(sig))
    s.prepare_market(1, leader_market(choppy(), trending(250)))
    assert s.check_entry(1, 'ETH/USDT', None) is None
    s.prepare_market(1, leader_market(trending(), trending(250)))
    assert s.check_entry(1, 'ETH/USDT', None) == sig
    monkeypatch.setattr(s, '_check_entry', lambda *a, **k: dict(sig, side='SHORT'))
    assert s.check_entry(1, 'ETH/USDT', None) is None                    # against the leader


def test_the_engine_hands_the_account_market_to_the_strategy_before_entries():
    seen = []

    class Recording(PaperSD):
        def prepare_market(self, user_id, market):
            seen.append((user_id, sorted(market)))

        def check_entry(self, *a, **k):
            assert seen, 'prepare_market must run before the first check_entry'
            return None

    market = {'UB/USDT': {'df': candles([100.0])}}
    sd_mod.run_paper(Recording(resting_sig()), 7, paper_db(), market, 1000.0, notifier=None,
                     strategy_name='adaptive', max_margin_usage_percent=50.0)
    assert seen == [(7, ['UB/USDT'])]


def test_a_strategy_without_the_hook_is_untouched():
    market = {'UB/USDT': {'df': candles([100.0])}}
    sd_mod.run_paper(PaperSD(resting_sig()), 7, paper_db(), market, 1000.0, notifier=None,
                     strategy_name='supply_demand_v2', max_margin_usage_percent=50.0)


def test_a_filter_rejection_is_counted_where_the_owner_can_see_it(monkeypatch):
    """A setup the leader filter turned away must leave a counter, not just a
    log line: otherwise "no trades for five days" cannot be told apart from
    "the strategy found nothing"."""
    s = strategy()
    sig = {'side': 'LONG', 'entry_price': 100.0, 'stop_loss': 98.0, 'take_profit': 104.4}
    monkeypatch.setattr(s, '_check_entry', lambda *a, **k: dict(sig))
    s.prepare_market(3, leader_market(choppy(), trending(250)))
    assert s.check_entry(3, 'ETH/USDT', None) is None
    assert s.stage_counts(3).get('market_filter') == 1
    # The allowed one is not counted as a refusal.
    s.prepare_market(3, leader_market(trending(), trending(250)))
    assert s.check_entry(3, 'ETH/USDT', None) == sig
    assert s.stage_counts(3) == {'market_filter': 1}


def test_missing_leader_data_blocks_entry_with_an_actionable_reason():
    s = strategy()
    s.prepare_market(4, {})                       # the leader never arrived
    ok, why = s.market_allows(4, 'LONG')
    assert not ok and 'unavailable' in (why or '')
    st = s.market_state(4)
    assert st.get('adx') is None and 'unavailable' in (st.get('why') or '')
