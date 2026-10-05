import os
import sys
import json
import time
from datetime import datetime, timezone
from dotenv import load_dotenv

# Set the start time
START_TIME_UTC = "2026-09-24 13:43:52"

load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text
from core.notifier import TelegramNotifier

def send_telegram(msg):
    # Use the existing notifier
    notifier = TelegramNotifier()
    notifier.send_message(msg)
    import time
    time.sleep(2)

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

def check_batch():
    try:
        signals = session.execute(text(
            "SELECT s.*, t.status as trade_status, t.pnl, t.fees, t.exit_reason "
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
        
        count = len(unique_signals)
        print(f"Total Unique Signals so far: {count}")
        
        if count < 20:
            return False, "Waiting for 20 unique signals", None
            
        first_20 = list(unique_signals.values())[:20]
        
        pending_trades = 0
        for s in first_20:
            if s['trade_id'] is not None and s['trade_status'] == 'OPEN':
                pending_trades += 1
                
        print(f"Pending Trades to close: {pending_trades}")
        if pending_trades > 0:
            return False, f"Waiting for {pending_trades} trades to close", None
            
        with open('/home/ubuntu/shadow_batch_data.json', 'w') as f:
            json.dump(first_20, f, default=str)
            
        return True, "READY", first_20
    except Exception as e:
        print(f"ERROR: {e}")
        return False, str(e), None
    finally:
        session.close()

def generate_report(first_20):
    accepted_shadow = 0
    reject_shadow = 0
    paper_created = 0
    paper_wins = 0
    paper_losses = 0
    net_pnl = 0.0

    for s in first_20:
        if s['shadow_quality_status'] in ('HIGH', 'OK', 'ACCEPTED'):
            accepted_shadow += 1
        elif s['shadow_quality_status'] == 'REJECTED':
            reject_shadow += 1
            
        if s['trade_id'] is not None:
            paper_created += 1
            if s['pnl'] is not None:
                net_pnl += float(s['pnl'])
                if float(s['pnl']) > 0:
                    paper_wins += 1
                else:
                    paper_losses += 1

    report = (
        "✅ <b>SHADOW BATCH COMPLETE</b>\n\n"
        "<b>20-Signal Deterministic Report:</b>\n"
        f"- Unique Signals Processed: 20\n"
        f"- Would Accept by Shadow: {accepted_shadow}\n"
        f"- Would Reject by Shadow: {reject_shadow}\n"
        f"- Actual Paper Trades Executed: {paper_created}\n"
        f"- Paper Wins: {paper_wins}\n"
        f"- Paper Losses: {paper_losses}\n"
        f"- Total PnL on these 20: ${net_pnl:.2f}\n\n"
        "All trades have completed their lifecycle. AI may now be engaged to analyze these final deterministic DB metrics."
    )
    return report

if __name__ == "__main__":
    send_telegram("🚀 <b>Shadow Daemon Restarted</b>\n\nThe 20-signal batch tracker is active and waiting for the batch to resolve.")
    while True:
        is_ready, msg, data = check_batch()
        if is_ready:
            report = generate_report(data)
            send_telegram(report)
            import sys
            sys.exit(0)
        import time
        time.sleep(300) # 5 minutes
