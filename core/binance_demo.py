"""Binance Futures Demo endpoint mapping.

Demo credentials live in ~/.config/vizhi-edge/binance-demo.env and are never
loaded into the production process. This helper only rewrites ccxt's Binance
futures API URLs when a caller explicitly asks for the demo host.
"""
DEMO_BASE = 'https://demo-fapi.binance.com'
_ALLOWED = {DEMO_BASE}


def apply_demo_urls(exchange, base=DEMO_BASE):
    base = (base or DEMO_BASE).rstrip('/')
    if base not in _ALLOWED:
        raise ValueError('only the Binance Demo host is permitted')
    api = exchange.urls.setdefault('api', {})
    for key in ('fapiPublic', 'fapiPrivate', 'fapiPublicV2', 'fapiPrivateV2'):
        suffix = '/fapi/v2' if key.endswith('V2') else '/fapi/v1'
        api[key] = base + suffix
    # Public spot URLs are not used for futures demo; keep the live market
    # data path explicit rather than silently inheriting a sandbox value.
    exchange.urls.setdefault('test', {})
    return exchange
