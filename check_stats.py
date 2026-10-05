import sqlite3
import pandas as pd
import json

def main():
    conn = sqlite3.connect('/home/ubuntu/trading-bot/database/tradingbot.db')
    
    # TRADES
    df = pd.read_sql_query("SELECT * FROM trades WHERE is_paper = 1 AND entry_time > '2026-09-19 18:45:00'", conn)
    print(f"--- TRADES ---")
    print(f"Total: {len(df)}")
    
    if not df.empty:
        df['pnl'] = pd.to_numeric(df['pnl'], errors='coerce').fillna(0)
        df['fees'] = pd.to_numeric(df['fees'], errors='coerce').fillna(0)
        
        print(f"Closed: {len(df[df['status'] == 'CLOSED'])}")
        print(f"Open: {len(df[df['status'] == 'OPEN'])}")
        print(f"LONGs: {len(df[df['side'] == 'LONG'])}")
        print(f"SHORTs: {len(df[df['side'] == 'SHORT'])}")
        
        closed = df[df['status'] == 'CLOSED']
        if not closed.empty:
            winners = closed[closed['pnl'] > 0]
            losers = closed[closed['pnl'] < 0]
            print(f"TP Exits: {len(closed[closed['exit_reason'].str.contains('TP|TAKE_PROFIT', na=False)])}")
            print(f"SL Exits: {len(closed[closed['exit_reason'].str.contains('SL|STOP_LOSS', na=False)])}")
            print(f"Gross P&L: ${closed['pnl'].sum():.2f}")
            print(f"Fees: ${closed['fees'].sum():.2f}")
            print(f"Net P&L: ${(closed['pnl'].sum() - closed['fees'].sum()):.2f}")
            print(f"Win Rate: {(len(winners)/len(closed))*100:.1f}%")
            if not winners.empty: print(f"Largest Win: ${winners['pnl'].max():.2f}")
            if not losers.empty: print(f"Largest Loss: ${losers['pnl'].min():.2f}")
    
    # SAFETY
    print(f"--- SAFETY ---")
    df_live = pd.read_sql_query("SELECT * FROM trades WHERE is_paper = 0 AND entry_time > '2026-09-19 18:45:00'", conn)
    print(f"Real Orders: {len(df_live)}")

    # LOGS
    import subprocess
    print("--- LOGS ---")
    # count discoveries
    try:
        disc = subprocess.check_output("journalctl -u tradingbot --since '2026-09-19 18:45:00' | grep 'PairManager: Refreshed pairs' | tail -n 1", shell=True).decode()
        print(disc.strip())
    except: pass
    
    try:
        errs = subprocess.check_output("journalctl -u tradingbot --since '2026-09-19 18:45:00' | grep -i 'error' | wc -l", shell=True).decode()
        print(f"Error count: {errs.strip()}")
    except: pass
    
    try:
        rejections = subprocess.check_output("journalctl -u tradingbot --since '2026-09-19 18:45:00' | grep 'RVOL' | wc -l", shell=True).decode()
        print(f"RVOL rejects: {rejections.strip()}")
    except: pass

if __name__ == '__main__':
    main()
