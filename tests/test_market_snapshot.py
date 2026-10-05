"""/api/ticker and /api/available_pairs read the pair universe the ENGINE
publishes (core.market_snapshot) instead of importing a PairManager that only
exists inside another process."""
import json

import pytest

from core.market_snapshot import (publish_pair_snapshot, read_pair_snapshot,
                                  META_KEY, TOP_KEYS)


class FakePairManager:
    """Shape of core.pair_manager.PairManager after refresh()."""
    def __init__(self, n, rejected=0, mode='auto'):
        self.mode = mode
        self._cache = [{'symbol': f'C{i:02d}/USDT', 'exchange_symbol': f'C{i:02d}/USDT:USDT',
                        'volume_24h': 1e9 - i, 'price': 100.0 + i, 'change_pct': i / 10,
                        'status': 'eligible'} for i in range(n)]
        self._rejection_log = [{'symbol': f'R{i}', 'reason': 'low volume'} for i in range(rejected)]

    def get_rejection_log(self):
        return self._rejection_log


@pytest.fixture
def clean_snapshot(env):
    env.db.set_meta_many({k: '' for k in [META_KEY] + TOP_KEYS})
    yield
    env.db.set_meta_many({k: '' for k in [META_KEY] + TOP_KEYS})


def test_round_trip_keeps_engine_order_and_counts(env, clean_snapshot):
    pm = FakePairManager(12, rejected=5)
    publish_pair_snapshot(env.db, pm, pm._cache)
    snap = read_pair_snapshot(env.db)
    assert snap['eligible'] == 12
    assert snap['scanned'] == 17
    assert [p['symbol'] for p in snap['top']] == [f'C{i:02d}/USDT' for i in range(10)]
    assert snap['top'][0] == {'symbol': 'C00/USDT', 'price': 100.0, 'change_pct': 0.0, 'volume_24h': 1e9}


def test_every_row_fits_bot_state_column(env, clean_snapshot):
    pm = FakePairManager(10, rejected=400)
    publish_pair_snapshot(env.db, pm, pm._cache)
    rows = env.db.get_meta_many([META_KEY] + TOP_KEYS)
    assert all(len(v) <= 255 for v in rows.values())


def test_shrinking_universe_clears_old_rows(env, clean_snapshot):
    big, small = FakePairManager(12), FakePairManager(3)
    publish_pair_snapshot(env.db, big, big._cache)
    publish_pair_snapshot(env.db, small, small._cache)
    assert len(read_pair_snapshot(env.db)['top']) == 3


def test_manual_mode_pairs_without_price_are_skipped(env, clean_snapshot):
    pm = FakePairManager(0, mode='manual')
    active = [{'symbol': 'BTC/USDT', 'status': 'manual'}]
    publish_pair_snapshot(env.db, pm, active)
    snap = read_pair_snapshot(env.db)
    assert snap['eligible'] == 1 and snap['scanned'] == 1 and snap['top'] == []


def test_publish_never_raises_into_the_trading_loop():
    class BrokenDB:
        def set_meta_many(self, items):
            raise RuntimeError('database down')
    pm = FakePairManager(3)
    publish_pair_snapshot(BrokenDB(), pm, pm._cache)   # must not raise


@pytest.mark.parametrize('pm, active', [
    (object(), None),                                             # not a PairManager at all
    (FakePairManager(2), [{'symbol': None, 'price': 'n/a'}, {'price': {}}, 'garbage', None]),
    (type('Boom', (), {'mode': 'auto', '_cache': [],
                       'get_rejection_log': lambda self: 1 / 0})(), []),
])
def test_publish_survives_malformed_engine_state(env, clean_snapshot, pm, active):
    publish_pair_snapshot(env.db, pm, active)                     # must not raise


def test_publish_does_not_touch_engine_state(env, clean_snapshot):
    import copy
    pm = FakePairManager(12, rejected=3)
    cache_before, rej_before = copy.deepcopy(pm._cache), copy.deepcopy(pm._rejection_log)
    active = pm._cache
    publish_pair_snapshot(env.db, pm, active)
    assert pm._cache == cache_before and pm._rejection_log == rej_before
    assert active is pm._cache                                    # same list, unmodified


def test_snapshot_stores_only_public_market_fields(env, clean_snapshot):
    """Nothing but symbol, price, 24h change and volume (plus counts and a
    timestamp) may be written — even if a pair dict carried more."""
    pm = FakePairManager(2)
    for p in pm._cache:
        p.update({'apiKey': 'SECRET-KEY-123', 'secret': 'SECRET-456', 'user_id': 7})
    state_before = env.db.get_bot_state()
    publish_pair_snapshot(env.db, pm, pm._cache)

    from sqlalchemy import text
    with env.db.engine.connect() as c:
        rows = dict(c.execute(text("SELECT key, value FROM bot_state WHERE key LIKE 'pairs_%'")).fetchall())
    assert set(rows) == {META_KEY, *TOP_KEYS}
    blob = json.dumps(rows)
    assert 'SECRET' not in blob and 'apiKey' not in blob and 'user_id' not in blob
    assert set(json.loads(rows[META_KEY])) == {'t', 'mode', 'eligible', 'scanned'}
    assert all(len(json.loads(v)) == 4 for k, v in rows.items() if k != META_KEY and v)
    assert env.db.get_bot_state() == state_before                # kill switch untouched


def test_ticker_serves_the_snapshot(env, clean_snapshot):
    client = env.app.test_client()
    resp = client.get('/api/ticker')
    assert resp.status_code == 200 and resp.get_json() == []

    pm = FakePairManager(4)
    publish_pair_snapshot(env.db, pm, pm._cache)
    resp = client.get('/api/ticker')
    data = resp.get_json()
    assert [d['symbol'] for d in data] == ['C00USDT', 'C01USDT', 'C02USDT', 'C03USDT']
    assert data[1] == {'symbol': 'C01USDT', 'lastPrice': '101.0', 'priceChangePercent': '0.1'}
    assert resp.headers['X-Snapshot-Time']


def test_available_pairs_serves_counts(env, clean_snapshot, client_for):
    alice = client_for(env.alice_id)
    assert alice.get('/api/available_pairs').status_code == 503

    pm = FakePairManager(12, rejected=5)
    publish_pair_snapshot(env.db, pm, pm._cache)
    data = alice.get('/api/available_pairs').get_json()
    assert data['total_markets'] == 17 and data['eligible'] == 12
    assert len(data['top_pairs']) == 10


def test_dashboard_never_imports_the_engine():
    import ast
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / 'dashboard' / 'app.py').read_text(encoding='utf-8')
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ImportFrom):
            assert node.module != 'main', f'line {node.lineno}'
        if isinstance(node, ast.Import):
            assert 'main' not in [a.name for a in node.names], f'line {node.lineno}'
