import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

with db.get_session() as s:
    print("--- 1. EXACT IDs ---")
    pha_id = 804
    trade_ids = [805, 806, 807, 808, 809, 810, 811, 812, 813, 814, 815, 816, 817, 818, 819, 820]
    signal_ids = [455, 456, 457, 458, 459, 460, 461, 462, 463, 464, 466, 467, 468, 469, 470, 471]
    shadow_ids = [3]

    print("\n--- 2. SYNTHETIC TRADES ---")
    all_trade_ids = [pha_id] + trade_ids
    trades = s.execute(text(f"SELECT id, user_id, pair, strategy, is_paper, status, entry_time, exit_reason, entry_order_id, stop_order_id, tp_order_id FROM trades WHERE id IN ({','.join(map(str, all_trade_ids))})")).fetchall()
    for t in trades:
        print(f"{t.id} | U{t.user_id} | {t.pair} | {t.strategy} | paper={t.is_paper} | {t.status} | {t.entry_time} | {t.exit_reason} | {t.entry_order_id}/{t.stop_order_id}/{t.tp_order_id}")

    print("\n--- 3. PROOF ---")
    cohort = s.execute(text("SELECT id FROM trades WHERE id IN (220, 221, 222, 223, 224, 225, 226, 227, 228, 229, 230, 231, 232, 233, 234, 235, 236, 237, 238, 239)")).fetchall()
    print(f"Cohort IDs exist: {len(cohort)}")
    overlap = set(all_trade_ids) & set([c.id for c in cohort])
    print(f"Overlap with synthetic trades: {overlap}")
    
    # Are there any REAL live trades for User 1 in trades?
    real = s.execute(text(f"SELECT id FROM trades WHERE user_id=1 AND is_paper=0 AND id NOT IN ({','.join(map(str, all_trade_ids))})")).fetchall()
    print(f"Other User 1 Live Trades: {len(real)}")

    print("\n--- 5. DEPENDENCY AUDIT ---")
    print("Checking if any signal_events reference these trades...")
    sig_refs = s.execute(text(f"SELECT id FROM signal_events WHERE trade_id IN ({','.join(map(str, all_trade_ids))})")).fetchall()
    print(f"signal_events with trade_id in mock list: {[r.id for r in sig_refs]}")

    print("\n--- 9. PRE/POST COUNTS ---")
    pre_t = s.execute(text("SELECT COUNT(*) FROM trades")).scalar()
    pre_se = s.execute(text("SELECT COUNT(*) FROM signal_events")).scalar()
    pre_sh = s.execute(text("SELECT COUNT(*) FROM shadow_signals")).scalar()
    
    print(f"Trades: {pre_t} -> {pre_t - len(all_trade_ids)}")
    print(f"Signal_events: {pre_se} -> {pre_se - len(signal_ids)}")
    print(f"Shadows: {pre_sh} -> {pre_sh - len(shadow_ids)}")

