import os
import yaml
from datetime import datetime, timedelta
from dotenv import load_dotenv
from sqlalchemy import text
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

live_switch = "2026-09-26 18:32:50"
live_start_dt = datetime.strptime(live_switch, '%Y-%m-%d %H:%M:%S')
paper_start_dt = live_start_dt - timedelta(hours=24)
paper_start = paper_start_dt.strftime('%Y-%m-%d %H:%M:%S')
now_dt = datetime.utcnow()
live_end = now_dt.strftime('%Y-%m-%d %H:%M:%S')

def get_stats(start, end):
    with db.get_session() as s:
        # signal_events
        signals = s.execute(text(f"SELECT * FROM signal_events WHERE user_id=1 AND timestamp >= '{start}' AND timestamp < '{end}' ORDER BY id ASC")).fetchall()
        
        # trades
        trades = s.execute(text(f"SELECT * FROM trades WHERE user_id=1 AND entry_time >= '{start}' AND entry_time < '{end}' ORDER BY id ASC")).fetchall()
        
    raw_signals = len(signals)
    accepted = len([s for s in signals if s.signal_status == 'ACCEPTED'])
    rvol_rej = len([s for s in signals if s.signal_status == 'REJECTED' and 'RVOL' in str(s.rejection_reason)])
    native_rej = len([s for s in signals if s.signal_status == 'REJECTED' and 'RVOL' not in str(s.rejection_reason)])
    shadow_q = len([s for s in signals if s.shadow_quality_status is not None])
    
    trade_count = len(trades)
    open_trades = len([t for t in trades if t.status == 'OPEN'])
    closed_trades = len([t for t in trades if t.status == 'CLOSED'])
    
    return {
        'raw_signals': raw_signals,
        'accepted': accepted,
        'rvol_rej': rvol_rej,
        'native_rej': native_rej,
        'shadow_q': shadow_q,
        'trade_count': trade_count,
        'open_trades': open_trades,
        'closed_trades': closed_trades,
        'signals_data': [(sig.id, sig.symbol, sig.timestamp) for sig in signals]
    }

print("=== PAPER PERIOD ===")
paper_stats = get_stats(paper_start, live_switch)
for k, v in paper_stats.items():
    if k != 'signals_data':
        print(f"{k}: {v}")
print(f"Signals: {paper_stats['signals_data']}")

print("\n=== LIVE PERIOD ===")
live_stats = get_stats(live_switch, live_end)
for k, v in live_stats.items():
    if k != 'signals_data':
        print(f"{k}: {v}")
print(f"Signals: {live_stats['signals_data']}")

