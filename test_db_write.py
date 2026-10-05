import os
from dotenv import load_dotenv
import pandas as pd
import json

load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler

def test_metadata_write():
    db = DBHandler(os.environ.get('DATABASE_URL'))
    
    metadata = {
        "_schema_version": 1,
        "strategy": "supply_demand_v2",
        "rvol": 3.14,
        "volume_24h": 500000.0,
        "volume_rank": 1,
        "pair_universe_size": 50,
        "zone_low": 1.234,
        "zone_high": 1.567,
        "zone": "Demand 1.234-1.567"
    }
    
    trade_data = {
        'user_id': 17, 
        'pair': 'TEST/USDT', 
        'side': 'LONG',
        'amount': 100, 
        'entry_price': 1.5,
        'stop_loss': 1.0, 
        'take_profit': 2.0,
        'is_paper': True,
        'signal_metadata': json.dumps(metadata)
    }
    
    print("Writing trade to DB...")
    t = db.log_trade(trade_data)
    
    print("Reading trade from DB...")
    t_check = db.get_open_trades(user_id=17, include_paper=True)
    
    for tc in t_check:
        if tc.pair == 'TEST/USDT':
            print(f"Found! Metadata: {tc.signal_metadata}")
            db.close_trade(tc.id, 1.5, 0, 'Test Data Cleanup')
            print("Test data cleaned up.")

if __name__ == '__main__':
    test_metadata_write()
