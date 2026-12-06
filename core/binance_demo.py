"""Binance Futures Demo endpoint enforcement.

Demo credentials live in ~/.config/vizhi-edge/binance-demo.env and are never
loaded into the production process. `enable_demo_trading(True)` is the CCXT
4.5+ supported switch; `apply_demo_urls` then pins every fapi endpoint and the
request guard refuses any URL outside https://demo-fapi.binance.com.
"""
DEMO_BASE = 'https://demo-fapi.binance.com'
DEMO_SPOT_BASE = 'https://demo-api.binance.com'
DEMO_COIN_BASE = 'https://demo-dapi.binance.com'
_ALLOWED_PREFIXES = (DEMO_BASE + '/', DEMO_SPOT_BASE + '/', DEMO_COIN_BASE + '/')


def apply_demo_urls(exchange, base=DEMO_BASE):
    base = (base or DEMO_BASE).rstrip('/')
    if base != DEMO_BASE:
        raise ValueError('only the Binance Demo host is permitted')
    api = exchange.urls.setdefault('api', {})
    for key in list(api):
        if key.startswith('fapi'):
            suffix = '/fapi/v3' if key.endswith('V3') else (
                '/fapi/v2' if key.endswith('V2') else '/fapi/v1')
            api[key] = base + suffix
        elif key.startswith('dapi'):
            suffix = '/dapi/v2' if key.endswith('V2') else '/dapi/v1'
            api[key] = DEMO_COIN_BASE + suffix
        elif key in ('public', 'private'):
            api[key] = 'https://demo-api.binance.com/api/v3'
        elif key == 'v1':
            api[key] = 'https://demo-api.binance.com/api/v1'
    exchange.urls.setdefault('test', {})
    return exchange


def assert_demo_endpoints(exchange):
    api = exchange.urls.get('api', {})
    futures = [k for k in api if k.startswith('fapi')]
    if not futures:
        raise RuntimeError('no Binance futures endpoints configured')
    for key in futures:
        if not str(api[key]).startswith(DEMO_BASE + '/'):
            raise RuntimeError(f'{key} is not the Demo endpoint')
    if not exchange.options.get('enableDemoTrading'):
        raise RuntimeError('enable_demo_trading(True) was not applied')
    return True


def guard_requests(exchange):
    """Refuse any request that is not addressed to the Demo host."""
    original = exchange.request

    def guarded(path, api=None, method='GET', params=None, config=None):
        api = api or ['public']
        name = api[0] if isinstance(api, (list, tuple)) else api
        base = exchange.urls.get('api', {}).get(name) or ''
        absolute = str(path)
        if absolute.startswith('http'):
            if not absolute.startswith(_ALLOWED_PREFIXES):
                raise RuntimeError('blocked non-Demo request')
        elif not str(base).startswith(_ALLOWED_PREFIXES):
            raise RuntimeError(f'blocked non-Demo endpoint {name}')
        return original(path, api, method, params or {}, config or {})

    exchange.request = guarded
    return exchange
