import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

with db.get_session() as s:
    print("--- SYNTHETIC TRADES ---")
    synth_trades = s.execute(text("SELECT id FROM trades WHERE user_id=1 AND is_paper=0 AND status='CANCELLED' AND entry_order_id='dryrun' AND entry_time >= '2026-09-27 19:00:00'")).fetchall()
    trade_ids = [t.id for t in synth_trades]
    print(f"Count: {len(trade_ids)}")
    if trade_ids:
        print(f"IDs: {trade_ids[0]} ... {trade_ids[-1]}")
        
    print("\n--- SYNTHETIC SIGNAL EVENTS ---")
    if trade_ids:
        synth_sigs = s.execute(text(f"SELECT id FROM signal_events WHERE trade_id IN ({','.join(map(str, trade_ids))})")).fetchall()
        sig_ids = [sig.id for sig in synth_sigs]
        print(f"Count (linked to trades): {len(sig_ids)}")
    else:
        sig_ids = []
        print("Count (linked to trades): 0")
        
    print("\n--- ALL NEW LIVE SIGNAL EVENTS (including REJECTED) ---")
    all_sigs = s.execute(text("SELECT id, symbol, signal_status, trade_id FROM signal_events WHERE user_id=1 AND timestamp >= '2026-09-27 19:00:00'")).fetchall()
    # Wait, how do I distinguish paper vs live for signal events since they don't have is_paper?
    # Because User 1 was strictly NOT paper_mode since 19:00, ALL signal_events for User 1 since 19:00 are synthetic live signals!
    print(f"Total User 1 signals since 19:00: {len(all_sigs)}")
    if all_sigs:
        print(f"IDs: {all_sigs[0].id} ... {all_sigs[-1].id}")
    
    print("\n--- ALL NEW SHADOW SIGNALS ---")
    all_shadows = s.execute(text("SELECT id FROM shadow_signals WHERE user_id=1 AND generation_candle_timestamp >= '2026-09-27 19:00:00'")).fetchall()
    print(f"Total User 1 shadows since 19:00: {len(all_shadows)}")
    if all_shadows:
        print(f"IDs: {all_shadows[0].id} ... {all_shadows[-1].id}")
    
    print("\n--- COHORT VERIFICATION ---")
    cohort = s.execute(text("SELECT id FROM signal_events WHERE id BETWEEN 220 AND 239")).fetchall()
    print(f"Cohort 220-239 exists: {len(cohort)}")
    
    print("\n--- GENUINE TRADE VERIFICATION ---")
    real = s.execute(text(f"SELECT id FROM trades WHERE user_id=1 AND is_paper=0 AND id NOT IN ({','.join(map(str, trade_ids))})")).fetchall()
    print(f"Other User 1 Live Trades: {len(real)}")
