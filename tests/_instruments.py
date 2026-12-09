"""Deterministic instrument metadata for tests (V14).

Production classifies an instrument from the venue's own market metadata
(`core.instrument_metadata`). Unit tests must never reach a venue, so they
inject this fixture instead. It is explicit per pair: a pair listed here as
spot IS spot for the test, and a settle suffix is not what makes a swap.
"""

SPOT_PAIRS = {'PAXG/USDT', 'BTC/USDT-SPOT'}


def lookup(exchange, pair):
    pair = str(pair)
    if pair in SPOT_PAIRS:
        return {'kind': 'spot', 'settle': None, 'symbol': pair,
                'id': pair.replace('/', ''), 'source': 'test-fixture'}
    return {'kind': 'swap', 'settle': 'USDT', 'symbol': pair,
            'id': pair.replace('/', '').replace(':USDT', ''),
            'source': 'test-fixture'}
