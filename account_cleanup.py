"""Backup and cleanup accounts for 3-strategy architecture."""
import os
import json
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

print("--- 1. BACKUP ACCOUNTS ---")
users = session.execute(text("SELECT * FROM users")).fetchall()
settings = session.execute(text("SELECT * FROM user_settings")).fetchall()
with open('/home/ubuntu/users_backup.json', 'w') as f:
    json.dump({'users': [dict(u._mapping) for u in users], 'settings': [dict(s._mapping) for s in settings]}, f, default=str)
print("Accounts backed up to /home/ubuntu/users_backup.json")

print("\n--- 2. CLEANUP ACCOUNTS ---")
TARGET_USERS = {
    1: 'supply_demand',
    21: 'supply_demand_v2',
    23: 'supply_demand_pro'
}

# Update the target users
for uid, strat in TARGET_USERS.items():
    session.execute(text("UPDATE user_settings SET strategy_mode=:strat, bot_enabled=1 WHERE user_id=:uid"), {"strat": strat, "uid": uid})
    session.execute(text("UPDATE users SET status='active' WHERE id=:uid"), {"uid": uid})
    print(f"Set target user {uid} to strategy {strat}")

# Archive others
archived_count = 0
for u in users:
    uid = u.id
    if uid not in TARGET_USERS:
        session.execute(text("UPDATE users SET status='suspended' WHERE id=:uid"), {"uid": uid})
        session.execute(text("UPDATE user_settings SET bot_enabled=0 WHERE user_id=:uid"), {"uid": uid})
        
        # Close any open trades for this archived user
        session.execute(text(
            "UPDATE trades SET status='CLOSED', exit_reason='ACCOUNT_ARCHIVED', exit_time=NOW() "
            "WHERE user_id=:uid AND status='OPEN'"
        ), {"uid": uid})
        
        archived_count += 1
        print(f"Archived user {uid} ({u.email})")

session.commit()
print(f"\nSuccessfully archived {archived_count} users. Exactly 3 active trading accounts remain.")

print("\n--- 3. ADD SCHEMA FOR DEDUPLICATION ---")
try:
    session.execute(text("ALTER TABLE signal_events ADD COLUMN source_candle_time DATETIME NULL"))
    session.commit()
    print("Added source_candle_time to signal_events")
except Exception as e:
    print(f"Schema update skipped/error (might already exist): {e}")

try:
    session.execute(text("ALTER TABLE signal_events ADD COLUMN shadow_quality_score FLOAT NULL"))
    session.execute(text("ALTER TABLE signal_events ADD COLUMN shadow_quality_status VARCHAR(16) NULL"))
    session.execute(text("ALTER TABLE signal_events ADD COLUMN shadow_reject_reason VARCHAR(255) NULL"))
    session.commit()
    print("Added shadow quality columns to signal_events")
except Exception as e:
    print(f"Schema shadow update skipped/error: {e}")

session.close()
