import os
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
print('DB connected, signal_events table created')

# Verify table exists
session = db.get_session()
try:
    from sqlalchemy import text
    result = session.execute(text("SHOW TABLES LIKE 'signal_events'")).fetchall()
    print(f"signal_events table exists: {len(result) > 0}")
    
    # Test insert
    evt = db.log_signal_event({
        'user_id': 1, 'symbol': 'TEST/USDT', 'side': 'LONG',
        'strategy': 'supply_demand', 'entry_price': 100.0,
        'stop_loss': 95.0, 'take_profit': 110.0,
        'signal_status': 'DETECTED'
    })
    print(f"Test signal logged: {evt}")
    
    # Read back
    sigs = db.get_recent_signals(limit=5)
    print(f"Recent signals: {len(sigs)}")
    for s in sigs:
        print(f"  {s['symbol']} {s['side']} {s['signal_status']}")
    
    # Clean up test
    session.execute(text("DELETE FROM signal_events WHERE symbol='TEST/USDT'"))
    session.commit()
    print("Test data cleaned up")
except Exception as e:
    print(f"Error: {e}")
    session.rollback()
finally:
    session.close()
