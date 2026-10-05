import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text
import subprocess
import json

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

# Check 1: 5 most recently CLOSED paper trades for User 1
print("--- CHECK 1: 5 RECENT CLOSED TRADES FOR USER 1 ---")
q1 = text("""
SELECT id, pair, side, strategy, entry_price, exit_price, status, exit_reason, pnl, exit_time
FROM trades
WHERE user_id = 1 AND status = 'CLOSED' AND is_paper = 1
ORDER BY exit_time DESC
LIMIT 5
""")
closed_trades = session.execute(q1).fetchall()
for t in closed_trades:
    print(dict(t._mapping))

# Check 2: Signal events mapping
print("\n--- CHECK 2: SIGNAL EVENTS MAPPING ---")
trade_ids = [t.id for t in closed_trades]
if trade_ids:
    q2 = text(f"SELECT id, trade_id, symbol, signal_status, shadow_quality_status FROM signal_events WHERE trade_id IN ({','.join(map(str, trade_ids))})")
    mapped_signals = session.execute(q2).fetchall()
    for s in mapped_signals:
        print(dict(s._mapping))
else:
    print("No closed trades found.")

# Check 3: Dashboard Closed Trades Query
print("\n--- CHECK 3: DASHBOARD QUERY EQUIVALENT ---")
# The dashboard uses get_trades(uid) or similar
q3 = text("""
SELECT COUNT(*) FROM trades WHERE user_id = 1 AND status = 'CLOSED' AND is_paper = 1
""")
count = session.execute(q3).scalar()
print(f"Total closed paper trades for User 1: {count}")

# Check 4: Shadow Batch Cohort
print("\n--- CHECK 4: SHADOW BATCH (220-239) ---")
START_TIME_UTC = "2026-09-24 13:43:52"
signals = session.execute(text(
    "SELECT s.*, t.status as trade_status, t.id as t_id "
    "FROM signal_events s "
    "LEFT JOIN trades t ON s.trade_id = t.id "
    "WHERE s.timestamp >= :start_time "
    "ORDER BY s.timestamp ASC"
), {"start_time": START_TIME_UTC}).fetchall()

unique_signals = {}
for r in signals:
    key = f"{r.user_id}_{r.symbol}_{r.strategy}_{r.side}_{r.source_candle_time}"
    if key not in unique_signals:
        unique_signals[key] = dict(r._mapping)

first_20 = list(unique_signals.values())[:20]

resolved = 0
open_trades = 0
for s in first_20:
    if s['trade_id'] is not None:
        if s['trade_status'] == 'OPEN':
            open_trades += 1
        else:
            resolved += 1
    else:
        resolved += 1

print(f"Resolved: {resolved} / 20")
print(f"Unresolved/Open: {open_trades} / 20")
affected = [s for s in first_20 if s['trade_id'] in trade_ids]
if affected:
    print("Admin trades in first-20 cohort:")
    for a in affected:
        print(f"Signal ID {a['id']} -> Trade ID {a['trade_id']}")
else:
    print("None of these 5 admin trades are in the original first-20 cohort.")

print("\n--- CHECK 6: SERVICE STATUS ---")
try:
    tb = subprocess.check_output(["sudo", "systemctl", "is-active", "tradingbot"]).decode().strip()
    sb = subprocess.check_output(["sudo", "systemctl", "is-active", "shadow-batch"]).decode().strip()
    print(f"tradingbot: {tb}")
    print(f"shadow-batch: {sb}")
except Exception as e:
    print(e)
