import os
import json
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
start = '2026-09-24 13:43:52'

q = text("""
SELECT s.*, t.status as trade_status, t.pnl, t.fees, t.exit_reason 
FROM signal_events s 
LEFT JOIN trades t ON s.trade_id = t.id 
WHERE s.timestamp >= :start
ORDER BY s.timestamp ASC
""")

signals = session.execute(q, {"start": start}).fetchall()
unique = {}
for r in signals:
    key = f"{r.user_id}_{r.symbol}_{r.strategy}_{r.side}_{r.source_candle_time}"
    if key not in unique:
        unique[key] = dict(r._mapping)

u_list = list(unique.values())
collected = len(u_list)
resolved = 0
unresolved = 0
accepted_shadow = 0
reject_shadow = 0
paper_created = 0
paper_closed = 0

for s in u_list:
    if s['shadow_quality_status'] in ('HIGH', 'OK', 'ACCEPTED'):
        accepted_shadow += 1
    elif s['shadow_quality_status'] == 'REJECTED':
        reject_shadow += 1
        
    if s['trade_id'] is not None:
        paper_created += 1
        if s['trade_status'] == 'CLOSED':
            paper_closed += 1
            resolved += 1
        else:
            unresolved += 1
    else:
        resolved += 1 # No trade = immediately resolved

last_sig = u_list[-1]['timestamp'] if u_list else None

print(f"unique_collected: {collected}")
print(f"resolved: {resolved}")
print(f"unresolved: {unresolved}")
print(f"accepted_shadow: {accepted_shadow}")
print(f"reject_shadow: {reject_shadow}")
print(f"paper_created: {paper_created}")
print(f"paper_closed: {paper_closed}")
print(f"last_timestamp: {last_sig}")
