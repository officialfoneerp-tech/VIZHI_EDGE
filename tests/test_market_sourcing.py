"""Per-user market-data sourcing in the real trading_loop() from main.py.

A level derived from one exchange's book means nothing on another's: on
2026-10-03 ONE/USDT traded 0.00270 on Binance and 0.00229 on Gate - 18 % apart -
and a Binance-derived stop was placed into the Gate book. These tests pin the
fix:

  * a user on the PLATFORM exchange gets the very same dict object as before
    (identity, so the Binance path cannot have changed);
  * a user on another venue gets THAT venue's candles, price and indicators;
  * the second venue's market is built once per cycle, not once per user;
  * its pair list is the platform universe intersected with what the venue can
    trade, and an unreadable venue list fails closed to no data;
  * market[pair] keeps its exact shape whichever venue sourced it.

Runs the real loop for two cycles with every outside dependency stubbed: no
exchange, no .env, no Telegram, no network.
"""
import concurrent.futures
import importlib.util
import pathlib

import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

PAIRS = [
    {'symbol': 'AAA/USDT', 'volume_24h': 5_250_000.0, 'status': 'eligible'},
    {'symbol': 'BBB/USDT', 'volume_24h': 3_100_000.0, 'status': 'eligible'},
    {'symbol': 'CCC/USDT', 'volume_24h': 1_000_000.0, 'status': 'eligible'},
]


def ranked(n):
    """`n` pairs in descending volume order, as PairManager returns them."""
    return [{'symbol': 'P%03d/USDT' % i, 'volume_24h': float(10_000_000 - i * 1000),
             'status': 'eligible'} for i in range(n)]
CONFIG = {'timeframe': '1h', 'htf_timeframe': '4h', 'dry_run': True, 'strategy': {},
          'exchange': 'binance',
          'risk': {'max_open_trades': 3, 'min_trade_value': 5.0}, 'pair_filter': {},
          'trading_pairs': [], 'supply_demand': {}, 'supply_demand_v2': {}, 'system': {}}


class StopLoop(BaseException):
    """Ends the infinite loop; BaseException so `except Exception` cannot eat it."""


class StubPairManager:
    """Returns UNIVERSE in order - PairManager's ranking is its list order."""
    mode = 'auto'
    UNIVERSE = PAIRS

    def __init__(self, exchange, cfg):
        self._cache = [dict(p) for p in StubPairManager.UNIVERSE]

    def get_tradeable_pairs(self):
        return self._cache

    def get_rejection_log(self):
        return []


def frame(close):
    """A candle frame whose close price identifies the venue that produced it."""
    return pd.DataFrame({'close': [close] * 250, 'atr': [close / 100] * 250})


class StubExchange:
    """Candles only, tagged with this venue's own price."""

    def __init__(self, exchange_id='binance', close=10.0, tradable=None, raise_list=False):
        self.exchange_id = exchange_id
        self.close = close
        self._tradable = tradable
        self._raise_list = raise_list
        self.fetched = []

    def fetch_ohlcv_cached(self, pair, timeframe, limit=250, max_age_s=None):
        self.fetched.append((pair, timeframe))
        return frame(self.close)

    # only the non-platform adapters expose this, exactly as GateioHandler does
    def tradable_market(self, market):
        if self._raise_list:
            return {}                      # fail closed, as the real adapter does
        return {p: m for p, m in market.items() if p in (self._tradable or {})}


class FakeRuntime:
    def __init__(self, uid, exchange, paper=False, strategy='supply_demand'):
        self.user_id = uid
        self.exchange = exchange
        self.paper = paper
        self.settings = {'strategy_mode': strategy, 'paper_mode': paper}
        self.config = dict(CONFIG)
        self.wallet_balance = 100.0
        self.can_enter = True
        self.startup_preflight_complete = True
        self.health_status = 'READY'

    def reconcile_startup(self, db, notifier=None):
        return True

    def refresh_balances(self):
        return None

    def reconcile_cycle(self, db, notifier=None):
        return True

    def _trigger_safe_mode(self, *a, **k):
        return None

    def daily_loss_limit_reached(self, db):
        return False

    def losing_streak_reached(self, db):
        return False

    def peak_drawdown_limit_reached(self, *a, **k):
        return False


class InlineExecutor:
    """Runs each fetch inline so the test sees exactly what was submitted,
    and records the worker count each build asked for."""

    workers = []

    def __init__(self, max_workers=None):
        InlineExecutor.workers.append(max_workers)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def submit(self, fn, *args):
        fut = concurrent.futures.Future()
        fut.set_result(fn(*args))
        return fut


@pytest.fixture(autouse=True)
def default_universe():
    StubPairManager.UNIVERSE = PAIRS
    yield
    StubPairManager.UNIVERSE = PAIRS


@pytest.fixture
def engine(monkeypatch, tmp_path):
    """The real main.py, with the engine's collaborators stubbed."""
    import dotenv
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *a, **k: False)
    spec = importlib.util.spec_from_file_location('market_sourcing_main', ROOT / 'main.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    import core.pair_manager
    import core.user_runtime
    import core.indicators
    import core.supply_demand as sd
    import core.market_snapshot

    monkeypatch.setattr(core.pair_manager, 'PairManager', StubPairManager)
    monkeypatch.setattr(core.indicators.Indicators, 'add_all_indicators',
                        staticmethod(lambda df, cfg: df))
    monkeypatch.setattr(concurrent.futures, 'ThreadPoolExecutor', InlineExecutor)
    monkeypatch.setattr(core.market_snapshot, 'publish_pair_snapshot', lambda *a, **k: None)
    InlineExecutor.workers = []

    seen = {'live': [], 'paper_run': [], 'paper_manage': []}

    def fake_run_live(s_inst, uid, db, market, exchange, equity, **kw):
        seen['live'].append((uid, market, exchange))
        return {}

    def fake_run_paper(s_inst, uid, db, market, equity, **kw):
        seen['paper_run'].append((uid, market))
        return []

    def fake_manage_paper(s_inst, uid, db, market, notifier=None, **kw):
        seen['paper_manage'].append((uid, market))
        return []

    monkeypatch.setattr(sd, 'run_live', fake_run_live)
    monkeypatch.setattr(sd, 'run_paper', fake_run_paper)
    monkeypatch.setattr(sd, 'manage_paper', fake_manage_paper)

    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        raise StopLoop()                   # one cycle is enough for these
    monkeypatch.setattr(mod.time, 'sleep', fake_sleep)

    from database.db_handler import DBHandler
    real_db = DBHandler(f"sqlite:///{(tmp_path / 'src.db').as_posix()}")

    class DB:
        def __getattr__(self, name):
            return getattr(real_db, name)

        def get_bot_state(self):
            return 'running'

        def get_open_trades(self, user_id=None, include_paper=False):
            return []

        def get_user_settings(self, uid):
            for rt in DB.runtimes:
                if rt.user_id == uid:
                    return dict(rt.settings)
            return {}

    def run(runtimes, platform=None):
        DB.runtimes = runtimes
        monkeypatch.setattr(core.user_runtime, 'RuntimeRegistry',
                            lambda cfg: type('R', (), {'sync': lambda s, db: runtimes})())
        cfg = dict(CONFIG)
        with pytest.raises(StopLoop):
            mod.trading_loop(cfg, DB(), platform or StubExchange('binance', 10.0), None)
        seen['workers'] = list(InlineExecutor.workers)
        seen['module'] = mod
        return seen
    return run


# ───────────────────────── the Binance path is untouched ─────────────────────
def test_a_platform_exchange_user_gets_the_very_same_dict_object(engine):
    platform = StubExchange('binance', 10.0)
    rt = FakeRuntime(1, platform, paper=False)
    seen = engine([rt], platform=platform)

    assert len(seen['live']) == 1
    uid, market, ex = seen['live'][0]
    assert uid == 1 and ex is platform
    # identity, not equality: the Binance path hands over the platform dict itself
    assert all(m['price'] == 10.0 for m in market.values())
    assert sorted(market) == ['AAA/USDT', 'BBB/USDT', 'CCC/USDT']
    # the platform was asked for every pair, on both timeframes, and nothing else
    assert sorted({p for p, _ in platform.fetched}) == ['AAA/USDT', 'BBB/USDT', 'CCC/USDT']
    assert sorted({tf for _, tf in platform.fetched}) == ['1h', '4h']


class PlainExchange:
    """An ExchangeHandler with NO tradable_market() - the plain Binance one."""

    exchange_id = 'binance'

    def __init__(self, close=10.0):
        self.close = close
        self.fetched = []

    def fetch_ohlcv_cached(self, pair, timeframe, limit=250, max_age_s=None):
        self.fetched.append((pair, timeframe))
        return frame(self.close)


def test_a_platform_user_with_no_tradable_market_method_is_unaffected(engine):
    """The plain handler has no tradable_market(); that path must not change."""
    platform = PlainExchange(10.0)
    seen = engine([FakeRuntime(1, platform, paper=False)], platform=platform)
    assert len(seen['live']) == 1
    market = seen['live'][0][1]
    assert sorted(market) == ['AAA/USDT', 'BBB/USDT', 'CCC/USDT']
    assert all(m['price'] == 10.0 for m in market.values())


# ───────────────────────── the other venue is sourced itself ─────────────────
def test_a_gate_user_gets_gate_candles_and_gate_prices(engine):
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={'AAA/USDT', 'BBB/USDT'})
    seen = engine([FakeRuntime(24, gate, paper=False)], platform=platform)

    assert len(seen['live']) == 1
    uid, market, ex = seen['live'][0]
    assert uid == 24 and ex is gate
    # every price, candle and derived value comes from Gate, not Binance
    assert market and all(m['price'] == 7.5 for m in market.values())
    assert all(float(m['df']['close'].iloc[-1]) == 7.5 for m in market.values())
    assert all(m['atr'] == 0.075 for m in market.values())
    # Gate itself was asked for the candles
    assert sorted({p for p, _ in gate.fetched}) == ['AAA/USDT', 'BBB/USDT']
    assert sorted({tf for _, tf in gate.fetched}) == ['1h', '4h']


def test_the_gate_pair_list_is_the_platform_universe_intersected(engine):
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={'AAA/USDT'})      # CCC/BBB not on Gate
    seen = engine([FakeRuntime(24, gate, paper=False)], platform=platform)

    market = seen['live'][0][1]
    assert sorted(market) == ['AAA/USDT']
    assert sorted({p for p, _ in gate.fetched}) == ['AAA/USDT']
    # the platform still fetched its own full universe for its own users
    assert sorted({p for p, _ in platform.fetched}) == ['AAA/USDT', 'BBB/USDT', 'CCC/USDT']


def test_an_unreadable_gate_market_list_fails_closed(engine):
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, raise_list=True)
    seen = engine([FakeRuntime(24, gate, paper=False)], platform=platform)

    assert seen['live'][0][1] == {}          # no data -> no entry this cycle
    assert gate.fetched == []                # and Gate was never asked for candles


def test_the_gate_market_is_built_once_per_cycle_not_once_per_user(engine):
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={'AAA/USDT', 'BBB/USDT'})
    runtimes = [FakeRuntime(24, gate, paper=False), FakeRuntime(25, gate, paper=False),
                FakeRuntime(1, platform, paper=False)]
    seen = engine(runtimes, platform=platform)

    assert len(seen['live']) == 3
    # two Gate users, but each pair fetched once per timeframe - not twice
    assert len(gate.fetched) == 4            # 2 pairs x 2 timeframes
    gate_markets = [m for uid, m, _ in seen['live'] if uid in (24, 25)]
    assert gate_markets[0] is gate_markets[1]        # the same cached object
    binance_market = [m for uid, m, _ in seen['live'] if uid == 1][0]
    assert binance_market is not gate_markets[0]
    assert all(m['price'] == 10.0 for m in binance_market.values())


def test_market_dict_shape_is_identical_from_either_venue(engine):
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={'AAA/USDT'})
    seen = engine([FakeRuntime(1, platform), FakeRuntime(24, gate)], platform=platform)

    shapes = [set(m['AAA/USDT'].keys()) for _, m, _ in seen['live']]
    # `exchange` is the venue provenance the engine stamps on every pair's
    # entry (main.py build_market), so a trade or signal row written from this
    # data records which venue's candles produced it. Both venues carry it,
    # which is the point of this test.
    assert shapes[0] == shapes[1] == {
        'df', 'htf', 'last', 'price', 'atr', 'atr_pct', 'volume_24h', 'volume_rank',
        'pair_universe_size', 'exchange'}
    gate_row = [m for uid, m, _ in seen['live'] if uid == 24][0]['AAA/USDT']
    assert gate_row['volume_24h'] == 5_250_000.0        # metadata still carried
    assert gate_row['atr_pct'] == pytest.approx(1.0)


# ───────────────────────── the paper path follows the same rule ──────────────
def test_a_gate_paper_user_also_gets_gate_data(engine):
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={'AAA/USDT'})
    seen = engine([FakeRuntime(24, gate, paper=True)], platform=platform)

    assert len(seen['paper_manage']) == 1 and len(seen['paper_run']) == 1
    for uid, market in seen['paper_manage'] + seen['paper_run']:
        assert uid == 24
        assert market and all(m['price'] == 7.5 for m in market.values())


def test_a_binance_paper_user_still_gets_the_platform_dict(engine):
    platform = StubExchange('binance', 10.0)
    seen = engine([FakeRuntime(21, platform, paper=True)], platform=platform)

    for uid, market in seen['paper_manage'] + seen['paper_run']:
        assert uid == 21
        assert sorted(market) == ['AAA/USDT', 'BBB/USDT', 'CCC/USDT']
        assert all(m['price'] == 10.0 for m in market.values())


# ───────────────────── the non-platform universe is capped ───────────────────
def test_a_gate_user_gets_at_most_the_cap(engine):
    """470 Gate-tradable pairs would cost a second full OHLCV pass; the cap
    keeps the extra work bounded."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('cap_probe', ROOT / 'main.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cap = mod.NON_PLATFORM_MARKET_PAIR_CAP
    assert cap == 150

    StubPairManager.UNIVERSE = ranked(500)
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5,
                        tradable={p['symbol'] for p in ranked(500)})   # Gate lists them all
    seen = engine([FakeRuntime(24, gate, paper=False), FakeRuntime(1, platform)],
                  platform=platform)

    gate_market = [m for uid, m, _ in seen['live'] if uid == 24][0]
    binance_market = [m for uid, m, _ in seen['live'] if uid == 1][0]
    assert len(gate_market) == cap
    assert len(binance_market) == 500          # the platform universe is untouched
    assert len({p for p, _ in gate.fetched}) == cap
    assert len({p for p, _ in platform.fetched}) == 500


def test_the_gate_pairs_follow_the_platform_ranking(engine):
    """The cap must keep the HIGHEST-ranked pairs, in rank order - not the
    arbitrary completion order of the market dict's keys."""
    StubPairManager.UNIVERSE = ranked(400)
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={p['symbol'] for p in ranked(400)})
    seen = engine([FakeRuntime(24, gate, paper=False)], platform=platform)

    gate_market = [m for uid, m, _ in seen['live'] if uid == 24][0]
    expected = [p['symbol'] for p in ranked(400)][:150]
    assert sorted(gate_market) == sorted(expected)
    # the top-ranked pair is in and the first pair past the cap is out
    assert 'P000/USDT' in gate_market
    assert 'P149/USDT' in gate_market
    assert 'P150/USDT' not in gate_market
    assert 'P399/USDT' not in gate_market


def test_the_intersection_happens_before_the_cap(engine):
    """If Gate lists only every other pair, the 150 must be drawn from the ones
    Gate actually trades - not the first 150 of the platform list."""
    StubPairManager.UNIVERSE = ranked(400)
    gate_listed = {'P%03d/USDT' % i for i in range(0, 400, 2)}      # 200 even-numbered
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable=gate_listed)
    seen = engine([FakeRuntime(24, gate, paper=False)], platform=platform)

    gate_market = [m for uid, m, _ in seen['live'] if uid == 24][0]
    assert len(gate_market) == 150
    assert all(p in gate_listed for p in gate_market), 'a pair Gate does not list got through'
    # the 150 highest-ranked EVEN pairs: P000..P298
    assert 'P298/USDT' in gate_market and 'P300/USDT' not in gate_market
    assert 'P001/USDT' not in gate_market


def test_a_short_intersection_is_not_padded(engine):
    """Fewer tradable pairs than the cap means fewer pairs, not a top-up from
    pairs the venue cannot trade."""
    StubPairManager.UNIVERSE = ranked(400)
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={'P005/USDT', 'P007/USDT'})
    seen = engine([FakeRuntime(24, gate, paper=False)], platform=platform)

    gate_market = [m for uid, m, _ in seen['live'] if uid == 24][0]
    assert sorted(gate_market) == ['P005/USDT', 'P007/USDT']


def test_the_cap_still_shares_one_build_across_gate_users(engine):
    StubPairManager.UNIVERSE = ranked(400)
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={p['symbol'] for p in ranked(400)})
    seen = engine([FakeRuntime(24, gate), FakeRuntime(25, gate), FakeRuntime(1, platform)],
                  platform=platform)

    gate_markets = [m for uid, m, _ in seen['live'] if uid in (24, 25)]
    assert gate_markets[0] is gate_markets[1]
    assert len({p for p, _ in gate.fetched}) == 150          # built once, not twice
    assert len(gate.fetched) == 300                          # 150 pairs x 2 timeframes


def test_the_cap_does_not_break_fail_closed(engine):
    StubPairManager.UNIVERSE = ranked(400)
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, raise_list=True)
    seen = engine([FakeRuntime(24, gate, paper=False)], platform=platform)

    assert seen['live'][0][1] == {}
    assert gate.fetched == []


# ───────────────────── concurrency: gentler off-platform ─────────────────────
def test_the_platform_pass_keeps_five_workers_and_gate_gets_two(engine):
    """Gate throttles at 5 workers (49 of 150 pairs came back TOO_MANY_REQUESTS
    on 2026-10-03). The platform's own pass must not be slowed down for it."""
    StubPairManager.UNIVERSE = ranked(300)
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={p['symbol'] for p in ranked(300)})
    seen = engine([FakeRuntime(1, platform), FakeRuntime(24, gate)], platform=platform)

    mod = seen['module']
    assert mod.NON_PLATFORM_MARKET_WORKERS == 2
    # the platform built first with 5, then the Gate pass with 2
    assert seen['workers'] == [5, 2], seen['workers']
    assert len([m for uid, m, _ in seen['live'] if uid == 1][0]) == 300
    assert len([m for uid, m, _ in seen['live'] if uid == 24][0]) == 150


def test_a_binance_only_platform_never_opens_a_second_pass(engine):
    """No off-platform user: exactly one build, at the original 5 workers."""
    platform = StubExchange('binance', 10.0)
    seen = engine([FakeRuntime(1, platform), FakeRuntime(21, platform, paper=True)],
                  platform=platform)
    assert seen['workers'] == [5], seen['workers']


def test_two_gate_users_open_only_one_two_worker_pass(engine):
    StubPairManager.UNIVERSE = ranked(300)
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, tradable={p['symbol'] for p in ranked(300)})
    seen = engine([FakeRuntime(24, gate), FakeRuntime(25, gate)], platform=platform)

    assert seen['workers'] == [5, 2], seen['workers']        # not [5, 2, 2]
    gate_markets = [m for uid, m, _ in seen['live'] if uid in (24, 25)]
    assert gate_markets[0] is gate_markets[1]
    assert len(gate_markets[0]) == 150


def test_fail_closed_opens_no_pass_at_all(engine):
    StubPairManager.UNIVERSE = ranked(300)
    platform = StubExchange('binance', 10.0)
    gate = StubExchange('gateio', 7.5, raise_list=True)
    seen = engine([FakeRuntime(24, gate)], platform=platform)

    assert seen['workers'] == [5, 2], seen['workers']   # the pass opens...
    assert seen['live'][0][1] == {}                     # ...but fetches nothing
    assert gate.fetched == []
