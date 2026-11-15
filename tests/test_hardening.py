"""Production hardening regressions.

P1  orphan detection sees REGULAR futures orders (it used to read the spot
    endpoint and see nothing), with algo orders still covered.
P2  exit_reason clipped to its column; source_candle_time index migration;
    ExchangeHandler construction no longer writes position mode.

Orders use real ccxt parsing of a raw Binance futures payload shaped exactly
like production's BOME entry (orderId 8803691818).
"""
import ast
import pathlib
import types

import ccxt
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------- fixtures
BOME_MARKET = {
    'id': 'BOMEUSDT', 'symbol': 'BOME/USDT:USDT', 'base': 'BOME', 'quote': 'USDT', 'settle': 'USDT',
    'baseId': 'BOME', 'quoteId': 'USDT', 'settleId': 'USDT', 'type': 'swap', 'spot': False, 'margin': False,
    'swap': True, 'future': False, 'option': False, 'active': True, 'contract': True, 'linear': True,
    'inverse': False, 'contractSize': 1.0, 'expiry': None, 'expiryDatetime': None, 'strike': None,
    'optionType': None, 'taker': 0.0005, 'maker': 0.0002, 'precision': {'amount': 0, 'price': 7},
    'limits': {'amount': {'min': 1, 'max': None}, 'price': {'min': None, 'max': None},
               'cost': {'min': 5, 'max': None}, 'leverage': {'min': None, 'max': None}},
    'info': {}, 'created': None,
}


def raw_order(order_id='8803691818', side='SELL', qty='11534', price='0.0010378', reduce_only=False, otype='LIMIT'):
    """A Binance GET /fapi/v1/openOrders row."""
    return {'orderId': int(order_id), 'symbol': 'BOMEUSDT', 'status': 'NEW', 'clientOrderId': 'x-test',
            'price': price, 'avgPrice': '0', 'origQty': qty, 'executedQty': '0', 'cumQuote': '0',
            'timeInForce': 'GTC', 'type': otype, 'reduceOnly': reduce_only, 'closePosition': False,
            'side': side, 'positionSide': 'BOTH', 'stopPrice': '0', 'workingType': 'CONTRACT_PRICE',
            'priceProtect': False, 'origType': otype, 'priceMatch': 'NONE', 'selfTradePreventionMode': 'EXPIRE_MAKER',
            'goodTillDate': 0, 'time': 1790622506000, 'updateTime': 1790622506000}


class FakeHandler:
    """Stands in for ExchangeHandler around a REAL ccxt.binance instance whose
    network methods are replaced. Records every spot call so a test can prove
    the spot endpoint is never consulted for futures."""
    normalize_symbol = staticmethod(lambda s: __import__('core.exchange_handler', fromlist=['x']).ExchangeHandler.normalize_symbol(s))

    def __init__(self, regular=(), algo=(), positions=(), exchange_id='binance', market_type='futures', fail=False):
        self.exchange_id, self.market_type = exchange_id, market_type
        ex = ccxt.binance({'options': {'defaultType': 'future'}})
        ex.set_markets([BOME_MARKET])
        self.spot_calls = 0
        def spot_fetch_open_orders(*a, **k):
            self.spot_calls += 1
            return []                               # what production's unscoped call really returned
        def fapi_open_orders(*a, **k):
            if fail:
                raise ccxt.NetworkError('timeout')
            return [dict(o) for o in regular]
        ex.fetch_open_orders = spot_fetch_open_orders
        ex.fapiPrivateGetOpenOrders = fapi_open_orders
        ex.fapiPrivateGetOpenAlgoOrders = lambda *a, **k: {'orders': list(algo)}
        ex.load_markets = lambda *a, **k: ex.markets
        self.exchange = ex
        self._positions = list(positions)
        self.rules = types.SimpleNamespace(format_amount=lambda sym, amt: float(amt))

    def fetch_positions_cached(self, max_age_s=30):
        return self._positions


class FakeDB:
    def __init__(self, open_rows=(), pending_rows=()):
        self.open_rows, self.pending_rows = list(open_rows), list(pending_rows)
        self.health = []
    def get_open_trades(self, user_id=None, include_paper=False): return self.open_rows
    def get_pending_trades(self, user_id=None, strategy=None): return self.pending_rows
    def set_user_health_status(self, uid, status, reason=None): self.health.append((status, reason)); return True


def row(**kw):
    base = dict(pair='BOME/USDT', side='SHORT', amount=11534.9, is_paper=False,
                entry_order_id=None, stop_order_id=None, tp_order_id=None)
    base.update(kw)
    return types.SimpleNamespace(**base)


def runtime(handler):
    from core.user_runtime import UserRuntime
    rt = UserRuntime.__new__(UserRuntime)      # no real ExchangeHandler / network
    rt.user_id, rt.paper, rt.credentialless = 1, False, False
    rt.health_status, rt.safe_mode_reason, rt.last_safe_mode_reason = 'READY', None, None
    # past the startup retry allowance: a failure now latches SAFE at once
    rt.startup_transient_failures = 10**6
    rt.startup_preflight_complete, rt.exchange = False, handler
    return rt


# ------------------------------------------------------------ P1: orphans
def test_real_futures_resting_order_is_seen_and_tracked():
    """Production's exact case: BOME entry resting on futures, PENDING row owns it."""
    h = FakeHandler(regular=[raw_order()])
    db = FakeDB(pending_rows=[row(entry_order_id='8803691818')])
    positions, orders = runtime(h)._account_orphans(db)
    assert positions == [] and orders == []           # tracked -> not an orphan
    assert h.spot_calls == 0                          # spot endpoint never consulted


def test_untracked_futures_resting_order_is_detected():
    """The bug: this order was invisible (spot endpoint returned nothing)."""
    h = FakeHandler(regular=[raw_order(order_id='999000111')])
    positions, orders = runtime(h)._account_orphans(FakeDB())
    assert positions == []
    assert orders == [{'id': '999000111', 'symbol': 'BOME/USDT', 'side': 'sell', 'amount': 11534.0,
                       'type': 'limit', 'kind': 'regular'}]


def test_untracked_regular_order_now_triggers_safe_in_cycle():
    h = FakeHandler(regular=[raw_order(order_id='999000111')])
    db = FakeDB()
    rt = runtime(h)
    assert rt.reconcile_cycle(db) is False            # entries held
    assert db.health == [('SAFE', 'ORPHAN_ORDER')]


def test_algo_orders_still_verified():
    algo_ok = {'algoId': 4000001, 'symbol': 'BOMEUSDT', 'side': 'BUY', 'quantity': '11534', 'orderType': 'STOP_MARKET'}
    algo_stray = {'algoId': 4000009, 'symbol': 'BOMEUSDT', 'side': 'BUY', 'quantity': '11534', 'orderType': 'TAKE_PROFIT_MARKET'}
    pos = {'symbol': 'BOME/USDT:USDT', 'info': {'positionAmt': '-11534'}}
    h = FakeHandler(algo=[algo_ok, algo_stray], positions=[pos])
    db = FakeDB(open_rows=[row(status='OPEN', stop_order_id='4000001')])
    positions, orders = runtime(h)._account_orphans(db)
    assert positions == []
    assert [o['id'] for o in orders] == ['4000009'] and orders[0]['kind'] == 'algo'


def test_unplaced_pending_row_still_excuses_its_matching_limit():
    """Existing semantics kept: a PENDING row whose order id was never saved
    owns a matching non-reduce-only limit on its pair/side (run_live adopts it)."""
    h = FakeHandler(regular=[raw_order(order_id='555')])
    db = FakeDB(pending_rows=[row(entry_order_id=None)])
    assert runtime(h)._account_orphans(db) == ([], [])


def test_reduce_only_regular_order_is_not_excused_by_unplaced_row():
    h = FakeHandler(regular=[raw_order(order_id='556', reduce_only=True)])
    db = FakeDB(pending_rows=[row(entry_order_id=None)])
    _, orders = runtime(h)._account_orphans(db)
    assert [o['id'] for o in orders] == ['556']


def test_unreadable_futures_orders_keep_existing_failure_semantics():
    h = FakeHandler(fail=True)
    db = FakeDB()
    rt = runtime(h)
    assert rt.reconcile_cycle(db) is False and db.health == []      # held this cycle, no SAFE latch
    rt.reconcile_startup(db)
    assert db.health == [('SAFE', 'EXCHANGE_API_ERROR')]            # startup: SAFE, as before


def test_non_futures_accounts_keep_the_previous_call():
    h = FakeHandler(market_type='spot')
    runtime(h)._account_orphans(FakeDB())
    assert h.spot_calls == 1


# --------------------------------------------------------- P2: exit_reason
def test_exit_reason_is_clipped_to_column_width(env):
    from database.db_handler import _fit_exit_reason
    from database.models import Trade
    width = Trade.__table__.c.exit_reason.type.length
    long_reason = ('[BTC/USDT] limit order REJECTED (ExchangeError): binance amount of BTC/USDT:USDT '
                   'must be greater than minimum amount precision of 0.001')
    clipped = _fit_exit_reason(long_reason)
    assert len(clipped) == width and clipped.endswith('...') and clipped.isascii()
    assert _fit_exit_reason('Stop Loss') == 'Stop Loss' and _fit_exit_reason(None) is None

    db = env.db
    t = db.log_trade({'user_id': env.alice_id, 'pair': 'BTC/USDT', 'side': 'LONG', 'amount': 0.0001,
                      'entry_price': 1.0, 'stop_loss': 0.9, 'take_profit': 1.2, 'strategy': 'supply_demand', 'is_paper': False})
    from sqlalchemy import text
    with db.engine.begin() as c:
        c.execute(text("UPDATE trades SET status='PENDING' WHERE id=:i"), {'i': t['id']})
    assert db.cancel_pending(t['id'], long_reason) is True
    with db.engine.connect() as c:
        stored = c.execute(text("SELECT status, exit_reason FROM trades WHERE id=:i"), {'i': t['id']}).first()
    assert stored[0] == 'CANCELLED' and stored[1] == clipped

    t2 = db.log_trade({'user_id': env.alice_id, 'pair': 'ETH/USDT', 'side': 'LONG', 'amount': 1.0,
                       'entry_price': 1.0, 'stop_loss': 0.9, 'take_profit': 1.2, 'strategy': 'supply_demand', 'is_paper': True})
    db.close_trade(t2['id'], 1.1, 0.1, 'x' * 200)
    with db.engine.connect() as c:
        assert len(c.execute(text("SELECT exit_reason FROM trades WHERE id=:i"), {'i': t2['id']}).scalar()) == width


# ------------------------------------------------------ P2: index migration
def test_candle_index_migration_on_legacy_table(tmp_path):
    from sqlalchemy import create_engine, text, inspect
    from database import migrate_signal_candle_index as mig
    eng = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    with eng.begin() as c:      # the production situation: column exists, index does not
        c.execute(text("CREATE TABLE signal_events (id INTEGER PRIMARY KEY, user_id INTEGER, symbol VARCHAR(32), "
                       "source_candle_time DATETIME)"))
    assert mig.plan(eng)['action'] == 'create'
    mig.apply(eng)
    names = [i['name'] for i in inspect(eng).get_indexes('signal_events')]
    assert mig.INDEX_NAME in names
    assert mig.plan(eng)['action'] == 'none'
    assert mig.apply(eng)['action'] == 'none'          # idempotent
    eng.dispose()


def test_candle_index_migration_is_a_noop_on_fresh_schema(env):
    from database import migrate_signal_candle_index as mig
    assert mig.plan(env.db.engine)['action'] == 'none'    # create_all already made it


def test_candle_index_migration_dry_run_changes_nothing(tmp_path, monkeypatch, capsys):
    from sqlalchemy import create_engine, text
    from database import migrate_signal_candle_index as mig
    url = f"sqlite:///{(tmp_path / 'dry.db').as_posix()}"
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE signal_events (id INTEGER PRIMARY KEY, source_candle_time DATETIME)"))
    monkeypatch.setenv('DATABASE_URL', url)
    monkeypatch.chdir(tmp_path)
    assert mig.main([]) == 0
    assert 'dry run - nothing changed' in capsys.readouterr().out
    assert mig.plan(eng)['action'] == 'create'
    eng.dispose()


# --------------------------------------------- P2: position mode write
class RecordingBinance:
    instances = []
    def __init__(self, cfg):
        self.apiKey = cfg.get('apiKey'); self.secret = cfg.get('secret')
        self.options = cfg.get('options', {}); self.calls = []
        RecordingBinance.instances.append(self)
    def set_position_mode(self, hedged): self.calls.append(('set_position_mode', hedged))
    def check_required_credentials(self): return True
    def set_sandbox_mode(self, v): pass


LIVE_FUTURES = {'exchange': 'binance', 'market_type': 'futures', 'dry_run': False, 'risk': {}}


@pytest.fixture
def recording_ccxt(monkeypatch):
    import core.exchange_handler as eh
    RecordingBinance.instances = []
    monkeypatch.setattr(eh.ccxt, 'binance', RecordingBinance)
    return eh


def test_constructor_never_writes_position_mode(recording_ccxt):
    recording_ccxt.ExchangeHandler(LIVE_FUTURES, api_key='k', api_secret='s', user_id=1, allow_env_fallback=False)
    assert RecordingBinance.instances[-1].calls == []


def test_engine_call_sets_one_way_mode_once(recording_ccxt):
    h = recording_ccxt.ExchangeHandler(LIVE_FUTURES, api_key='k', api_secret='s', user_id=1, allow_env_fallback=False)
    h.ensure_one_way_position_mode()
    assert RecordingBinance.instances[-1].calls == [('set_position_mode', False)]


@pytest.mark.parametrize('cfg, kw', [
    ({**LIVE_FUTURES, 'dry_run': True}, {'api_key': 'k', 'api_secret': 's'}),
    ({**LIVE_FUTURES, 'market_type': 'spot'}, {'api_key': 'k', 'api_secret': 's'}),
    (LIVE_FUTURES, {}),                                       # no credentials: the call could only fail
])
def test_engine_call_skipped_where_it_never_applied(recording_ccxt, cfg, kw):
    h = recording_ccxt.ExchangeHandler(cfg, user_id=1, allow_env_fallback=False, **kw)
    h.ensure_one_way_position_mode()
    assert RecordingBinance.instances[-1].calls == []


def test_user_runtime_still_sets_one_way_mode(recording_ccxt):
    """Trading behaviour preserved: every engine runtime still makes the call."""
    from core.user_runtime import UserRuntime
    UserRuntime(1, 'u@test', LIVE_FUTURES, 'k', 's', {'paper_mode': False, 'health_status': 'READY'})
    assert RecordingBinance.instances[-1].calls == [('set_position_mode', False)]


def _calls(path, attr):
    tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr]


def test_engine_entrypoint_makes_the_call_and_dashboard_never_does():
    assert len(_calls('main.py', 'ensure_one_way_position_mode')) == 1
    assert len(_calls('core/user_runtime.py', 'ensure_one_way_position_mode')) == 1
    for web in ('dashboard/app.py', 'wsgi.py'):
        assert not _calls(web, 'ensure_one_way_position_mode')
        assert not _calls(web, 'set_position_mode')
    ctor = next(n for n in ast.walk(ast.parse((ROOT / 'core/exchange_handler.py').read_text(encoding='utf-8')))
                if isinstance(n, ast.FunctionDef) and n.name == '__init__')
    assert not [n for n in ast.walk(ctor) if isinstance(n, ast.Call) and getattr(n.func, 'attr', '') == 'set_position_mode']
