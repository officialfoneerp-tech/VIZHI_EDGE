import sys
import pandas as pd
from datetime import datetime, timezone, timedelta
sys.path.append(r'c:\Users\itsupport.AUTOZ\Downloads\IDE\BOT\trading-bot')

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session
from database.models import Base, ShadowSignal
from database.db_handler import DBHandler
from core.observe_shadows import process_shadow_with_candles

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

db = DummyDBHandler()
now = datetime.now(timezone.utc)

# Helper to create a shadow signal
def make_shadow(key, entry, sl, tp, side='LONG'):
    return db.create_shadow_signal({
        'signal_key': key, 'user_id': 1, 'pair': 'BTCUSDT', 'strategy': 'test', 'side': side,
        'generation_candle_timestamp': now, 'entry_price': entry, 'stop_loss': sl, 'take_profit': tp,
        'discard_reason': 'RR_RANKING'
    })

# 1. TP before entry -> INVALIDATED
s1 = make_shadow('s1', 100, 90, 120) 
df1 = pd.DataFrame([
    {'timestamp': now + timedelta(minutes=1), 'low': 95, 'high': 125} # Hits TP, but doesn't cross 100 on low because low is 95? Wait, for LONG, hits_entry is low <= 100 <= high. low 95 <= 100 <= 125, so it HITS ENTRY too!
])
# Let's fix df1 so it doesn't hit entry
df1_fixed = pd.DataFrame([
    {'timestamp': now + timedelta(minutes=1), 'low': 105, 'high': 125} # Hits TP (120), doesn't hit entry (100)
])
process_shadow_with_candles(s1, df1_fixed, db)

# 2. Normal Entry then TP -> TAKE_PROFIT
s2 = make_shadow('s2', 100, 90, 120)
df2 = pd.DataFrame([
    {'timestamp': now + timedelta(minutes=1), 'low': 95, 'high': 105}, # Hits entry
    {'timestamp': now + timedelta(minutes=2), 'low': 95, 'high': 125}  # Hits TP
])
process_shadow_with_candles(s2, df2, db)

# 3. Entry and TP/SL Ambiguous Collision -> STOP_LOSS + AMBIGUOUS
s3 = make_shadow('s3', 100, 90, 120)
df3 = pd.DataFrame([
    {'timestamp': now + timedelta(minutes=1), 'low': 85, 'high': 125} # Hits entry, TP, and SL
])
process_shadow_with_candles(s3, df3, db)

# 4. Entry then SL -> STOP_LOSS
s4 = make_shadow('s4', 100, 90, 120)
df4 = pd.DataFrame([
    {'timestamp': now + timedelta(minutes=1), 'low': 95, 'high': 105}, # Hits entry
    {'timestamp': now + timedelta(minutes=2), 'low': 85, 'high': 105}  # Hits SL
])
process_shadow_with_candles(s4, df4, db)

# Print results
session = db.get_session()
shadows = session.query(ShadowSignal).all()
print(f"{'KEY':<5} | {'STATUS':<15} | {'CONFIDENCE':<15} | {'NET R':<10}")
print("-" * 55)
for s in shadows:
    r_val = f"{s.net_r:.2f}" if s.net_r is not None else "N/A"
    conf = s.outcome_confidence or "N/A"
    print(f"{s.signal_key:<5} | {s.status:<15} | {conf:<15} | {r_val:<10}")


