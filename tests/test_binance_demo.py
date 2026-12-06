from types import SimpleNamespace

import pytest

from core.binance_demo import DEMO_BASE, apply_demo_urls


def test_demo_urls_only_use_the_demo_host():
    ex = SimpleNamespace(urls={'api': {}})
    apply_demo_urls(ex)
    assert ex.urls['api']['fapiPublic'] == DEMO_BASE + '/fapi/v1'
    assert ex.urls['api']['fapiPrivateV2'] == DEMO_BASE + '/fapi/v2'


def test_any_other_host_is_refused():
    with pytest.raises(ValueError):
        apply_demo_urls(SimpleNamespace(urls={}), 'https://fapi.binance.com')
