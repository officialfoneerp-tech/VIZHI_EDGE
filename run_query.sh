sqlite3 /home/ubuntu/trading-bot/database/tradingbot.db SELECT COUNT(1), SUM(realized_pnl) FROM trades WHERE is_paper = 1;
