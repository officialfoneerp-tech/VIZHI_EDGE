"""Run one real serial account-management cycle with synthetic exchange I/O."""
import importlib.util
import json
import logging
import os
from pathlib import Path
from secrets import token_urlsafe
from types import SimpleNamespace
from unittest.mock import patch
from time import perf_counter, sleep

from sqlalchemy.engine import make_url
import core.pair_manager
import core.user_runtime
import dotenv
from database.db_handler import DBHandler
from test_engine_loop_safety import CONFIG, StubPairManager, StubExchange

N = int(os.environ.get('AUDIT_SERIAL_ACCOUNTS', '24'))
DELAY_SECONDS = float(os.environ.get('AUDIT_SERIAL_DELAY_S', '.02'))
PAIR_COUNT = int(os.environ.get('AUDIT_SERIAL_PAIRS', '2'))
PAIR = 'AAA/USDT'


class EndCycle(BaseException):
    pass


class SharedMarkets(StubPairManager):
    def __init__(self, exchange, cfg):
        super().__init__(exchange, cfg)
        for i in range(len(self._cache), PAIR_COUNT):
            self._cache.append({'symbol': f'TEST{i}/USDT',
                                'exchange_symbol': f'TEST{i}/USDT:USDT',
                                'volume_24h': 1_000_000.0, 'price': 10.0,
                                'change_pct': 0.0, 'status': 'eligible'})


class Venue(StubExchange):
    exchange_id = 'gateio'
    market_type = 'futures'
    dry_run = True
    config = {}

    def __init__(self):
        super().__init__()
        self.rules = SimpleNamespace(format_amount=lambda pair, amount:amount)
        self.io = []

    def _reply(self, label, data):
        self.io.append(label)
        sleep(DELAY_SECONDS)
        return data

    def normalize_symbol(self, sym): return sym.split(':')[0]
    def get_balance(self): return self._reply('available', 1000)
    def get_wallet_balance(self): return self._reply('wallet', 1000)
    def fetch_positions_cached(self, **kw):
        return self._reply('position', [{'symbol':PAIR, 'side':'long','contracts':1}])
    def fetch_account_open_orders(self): return self._reply('orders', [])
    def fetch_account_trigger_orders(self):
        return self._reply('conditional', [{'algoId':'local-stop','symbol':PAIR},
                                           {'algoId':'local-target','symbol':PAIR}])
    def fetch_order_status(self, order, pair):
        return self._reply('protective_status', {'status':'open'})


def main():
    url=os.environ['AUDIT_SERIAL_DB_URL']
    u=make_url(url)
    assert (u.host,u.port,u.database)==('127.0.0.1',43368,'vizhi_serial_test')
    db=DBHandler(url)
    runtimes=[]
    risk={'daily_loss_limit_percent': 10,'max_drawdown_percent':15}
    for i in range(N):
        uid=db.create_user(f'serial{i}@example.test',token_urlsafe(20))['user_id']
        assert db.update_user_settings(uid, paper_mode=False,
            strategy_mode='supply_demand',bot_enabled=False)
        assert db.log_trade(dict(user_id=uid,pair=PAIR,side='LONG',amount=1,
                                  entry_price=10,stop_loss=9,take_profit=12,
                                  stop_order_id='local-stop',tp_order_id='local-target',
                                  strategy='supply_demand',is_paper=False))
        rt=object.__new__(core.user_runtime.UserRuntime)
        rt.user_id=uid
        rt.settings=db.get_user_settings(uid)
        rt.config={'risk':risk}
        rt.exchange=Venue()
        rt.paper=False
        rt.credentialless=False
        rt.can_enter=False
        rt.pro=False
        rt.risk_percent=2
        rt.startup_preflight_complete=True
        rt.health_status='READY'
        runtimes.append(rt)
    scope=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location('postfix_main',scope/'main.py')
    mod=importlib.util.module_from_spec(spec)
    with patch.object(dotenv,'load_dotenv',return_value=False):
        spec.loader.exec_module(mod)
    logging.getLogger().setLevel(logging.CRITICAL)
    finished=[]
    def end(*_):
        finished.append(perf_counter())
        raise EndCycle()
    cfg={**CONFIG,'timeframe':'1h','htf_timeframe':'4h','dry_run':True,'exchange':'gateio'}
    registry=SimpleNamespace(sync=lambda _: runtimes)
    from core.indicators import Indicators
    with patch.object(core.user_runtime,'RuntimeRegistry',return_value=registry), \
         patch.object(core.pair_manager,'PairManager',SharedMarkets), \
         patch.object(Indicators,'add_all_indicators',side_effect=lambda df,_: df), \
         patch.object(mod,'time',SimpleNamespace(time=mod.time.time,sleep=end)):
        start=perf_counter()
        try:
            mod.trading_loop(cfg, db, Venue(), None)
        except EndCycle:
            pass
    audited=[db.get_meta(f'entry_risk:{rt.user_id}') for rt in runtimes]
    assert len(finished)==1 and all(audited) and db.get_meta('last_heartbeat')
    counts=[len(rt.exchange.io) for rt in runtimes]
    assert all(c>=7 for c in counts)
    print(json.dumps({'accounts':N,'markets':PAIR_COUNT,'synthetic_venue_delay_per_call_s':DELAY_SECONDS,
                      'private_read_calls':sum(counts),
                      'call_range_per_account':[min(counts),max(counts)],
                      'serial_cycle_wall_s':round(finished[0]-start,3),
                      'persisted_risk_snapshots':len(audited),
                      'scope':'preloaded runtimes, shared markets and one protected position per account; entry disabled'}, indent=2))


if __name__=='__main__':
    main()
