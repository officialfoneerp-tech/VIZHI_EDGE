import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

pha_id = 804
trade_ids = [805, 806, 807, 808, 809, 810, 811, 812, 813, 814, 815, 816, 817, 818, 819, 820]
all_trade_ids = [pha_id] + trade_ids
signal_ids = [455, 456, 457, 458, 459, 460, 461, 462, 463, 464, 466, 467, 468, 469, 470, 471]
shadow_ids = [3]

cohort_ids = list(range(220, 240))

def execute():
    if not os.path.exists('/home/ubuntu/trading-bot/signaldeck_tables_backup.sql'):
        print("Backup missing!")
        return

    with db.get_session() as s:
        # Pre-verify cohort
        pre_cohort = s.execute(text(f"SELECT COUNT(*) FROM trades WHERE id IN ({','.join(map(str, cohort_ids))})")).scalar()
        
        # Transaction
        res_sh = s.execute(text(f"DELETE FROM shadow_signals WHERE id IN ({','.join(map(str, shadow_ids))})"))
        res_se = s.execute(text(f"DELETE FROM signal_events WHERE id IN ({','.join(map(str, signal_ids))})"))
        res_tr = s.execute(text(f"DELETE FROM trades WHERE id IN ({','.join(map(str, all_trade_ids))})"))
        
        counts = {
            'shadows': res_sh.rowcount,
            'signal_events': res_se.rowcount,
            'trades': res_tr.rowcount
        }
        
        if counts['shadows'] == 1 and counts['signal_events'] == 16 and counts['trades'] == 17:
            s.commit()
            print("COMMIT SUCCESSFUL")
        else:
            s.rollback()
            print(f"ROLLBACK. Counts mismatched: {counts}")
            return
            
        # Post-verify cohort
        post_cohort = s.execute(text(f"SELECT COUNT(*) FROM trades WHERE id IN ({','.join(map(str, cohort_ids))})")).scalar()
        print(f"Cohort pre: {pre_cohort}, post: {post_cohort}")
        
        # Post-verify IDs
        tr_remain = s.execute(text(f"SELECT COUNT(*) FROM trades WHERE id IN ({','.join(map(str, all_trade_ids))})")).scalar()
        print(f"Deleted trade IDs remaining: {tr_remain}")

        pre_t = s.execute(text("SELECT COUNT(*) FROM trades")).scalar()
        pre_se = s.execute(text("SELECT COUNT(*) FROM signal_events")).scalar()
        pre_sh = s.execute(text("SELECT COUNT(*) FROM shadow_signals")).scalar()
        
        print(f"Final total trades: {pre_t}")
        print(f"Final total signal_events: {pre_se}")
        print(f"Final total shadow_signals: {pre_sh}")
        print(f"Deleted counts: {counts}")

execute()
