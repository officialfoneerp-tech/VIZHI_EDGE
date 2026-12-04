import pandas as pd

from core.supply_demand_rejection import SupplyDemandRejection


def _df(o, h, l, c):
    return pd.DataFrame([{'open': o, 'high': h, 'low': l, 'close': c}])


def _sig(side, zlo, zhi):
    return {'side': side, 'zone_low': zlo, 'zone_high': zhi}


def test_long_rejection_requires_tap_close_back_and_upper_wick():
    s = _sig('LONG', 100.0, 104.0)
    ok, entry, _ = SupplyDemandRejection.rejection_geometry(
        s, _df(104.5, 106.0, 101.0, 105.5))
    assert ok and entry == 105.5


def test_long_tap_without_close_back_is_rejected():
    s = _sig('LONG', 100.0, 104.0)
    ok, _, _ = SupplyDemandRejection.rejection_geometry(
        s, _df(104.5, 105.0, 101.0, 103.0))
    assert not ok


def test_short_rejection_requires_tap_close_back_and_lower_wick():
    s = _sig('SHORT', 100.0, 104.0)
    ok, entry, _ = SupplyDemandRejection.rejection_geometry(
        s, _df(99.5, 103.0, 98.0, 98.5))
    assert ok and entry == 98.5


def test_short_tap_without_close_back_is_rejected():
    s = _sig('SHORT', 100.0, 104.0)
    ok, _, _ = SupplyDemandRejection.rejection_geometry(
        s, _df(99.0, 103.0, 98.5, 101.0))
    assert not ok


def test_zero_range_bar_is_rejected():
    ok, _, _ = SupplyDemandRejection.rejection_geometry(
        _sig('LONG', 100, 104), _df(105, 105, 105, 105))
    assert not ok
