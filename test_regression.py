import os
from dotenv import load_dotenv
import logging

logging.basicConfig(level=logging.INFO)
load_dotenv('/home/ubuntu/trading-bot/.env')

from core.pair_manager import PairManager
from core.exchange_handler import ExchangeHandler
from core.supply_demand import SupplyDemand
from core.supply_demand_v2 import SupplyDemandV2
from core.indicators import Indicators
from database.db_handler import DBHandler
import json

def test():
    db = DBHandler(os.environ.get('DATABASE_URL'))
    
    config = {
        'exchange': {'id': 'binance', 'type': 'future'},
        'pair_filter': {'max_pairs': 5, 'min_volume_24h': 100000},
        'strategy': {'name': 'supply_demand_v2'},
        'risk': {'max_open_trades': 3, 'min_trade_value': 5.0, 'max_sl_pct': 0.15}
    }
    
    exchange = ExchangeHandler(config)
    pair_manager = PairManager(exchange, config['pair_filter'])
    
    active_pairs = pair_manager.get_tradeable_pairs()
    print(f"Discovered pairs: {len(active_pairs)}")
    
    sd_v2 = SupplyDemandV2(config)
    
    # Fake user id
    user_id = 999 
    
    # Fetch data
    if active_pairs:
        p = active_pairs[0]
        sym = p['symbol']
        print(f"Testing {sym}, Vol: {p.get('volume')}")
        
        df = exchange.fetch_ohlcv(sym, '1h', limit=200)
        df = Indicators.add_all_indicators(df, config['strategy'])
        
        print(f"RVOL added: {'rvol' in df.columns}")
        
        market = {
            sym: {
                'df': df,
                'htf': None,
                'volume_24h': p.get('volume'),
                'volume_rank': 1,
                'pair_universe_size': len(active_pairs)
            }
        }
        
        # Test paper run
        res = sd_v2.run_paper(sd_v2, user_id, db, market, equity=100.0, max_open=3)
        print(f"Run paper returned: {res}")
        
        # Verify metadata
        trades = db.get_open_trades(user_id=user_id, include_paper=True)
        for t in trades:
            if t.pair == sym and getattr(t, 'is_paper', False):
                print(f"Trade metadata: {t.signal_metadata}")
                db.close_trade(t.id, t.entry_price, 0, 'Test Clean')

if __name__ == '__main__':
    test()
