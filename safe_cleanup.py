import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

with db.get_session() as s:
    print("--- 1. IDENTIFY TARGETS (PREDICATE-BASED) ---")
    
    # 1. TRADES
    synth_trades_query = text("""
        SELECT id, user_id, is_paper, entry_order_id, status, exit_reason, entry_time 
        FROM trades 
        WHERE user_id = 1 
          AND is_paper = 0 
          AND entry_order_id = 'dryrun' 
          AND entry_time >= '2026-09-27 19:00:00'
    """)
    trades_res = s.execute(synth_trades_query).fetchall()
    trade_ids = [row.id for row in trades_res]
    
    print(f"Trades Target Count: {len(trade_ids)}")
    if trade_ids:
        min_ts = min(r.entry_time for r in trades_res)
        max_ts = max(r.entry_time for r in trades_res)
        print(f"Trades range: {min_ts} to {max_ts}")
        print(f"Sample trade: user_id={trades_res[0].user_id}, paper={trades_res[0].is_paper}, order={trades_res[0].entry_order_id}, status={trades_res[0].status}, exit={trades_res[0].exit_reason}")
    
    # 2. SIGNAL EVENTS
    sig_ids = []
    if trade_ids:
        synth_sigs_query = text(f"""
            SELECT id, user_id, trade_id, timestamp, signal_status
            FROM signal_events 
            WHERE trade_id IN ({','.join(map(str, trade_ids))})
        """)
        sigs_res = s.execute(synth_sigs_query).fetchall()
        sig_ids = [row.id for row in sigs_res]
    print(f"Signal Events Target Count: {len(sig_ids)}")

    # 3. SHADOW SIGNALS
    synth_shadows_query = text("""
        SELECT id, user_id, generation_candle_timestamp
        FROM shadow_signals
        WHERE user_id = 1 
          AND generation_candle_timestamp >= '2026-09-27 19:00:00'
    """)
    shadows_res = s.execute(synth_shadows_query).fetchall()
    shadow_ids = [row.id for row in shadows_res]
    print(f"Shadow Signals Target Count: {len(shadow_ids)}")

    # 4. VERIFY COUNTS
    if len(trade_ids) != 218 or len(sig_ids) != 218 or len(shadow_ids) != 194:
        print("ERROR: Counts do not match expected (218, 218, 194). STOPPING.")
        exit(1)

    print("\n--- 2. EXECUTE CLEANUP (TRANSACTIONAL) ---")
    # Delete shadow signals
    sh_del = s.execute(text(f"""
        DELETE FROM shadow_signals
        WHERE user_id = 1 AND generation_candle_timestamp >= '2026-09-27 19:00:00'
    """))
    
    # Delete signal events (must be done before trades due to FK)
    se_del = s.execute(text(f"""
        DELETE FROM signal_events
        WHERE trade_id IN (
            SELECT id FROM trades 
            WHERE user_id = 1 
              AND is_paper = 0 
              AND entry_order_id = 'dryrun' 
              AND entry_time >= '2026-09-27 19:00:00'
        )
    """))
    
    # Delete trades
    tr_del = s.execute(text(f"""
        DELETE FROM trades
        WHERE user_id = 1 
          AND is_paper = 0 
          AND entry_order_id = 'dryrun' 
          AND entry_time >= '2026-09-27 19:00:00'
    """))

    print(f"Deleted Shadow Signals: {sh_del.rowcount}")
    print(f"Deleted Signal Events: {se_del.rowcount}")
    print(f"Deleted Trades: {tr_del.rowcount}")

    if sh_del.rowcount == 194 and se_del.rowcount == 218 and tr_del.rowcount == 218:
        print("Counts match exactly. COMMITTING...")
        s.commit()
    else:
        print("COUNTS DO NOT MATCH! ROLLBACK!")
        s.rollback()
        exit(1)

    print("\n--- 3. POST-VERIFICATION ---")
    rem_tr = s.execute(synth_trades_query).fetchall()
    print(f"Remaining Synthetic Trades: {len(rem_tr)}")
    
    rem_sh = s.execute(synth_shadows_query).fetchall()
    print(f"Remaining Synthetic Shadows: {len(rem_sh)}")
    
    cohort = s.execute(text("SELECT id, signal_status FROM signal_events WHERE id BETWEEN 220 AND 239")).fetchall()
    print(f"Cohort 220-239 size: {len(cohort)}")
    if len(cohort) == 20:
        print(f"Cohort sample status: {cohort[0].id} -> {cohort[0].signal_status}")
