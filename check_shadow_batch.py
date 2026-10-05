import os
import sys
import json
from datetime import datetime, timezone
from dotenv import load_dotenv

# Set the start time (hardcoded to when the prompt was given)
START_TIME_UTC = "2026-09-24 13:43:52"

load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

try:
    # 1. Fetch all signals after START_TIME_UTC
    signals = session.execute(text(
        "SELECT s.*, t.status as trade_status, t.pnl, t.fees, t.exit_reason "
        "FROM signal_events s "
        "LEFT JOIN trades t ON s.trade_id = t.id "
        "WHERE s.timestamp >= :start_time "
        "ORDER BY s.timestamp ASC"
    ), {"start_time": START_TIME_UTC}).fetchall()
    
    # 2. Deduplicate
    unique_signals = {}
    for r in signals:
        key = f"{r.user_id}_{r.symbol}_{r.strategy}_{r.side}_{r.source_candle_time}"
        if key not in unique_signals:
            unique_signals[key] = dict(r._mapping)
    
    count = len(unique_signals)
    print(f"Total Unique Signals so far: {count}")
    
    if count < 20:
        print("WAITING_FOR_SIGNALS")
        sys.exit(0)
        
    # We have at least 20 unique signals. We only consider the FIRST 20.
    first_20 = list(unique_signals.values())[:20]
    
    # Check if all accepted ones are CLOSED
    pending_trades = 0
    for s in first_20:
        if s['trade_id'] is not None and s['trade_status'] == 'OPEN':
            pending_trades += 1
            
    print(f"Pending Trades to close: {pending_trades}")
    if pending_trades > 0:
        print("WAITING_FOR_TRADES_TO_CLOSE")
        sys.exit(0)
        
    print("READY_FOR_REPORT")
    
    # Dump the data for the report
    with open('/home/ubuntu/shadow_batch_data.json', 'w') as f:
        json.dump(first_20, f, default=str)
        
except Exception as e:
    print(f"ERROR: {e}")
finally:
    session.close()
