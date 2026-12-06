from types import SimpleNamespace

import pytest

from core.binance_demo import (DEMO_BASE, apply_demo_urls,
                               assert_demo_endpoints, guard_requests)


def _ex():
    return SimpleNamespace(urls={'api': {
        'fapiPublic': 'https://fapi.binance.com/fapi/v1',
        'fapiPrivate': 'https://fapi.binance.com/fapi/v1',
        'fapiPublicV2': 'https://fapi.binance.com/fapi/v2',
        'fapiPrivateV3': 'https://fapi.binance.com/fapi/v3',
        'public': 'https://api.binance.com/api/v3',
        'dapiPublic': 'https://dapi.binance.com/dapi/v1',
    }}, options={'enableDemoTrading': True})


def test_demo_urls_pin_every_futures_version():
    ex = apply_demo_urls(_ex())
    assert ex.urls['api']['fapiPublic'] == DEMO_BASE + '/fapi/v1'
    assert ex.urls['api']['fapiPrivateV3'] == DEMO_BASE + '/fapi/v3'
    assert ex.urls['api']['public'] == 'https://demo-api.binance.com/api/v3'
    assert ex.urls['api']['dapiPublic'] == 'https://demo-dapi.binance.com/dapi/v1'
    assert assert_demo_endpoints(ex)


def test_any_other_host_is_refused():
    with pytest.raises(ValueError):
        apply_demo_urls(SimpleNamespace(urls={}), 'https://fapi.binance.com')


def test_guard_blocks_a_non_demo_request():
    ex = _ex()
    called = []
    ex.request = lambda *a, **k: called.append(a)
    guard_requests(ex)
    with pytest.raises(RuntimeError):
        ex.request('balance', ['fapiPrivateV3'])
    assert not called
