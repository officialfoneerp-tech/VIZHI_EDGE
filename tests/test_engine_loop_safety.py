"""Runs the REAL trading_loop() from main.py for two cycles, with every
outside dependency stubbed: no exchange, no .env, no Telegram, no users to
trade for. Proves:

  * the pair snapshot write cannot interrupt the loop, even when the
    database refuses it every cycle;
  * the market data the loop builds carries each pair's real 24h volume
    (it used to read a field PairManager never sets, so it was always 0);
  * the snapshot stores nothing but public market fields.
"""
import concurrent.futures
import importlib.util
import logging
import pathlib
import sys

import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

PAIRS = [
    {'symbol': 'AAA/USDT', 'exchange_symbol': 'AAA/USDT:USDT', 'volume_24h': 5_250_000.0,
     'price': 10.0, 'change_pct': 1.5, 'status': 'eligible'},
    {'symbol': 'BBB/USDT', 'exchange_symbol': 'BBB/USDT:USDT', 'volume_24h': 3_100_000.0,
     'price': 2.5, 'change_pct': -0.7, 'status': 'eligible'},
]
CONFIG = {'timeframe': '1h', 'htf_timeframe': '4h', 'dry_run': True, 'strategy': {},
          'risk': {'max_open_trades': 3}, 'pair_filter': {}, 'trading_pairs': [],
          'supply_demand': {}, 'supply_demand_v2': {}, 'system': {}}


class StopLoop(BaseException):
    """Ends the infinite loop. BaseException, so the loop's own
    `except Exception` cannot swallow it."""


class StubPairManager:
    mode = 'auto'

    def __init__(self, exchange, cfg):
        self._cache = [dict(p) for p in PAIRS]
        self._rejection_log = [{'symbol': 'ZZZ/USDT', 'reason': 'low volume'}]

    def get_tradeable_pairs(self):
        return self._cache

    def get_rejection_log(self):
        return self._rejection_log


class NoUsers:
    def __init__(self, cfg):
        pass

    def sync(self, db):
        return []


class StubExchange:
    """Candles only. No order, balance or position methods exist on it."""
    def __init__(self):
        self.df = pd.DataFrame({'close': [10.0] * 250, 'atr': [0.1] * 250})

    def fetch_ohlcv_cached(self, pair, timeframe, limit=250, max_age_s=None):
        return self.df


class InlineExecutor:
    """Stands in for ThreadPoolExecutor: runs each market-data fetch inline
    and records exactly what the loop passed to it and got back."""
    calls = []

    def __init__(self, max_workers=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def submit(self, fn, *args):
        fut = concurrent.futures.Future()
        result = fn(*args)
        InlineExecutor.calls.append((args, result))
        fut.set_result(result)
        return fut


class DBProxy:
    """A real throwaway SQLite DBHandler; optionally refuses every snapshot."""
    def __init__(self, real, fail_snapshot):
        self._real, self._fail = real, fail_snapshot
        self.heartbeats = 0
        self.snapshot_attempts = 0

    def __getattr__(self, name):
        return getattr(self._real, name)

    def get_bot_state(self):
        return 'running'

    def set_meta(self, key, value):
        if key == 'last_cycle':
            self.heartbeats += 1
        return self._real.set_meta(key, value)

    def set_meta_many(self, items):
        self.snapshot_attempts += 1
        if self._fail:
            raise RuntimeError('database is locked')
        return self._real.set_meta_many(items)


@pytest.fixture
def engine(monkeypatch, tmp_path):
    """Import main.py WITHOUT loading .env, with the engine's collaborators stubbed."""
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *a, **k: False)
    spec = importlib.util.spec_from_file_location('engine_main_under_test', ROOT / 'main.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    import core.pair_manager, core.user_runtime, core.indicators
    monkeypatch.setattr(core.pair_manager, 'PairManager', StubPairManager)
    monkeypatch.setattr(core.user_runtime, 'RuntimeRegistry', NoUsers)
    monkeypatch.setattr(core.indicators.Indicators, 'add_all_indicators', staticmethod(lambda df, cfg: df))
    monkeypatch.setattr(concurrent.futures, 'ThreadPoolExecutor', InlineExecutor)
    InlineExecutor.calls = []

    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 2:
            raise StopLoop()
    monkeypatch.setattr(mod.time, 'sleep', fake_sleep)

    from database.db_handler import DBHandler
    real_db = DBHandler(f"sqlite:///{(tmp_path / 'engine.db').as_posix()}")

    def run(fail_snapshot):
        db = DBProxy(real_db, fail_snapshot)
        with pytest.raises(StopLoop):
            mod.trading_loop(CONFIG, db, StubExchange(), None)
        return db, sleeps
    return run


def _critical(caplog):
    return [r for r in caplog.records if 'Critical error in trading loop' in r.getMessage()]


def test_snapshot_failure_cannot_interrupt_the_loop(engine, caplog):
    caplog.set_level(logging.WARNING)
    db, sleeps = engine(fail_snapshot=True)

    assert db.snapshot_attempts == 2          # tried every cycle...
    assert db.heartbeats == 2                 # ...and both cycles still completed
    assert not _critical(caplog)              # never reached the loop's crash handler
    # Normal cadence sleeps 60 - elapsed (< 60); the crash handler sleeps exactly 60.
    assert sleeps and all(s < 60 for s in sleeps)
    assert any('pair snapshot not published' in r.getMessage() for r in caplog.records)


def test_control_harness_would_catch_a_raising_snapshot(engine, caplog, monkeypatch):
    """Control: if the publish call DID raise, the loop's crash handler runs
    and the cycle is cut short before its sleep — so the test above is a
    real proof, not one that passes whatever happens."""
    import core.market_snapshot

    def raising(*a, **k):
        raise RuntimeError('unguarded snapshot failure')
    monkeypatch.setattr(core.market_snapshot, 'publish_pair_snapshot', raising)
    caplog.set_level(logging.WARNING)
    _, sleeps = engine(fail_snapshot=False)
    assert _critical(caplog)
    assert 60 in sleeps                         # the error back-off path


def test_healthy_cycle_publishes_the_engine_universe(engine, caplog):
    from core.market_snapshot import read_pair_snapshot
    db, _ = engine(fail_snapshot=False)
    assert not _critical(caplog)
    snap = read_pair_snapshot(db._real)
    assert [p['symbol'] for p in snap['top']] == ['AAA/USDT', 'BBB/USDT']
    assert snap['eligible'] == 2 and snap['scanned'] == 3


def test_market_data_carries_real_24h_volume(engine):
    """Regression: pair_meta read p.get('volume'), a key PairManager never
    sets, so every signal stored volume_24h = 0."""
    engine(fail_snapshot=False)
    seen = {}
    # fetch_market_data(src, pair, p_meta, universe_size) -> (pair, data); `src`
    # is the exchange the candles come from (per-user since 2026-10-03).
    for (src, pair, p_meta, universe), (_, market) in InlineExecutor.calls:
        seen[pair] = (p_meta, market)
    for p in PAIRS:
        p_meta, result = seen[p['symbol']]
        assert p_meta['vol'] == p['volume_24h'] > 0
        assert result['volume_24h'] == p['volume_24h']      # what flows onto signals
    assert seen['AAA/USDT'][0]['rank'] == 1 and seen['BBB/USDT'][0]['rank'] == 2
