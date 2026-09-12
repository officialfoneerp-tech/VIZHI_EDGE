import sys
sys.path.append(r'c:\Users\itsupport.AUTOZ\Downloads\IDE\BOT\trading-bot')

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session
from database.models import Base, ShadowSignal, Trade
from database.db_handler import DBHandler
from core.supply_demand import run_live
import pandas as pd
from datetime import datetime, timezone

# Setup in-memory DB
engine = create_engine('sqlite:///:memory:')
Base.metadata.create_all(engine)
SessionLocal = scoped_session(sessionmaker(bind=engine))

class DummyDBHandler(DBHandler):
    def __init__(self):
        self.Session = SessionLocal
        self.engine = engine
        
    def get_session(self):
        return self.Session()
    
    def get_bot_state(self):
        return 'running'
        
    def get_pending_trades(self, user_id=None, strategy=None):
        return []
        
    def get_open_trades(self, user_id=None):
        return []
        
    def create_pending(self, data):
        data['id'] = 1
        return data

db = DummyDBHandler()

# Mock exchange
class MockExchange:
    def setup_futures_symbol(self, pair, whatever):
        return True
    def place_limit_entry(self, pair, side, amount, price):
        return {'id': '123', 'status': 'placed'}
    def get_positions(self):
        return []
    def get_open_orders(self, pair):
        return []
        
exchange = MockExchange()

# Mock SD module
class MockSD:
    risk_percent = 1.0
    def check_entry(self, user_id, pair, df, htf_df=None):
        if pair == 'BTCUSDT':
            return {'side': 'LONG', 'entry_price': 100, 'stop_loss': 90, 'take_profit': 120, 'reward': 20, 'risk': 10, 'signal_score': 85}
        if pair == 'ETHUSDT':
            return {'side': 'SHORT', 'entry_price': 1000, 'stop_loss': 1100, 'take_profit': 800, 'reward': 200, 'risk': 100, 'signal_score': 70}
        if pair == 'SOLUSDT':
            # Invalid risk unit
            return {'side': 'LONG', 'entry_price': 50, 'stop_loss': 50, 'take_profit': 60, 'reward': 10, 'risk': 0, 'signal_score': 90}
        return None
        
sd = MockSD()

market = {
    'BTCUSDT': {'df': pd.DataFrame()},
    'ETHUSDT': {'df': pd.DataFrame()},
    'SOLUSDT': {'df': pd.DataFrame()},
    'XRPUSDT': {'df': pd.DataFrame()}
}

print("Running live evaluation...")
run_live(sd, 1, db, market, exchange, equity=10000.0, max_open=1, min_notional=10.0)

session = db.get_session()
shadows = session.query(ShadowSignal).all()

print("\nShadows Created:")
for s in shadows:
    print(f"Pair: {s.pair}, Reason: {s.discard_reason}, RR Floor: {s.selected_rr_floor}, Rank: {s.candidate_rank}")

