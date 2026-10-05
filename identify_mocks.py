import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

with db.get_session() as s:
    print("--- Trades ---")
    mock_pha = s.execute(text("SELECT id, pair, status, entry_time FROM trades WHERE user_id=1 AND pair='PHA/USDT' ORDER BY entry_time DESC LIMIT 1")).fetchone()
    print(f"Mock PHA: {mock_pha}")
    
    mock_trades = s.execute(text("SELECT id, pair, status, entry_time FROM trades WHERE user_id=1 AND is_paper=0 AND entry_time >= '2026-09-27 18:00:00' AND pair != 'PHA/USDT'")).fetchall()
    print(f"Mock live trades (count={len(mock_trades)}):")
    for t in mock_trades:
        print(f"  {t}")
        
    print("\n--- Signal Events ---")
    mock_sigs = s.execute(text("SELECT id, symbol, signal_status, timestamp FROM signal_events WHERE user_id=1 AND timestamp >= '2026-09-27 18:00:00'")).fetchall()
    print(f"Mock live signals (count={len(mock_sigs)}):")
    for sig in mock_sigs:
        print(f"  {sig}")

    print("\n--- Shadow Signals ---")
    mock_shadows = s.execute(text("SELECT id, pair, discard_reason, generation_candle_timestamp FROM shadow_signals WHERE user_id=1 AND generation_candle_timestamp >= '2026-09-27 18:00:00'")).fetchall()
    print(f"Mock live shadows (count={len(mock_shadows)}):")
    for sh in mock_shadows:
        print(f"  {sh}")
        
    print("\n--- Cohorts ---")
    cohort_trades = s.execute(text("SELECT id, pair FROM trades WHERE cohort_id IS NOT NULL AND user_id=1")).fetchall()
    print(f"Trades in cohorts: {len(cohort_trades)}")
