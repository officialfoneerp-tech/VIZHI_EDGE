"""Full database audit for the 3-account architecture migration."""
import os
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

print("=" * 70)
print("FULL DATABASE AUDIT")
print("=" * 70)

# 1. All users
print("\n--- ALL USER ACCOUNTS ---")
users = session.execute(text(
    "SELECT id, email, name, role, status, telegram_chat_id FROM users ORDER BY id"
)).fetchall()
for u in users:
    print(f"  ID={u.id} | Email={u.email} | Name={u.name} | Role={u.role} | Status={u.status} | TG={u.telegram_chat_id}")

# 2. User settings (strategy assignment)
print("\n--- USER SETTINGS ---")
settings = session.execute(text(
    "SELECT user_id, strategy_mode, bot_enabled, paper_mode, health_status FROM user_settings ORDER BY user_id"
)).fetchall()
for s in settings:
    print(f"  UserID={s.user_id} | Strategy={s.strategy_mode} | BotEnabled={s.bot_enabled} | Paper={s.paper_mode} | Health={s.health_status}")

# 3. Trades per user
print("\n--- TRADES PER USER ---")
trade_counts = session.execute(text(
    "SELECT user_id, strategy, count(*) as cnt, "
    "SUM(CASE WHEN status='OPEN' THEN 1 ELSE 0 END) as open_cnt, "
    "SUM(CASE WHEN status='CLOSED' THEN 1 ELSE 0 END) as closed_cnt, "
    "SUM(CASE WHEN status='CLOSED' AND pnl > 0 THEN 1 ELSE 0 END) as wins, "
    "SUM(CASE WHEN status='CLOSED' AND pnl <= 0 THEN 1 ELSE 0 END) as losses "
    "FROM trades GROUP BY user_id, strategy ORDER BY user_id, strategy"
)).fetchall()
for t in trade_counts:
    print(f"  UserID={t.user_id} | Strategy={t.strategy} | Total={t.cnt} | Open={t.open_cnt} | Closed={t.closed_cnt} | Wins={t.wins} | Losses={t.losses}")

# 4. Signal events per user
print("\n--- SIGNAL EVENTS PER USER ---")
sig_counts = session.execute(text(
    "SELECT user_id, count(*) as cnt FROM signal_events GROUP BY user_id ORDER BY user_id"
)).fetchall()
for s in sig_counts:
    print(f"  UserID={s.user_id} | Signals={s.cnt}")

# 5. All closed trades with details for the 14-trade audit
print("\n--- ALL CLOSED TRADES (FOR AUDIT) ---")
closed = session.execute(text(
    "SELECT id, user_id, pair, side, strategy, entry_price, exit_price, "
    "stop_loss, take_profit, pnl, exit_reason, signal_score, signal_metadata, "
    "entry_time, exit_time, is_paper, original_stop_loss, fees, amount "
    "FROM trades WHERE status='CLOSED' "
    "ORDER BY exit_time DESC"
)).fetchall()
print(f"  Found {len(closed)} closed trades total")
for t in closed:
    rr = None
    if t.stop_loss and t.entry_price and t.take_profit:
        risk = abs(t.entry_price - t.stop_loss)
        reward = abs(t.take_profit - t.entry_price)
        if risk > 0:
            rr = round(reward / risk, 2)
    print(f"  #{t.id} | U{t.user_id} | {t.pair} {t.side} | Strat={t.strategy} | "
          f"Entry={t.entry_price} | Exit={t.exit_price} | SL={t.stop_loss} | TP={t.take_profit} | "
          f"PnL={t.pnl} | Reason={t.exit_reason} | Score={t.signal_score} | Fees={t.fees} | R:R={rr} | "
          f"EntryTime={t.entry_time} | ExitTime={t.exit_time}")

# 6. All open trades
print("\n--- ALL OPEN TRADES ---")
open_trades = session.execute(text(
    "SELECT id, user_id, pair, side, strategy, entry_price, "
    "stop_loss, take_profit, entry_time, is_paper, amount, signal_metadata "
    "FROM trades WHERE status='OPEN' "
    "ORDER BY entry_time DESC"
)).fetchall()
print(f"  Found {len(open_trades)} open trades")
for t in open_trades:
    print(f"  #{t.id} | U{t.user_id} | {t.pair} {t.side} | Strat={t.strategy} | "
          f"Entry={t.entry_price} | SL={t.stop_loss} | TP={t.take_profit} | "
          f"EntryTime={t.entry_time} | Paper={t.is_paper}")

# 7. Real order count
print("\n--- REAL ORDER COUNT ---")
real = session.execute(text("SELECT count(*) FROM trades WHERE is_paper = 0")).scalar()
print(f"  Real orders in DB: {real}")

# 8. Bot state
print("\n--- BOT STATE ---")
for key in ['dry_run', 'last_heartbeat', 'pair_count']:
    val = session.execute(text("SELECT value FROM bot_state WHERE `key` = :k"), {"k": key}).scalar()
    print(f"  {key} = {val}")

session.close()
print("\n" + "=" * 70)
print("AUDIT COMPLETE")
print("=" * 70)
