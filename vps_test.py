import os
import yaml
import logging
import time
from dotenv import load_dotenv
import pandas as pd

load_dotenv()
logging.basicConfig(level=logging.ERROR)

from core.exchange_handler import ExchangeHandler
from core.pair_manager import PairManager
from core.indicators import Indicators
from core.notifier import TelegramNotifier

def load_config():
    with open('config.yaml', 'r') as f:
        return yaml.safe_load(f)

def run_tests():
    config = load_config()
    print(f"DRY_RUN_CONFIG: {config.get('dry_run')}")
    
    eh = ExchangeHandler(config)
    print(f"EXCHANGE_ID: {eh.exchange_id}")
    print(f"DRY_RUN_ACTIVE: {eh.dry_run}")
    
    pm = PairManager(eh, config.get('pair_filter', {}))
    pm.refresh()
    pairs = pm.get_tradeable_pairs()
    print(f"PAIRS_DISCOVERED: {len(pairs)}")
    if pairs:
        print(f"TOP_5_PAIRS: {[p['symbol'] for p in pairs[:5]]}")
        print(f"TOP_5_VOLUMES: {[p['volume_24h'] for p in pairs[:5]]}")
        print(f"TOP_5_EXCHANGE_SYMBOLS: {[p['exchange_symbol'] for p in pairs[:5]]}")
        
    test_symbol = pairs[0]['symbol'] if pairs else 'BTC/USDT'
    df = eh.fetch_ohlcv(test_symbol, '1h', limit=250)
    print(f"OHLCV_FETCHED: {df is not None and len(df) > 0}")
    
    ticker = eh.fetch_ticker(test_symbol)
    print(f"TICKER_FETCHED: {ticker is not None}")
    
    if df is not None:
        try:
            df = Indicators.add_all_indicators(df, config['strategy'])
            print(f"RVOL_CALCULATED: {'rvol' in df.columns}")
            if 'rvol' not in df.columns:
                print(f"COLUMNS: {df.columns.tolist()}")
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"RVOL_CALCULATED: False, Error: {e}")
        
    try:
        amt_fmt = eh.rules.format_amount(test_symbol, 1.23456789)
        print(f"FORMAT_AMOUNT: {amt_fmt}")
        
        val_amt, msg_amt = eh.rules.validate_amount(test_symbol, amt_fmt)
        print(f"VALIDATE_AMOUNT: {val_amt}")
        
        val_not, msg_not, _ = eh.rules.validate_notional(test_symbol, amt_fmt, ticker.get('last', 60000) if ticker else 60000)
        print(f"VALIDATE_NOTIONAL: {val_not}")
    except Exception as e:
        print(f"EXCHANGE_RULES_ERROR: {e}")
    
    try:
        mock_row = df.iloc[-1] if df is not None else pd.Series({'close': 60000, 'atr': 100})
        real_price = float(mock_row['close'])
        trade_res = eh.execute_trade('LONG', test_symbol, config.get('risk', {}), mock_row, stop_loss=real_price*0.9, take_profit=real_price*1.2)
        print(f"PAPER_EXECUTION_RESULT: {trade_res is not None and trade_res.get('is_paper') == True}")
        if not (trade_res is not None and trade_res.get('is_paper') == True):
            print(f"TRADE_RES: {trade_res}")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"PAPER_EXECUTION_ERROR: {e}")
    
    try:
        notifier = TelegramNotifier(config, exchange=eh)
        print(f"TELEGRAM_ENABLED: {notifier.enabled}")
    except Exception as e:
        print(f"TELEGRAM_ERROR: {e}")

if __name__ == '__main__':
    run_tests()
