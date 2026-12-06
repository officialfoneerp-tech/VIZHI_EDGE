import pandas as pd
import pytest

from core.market_intelligence import (AutoRouterShadow, ExposureLimits,
                                      PortfolioExposure,
                                      analyze_market, resolve_conflicts,
                                      score_signal, strategy_performance)


def frame(n=260, slope=0.2, adx_strong=True):
    rows = []
    p = 100.0
    for i in range(n):
        p += slope
        rows.append({'open': p - 0.2, 'high': p + 0.6, 'low': p - 0.6,
                     'close': p, 'volume': 1000 + i})
    return pd.DataFrame(rows)


def test_trend_regime_is_detected_from_closed_bars():
    intel = analyze_market('BTC/USDT', frame(), quote_volume=80_000_000)
    assert intel.regime == 'TREND_UP'
    assert intel.structure_bias == 'BULLISH'
    assert intel.liquidity_regime == 'HIGH'
    assert intel.as_dict()['bars'] == 260


def test_range_regime_is_detected_without_direction():
    df = pd.DataFrame([{'open': 100, 'high': 100.4, 'low': 99.6,
                        'close': 100 + (0.2 if i % 2 else -0.2),
                        'volume': 1000} for i in range(260)])
    intel = analyze_market('X', df)
    assert intel.regime in ('RANGE', 'TRANSITION')


def test_analyze_rejects_short_or_malformed_frames():
    with pytest.raises(ValueError):
        analyze_market('X', frame(10))
    df = frame(100).drop(columns=['high'])
    with pytest.raises(ValueError):
        analyze_market('X', df)


def test_signal_quality_rewards_trend_alignment():
    intel = analyze_market('BTC/USDT', frame(), quote_volume=80_000_000)
    good = score_signal({'side': 'LONG', 'entry_price': 100, 'stop_loss': 99,
                         'take_profit': 104, 'signal_score': 80}, intel)
    bad = score_signal({'side': 'SHORT', 'entry_price': 100, 'stop_loss': 101,
                        'take_profit': 96, 'signal_score': 80}, intel)
    assert good['quality_score'] > bad['quality_score']
    assert 'REGIME_NOT_ALIGNED' in bad['reasons']


def test_performance_marks_small_or_negative_samples():
    assert strategy_performance([1, 2])['status'] == 'INSUFFICIENT'
    p = strategy_performance([-1] * 25)
    assert p['status'] == 'DEGRADED' and p['expectancy'] == -1


def test_performance_marks_healthy_positive_sample():
    p = strategy_performance([1.0] * 20 + [-0.5] * 10)
    assert p['status'] == 'HEALTHY'
    assert p['pf'] > 1 and p['n'] == 30


def test_conflict_resolution_picks_one_side_per_pair():
    a = {'pair': 'BTC', 'side': 'LONG', 'strategy': 'a', 'quality_score': 80, 'rr': 2}
    b = {'pair': 'BTC', 'side': 'SHORT', 'strategy': 'b', 'quality_score': 90, 'rr': 3}
    out = resolve_conflicts([a, b])
    assert out['accepted_count'] == 1
    assert out['accepted'][0]['strategy'] == 'b'
    assert out['rejected'][0]['reject_reason'] == 'OPPOSITE_SIGNAL'


def test_same_side_cap_and_pair_cap():
    rows = [{'pair': 'A', 'side': 'LONG', 'strategy': 's', 'quality_score': 90, 'rr': 2},
            {'pair': 'B', 'side': 'LONG', 'strategy': 's', 'quality_score': 80, 'rr': 2},
            {'pair': 'C', 'side': 'LONG', 'strategy': 's', 'quality_score': 70, 'rr': 2}]
    out = resolve_conflicts(rows, max_same_side=2)
    assert out['accepted_count'] == 2
    assert out['rejected'][0]['reject_reason'] == 'SIDE_CAP'


def test_exposure_limits_margin_and_stop_risk():
    x = PortfolioExposure(ExposureLimits(max_total_margin_pct=10,
                                         max_total_stop_risk_pct=1),
                          equity=100, used_margin=9, open_stop_risk=0.9)
    ok, why = x.can_accept('LONG', 'BTC', margin=2, stop_risk=0.2)
    assert not ok and 'MARGIN_CAP' in why and 'STOP_RISK_CAP' in why


def test_auto_router_is_shadow_only_and_skips_degraded():
    r = AutoRouterShadow()
    cand = [{'pair': 'BTC', 'side': 'LONG', 'strategy': 'adaptive',
             'quality_score': 90, 'rr': 2, 'margin': 1, 'stop_risk': 0.1},
            {'pair': 'ETH', 'side': 'LONG', 'strategy': 'bad',
             'quality_score': 90, 'rr': 2, 'margin': 1, 'stop_risk': 0.1}]
    out = r.propose(cand, {'adaptive': {'status': 'HEALTHY'},
                           'bad': {'status': 'DEGRADED'}})
    assert out['shadow'] is True and out['executed'] is False and out['mode'] == 'shadow'
    assert [s['strategy'] for s in out['accepted']] == ['adaptive']
