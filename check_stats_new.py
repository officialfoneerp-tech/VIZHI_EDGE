import sqlite3
import pandas as pd

def main():
    conn = sqlite3.connect('/home/ubuntu/trading-bot/database/tradingbot.db')
    df = pd.read_sql_query("SELECT * FROM trades WHERE is_paper = 1 AND entry_time > '2026-09-20 17:09:00'", conn)
    
    if df.empty:
        print("0 PAPER TRADES")
    else:
        df['pnl'] = pd.to_numeric(df['pnl'], errors='coerce').fillna(0)
        df['fees'] = pd.to_numeric(df['fees'], errors='coerce').fillna(0)
        print(f"TOTAL PAPER TRADES: {len(df)}")
        print(f"Closed: {len(df[df['status'] == 'CLOSED'])}")
        print(f"Open: {len(df[df['status'] == 'OPEN'])}")
        closed = df[df['status'] == 'CLOSED']
        if not closed.empty:
            print(f"Gross P&L: ${closed['pnl'].sum():.2f}")
            print(f"Fees: ${closed['fees'].sum():.2f}")
            print(f"Net P&L: ${(closed['pnl'].sum() - closed['fees'].sum()):.2f}")
        else:
            print("No closed trades yet.")

if __name__ == '__main__':
    main()
