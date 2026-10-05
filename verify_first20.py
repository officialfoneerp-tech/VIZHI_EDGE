import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
START_TIME_UTC = "2026-09-24 13:43:52"

signals = session.execute(text(
    "SELECT s.*, t.status as trade_status "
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

ids = [s['id'] for s in first_20]
print(f"IDs of first 20: {ids}")

resolved = 0
open_trades = 0
paper_created = 0
native_rejection = 0

for s in first_20:
    if s['trade_id'] is not None:
        paper_created += 1
        if s['trade_status'] == 'OPEN':
            open_trades += 1
        else:
            resolved += 1
    else:
        native_rejection += 1
        resolved += 1

print(f"Resolved: {resolved}")
print(f"Unresolved/Open: {open_trades}")
print(f"Paper Created: {paper_created}")
print(f"Native Rejection (No Trade): {native_rejection}")
