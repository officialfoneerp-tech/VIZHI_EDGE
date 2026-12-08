"""Venue instrument metadata (S24-3 follow-up).

A pair string is not evidence of an instrument type: `ABC/USDT:USDT` may be a
spot alias, and a perp may be quoted without a settle suffix. Funding coverage
therefore asks the venue's own market metadata (keyless public `load_markets`),
never the spelling of the symbol.
"""
import ccxt

_CACHE = {}
_CCXT = {'binance': 'binanceusdm', 'binance-usdm': 'binanceusdm',
         'binanceusdm': 'binanceusdm', 'gate': 'gateio', 'gateio': 'gateio',
         'gate-usdt': 'gateio'}


def market_for(exchange_id, pair):
    """{'kind','settle','symbol','id'} or {'error'} — never guessed."""
    venue = _CCXT.get(str(exchange_id or 'binance').lower())
    if not venue:
        return {'error': f'unknown venue {exchange_id}'}
    try:
        ex = _CACHE.get(venue)
        if ex is None:
            ex = getattr(ccxt, venue)({'enableRateLimit': True})
            ex.load_markets()
            _CACHE[venue] = ex
        symbol = str(pair)
        market = ex.markets.get(symbol)
        if market is None:
            # ccxt keys some futures as BASE/QUOTE:SETTLE; try the id too.
            market = next((m for m in ex.markets.values()
                           if m.get('id') == symbol.replace('/', '')
                           or m.get('symbol') == symbol), None)
        if market is None:
            return {'error': f'{symbol} not listed on {venue}'}
        kind = ('spot' if market.get('spot') else
                'swap' if market.get('swap') else
                'future' if market.get('future') else 'unknown')
        return {'kind': kind, 'settle': market.get('settle'),
                'symbol': market.get('symbol'), 'id': market.get('id')}
    except Exception as e:
        return {'error': f'{type(e).__name__}: {e}'}
