import os as _os
from dotenv import load_dotenv as _load_dotenv
from sqlalchemy.engine import make_url as _make_url
_load_dotenv('/home/ubuntu/trading-bot/.env')
_DB_URL = _os.environ['DATABASE_URL']          # secrets come from .env, never literals
_DB_PASSWORD = _make_url(_DB_URL).password
import pymysql
import pandas as pd
import json
import ccxt
import sys

def main():
    conn = pymysql.connect(host='127.0.0.1', user='signaldeck', password=_DB_PASSWORD, database='signaldeck')
    query = "SELECT * FROM trades WHERE is_paper = 1 AND entry_time >= '2026-09-20 17:09:00' ORDER BY entry_time ASC"
    df = pd.read_sql_query(query, conn)

    live_query = "SELECT id FROM trades WHERE is_paper = 0 AND entry_time >= '2026-09-20 17:09:00'"
    live_df = pd.read_sql_query(live_query, conn)

    exchange = ccxt.binance({'options': {'defaultType': 'future'}})
    tickers = {}

    results = []
    for _, row in df.iterrows():
        meta = {}
        if row['signal_metadata']:
            try:
                meta = json.loads(row['signal_metadata'])
            except Exception as e:
                meta = {"parse_error": str(e), "raw": row['signal_metadata']}
        
        entry_time = pd.to_datetime(row['entry_time'])
        window = "A" if entry_time <= pd.to_datetime("2026-09-21 17:09:00") else "B"
        
        pair = row['pair']
        if row['status'] == 'OPEN' and pair not in tickers:
            try:
                ccxt_symbol = pair.replace('USDT', '/USDT') if '/' not in pair else pair
                tickers[pair] = exchange.fetch_ticker(ccxt_symbol)['last']
            except Exception as e:
                tickers[pair] = 0.0

        current_price = tickers.get(pair, 0.0)
        unrealized = 0.0
        if row['status'] == 'OPEN' and current_price:
            direction = 1 if row['side'] == 'LONG' else -1
            unrealized = (current_price - row['entry_price']) * row['amount'] * direction
        
        results.append({
            'id': row['id'],
            'user_id': row['user_id'],
            'pair': row['pair'],
            'side': row['side'],
            'entry_time': str(row['entry_time']),
            'entry_price': row['entry_price'],
            'amount': row['amount'],
            'stop_loss': row['stop_loss'],
            'take_profit': row['take_profit'],
            'exit_time': str(row['exit_time']) if pd.notnull(row['exit_time']) else None,
            'exit_price': row['exit_price'],
            'exit_reason': row['exit_reason'],
            'pnl': row['pnl'],
            'fees': row['fees'],
            'status': row['status'],
            'meta': meta,
            'window': window,
            'current_price': current_price,
            'unrealized': unrealized
        })
    
    with open("/home/ubuntu/trading-bot/audit_trades.json", "w") as f:
        json.dump({'trades': results, 'live_count': len(live_df)}, f, indent=2)
    print(f"Exported {len(results)} trades.")

if __name__ == '__main__':
    main()
