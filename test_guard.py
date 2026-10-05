import os
import sys
import yaml
import time
from sqlalchemy import text
from dotenv import load_dotenv

sys.path.append('/home/ubuntu/trading-bot')

from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter
from core.supply_demand import SupplyDemand
import core.supply_demand as sd_mod

# Mock market data
import pandas as pd
import numpy as np
from datetime import datetime, timezone, timedelta

def create_mock_market():
    now = datetime.now(timezone.utc)
    dates = pd.date_range(end=now, periods=100, freq='1h')
    df = pd.DataFrame({
        'timestamp': dates,
        'open': np.linspace(10, 20, 100),
        'high': np.linspace(11, 21, 100),
        'low': np.linspace(9, 19, 100),
        'close': np.linspace(10, 20, 100),
        'volume': np.random.random(100) * 1000,
        'atr': np.ones(100) * 0.5,
        'rvol': np.ones(100) * 1.5,
    })
    return {'TEST/USDT': {'df': df}}

class MockExchange:
    def __init__(self, dry_run=True):
        self.dry_run = dry_run
        self.market_type = 'futures'
    def fetch_positions_cached(self, max_age_s):
        return []
    def normalize_symbol(self, s):
        return s

class MockSD:
    def __init__(self):
        self.risk_percent = 2.0
        self.paper_start_equity = 100.0
    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        return {
            'side': 'LONG',
            'entry_price': 15.0,
            'stop_loss': 14.0,
            'take_profit': 17.0,
            'entry_atr': 0.5,
            'signal_score': 8.0,
            'market_regime': 'trend',
            'zone': 'Demand 14.5-15.5',
            'zone_low': 14.5,
            'zone_high': 15.5
        }

load_dotenv('/home/ubuntu/trading-bot/.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

def run_test():
    print("--- REGRESSION TEST: DRY_RUN = TRUE ---")
    market = create_mock_market()
    sd = MockSD()
    exc = MockExchange(dry_run=True)
    
    with db.get_session() as s:
        pre_trades = s.execute(text("SELECT COUNT(*) FROM trades")).scalar()
    
    res = sd_mod.run_live(sd, 1, db, market, exc, 1000.0)
    print(f"Result: {res}")
    
    with db.get_session() as s:
        post_trades = s.execute(text("SELECT COUNT(*) FROM trades")).scalar()
    
    print(f"Trades created: {post_trades - pre_trades}")
    if post_trades == pre_trades:
        print("PASS: No synthetic trades created.")
    else:
        print("FAIL: Trades created.")

    print("\n--- REGRESSION TEST: DRY_RUN = FALSE ---")
    exc_live = MockExchange(dry_run=False)
    
    # We must mock place_limit_entry and DB writes so we don't pollute
    # the real db in our test.
    # Actually, we can just trace that check_entry is called.
    sd_calls = 0
    def mock_check_entry(*args, **kwargs):
        nonlocal sd_calls
        sd_calls += 1
        return None # Return None so it doesn't try to write to DB
    
    sd.check_entry = mock_check_entry
    res = sd_mod.run_live(sd, 1, db, market, exc_live, 1000.0)
    print(f"Result: {res}")
    print(f"check_entry calls: {sd_calls}")
    if sd_calls == 1:
        print("PASS: Live path reachable and candidate evaluation executed.")
    else:
        print("FAIL: Live path not executed.")

if __name__ == '__main__':
    run_test()
