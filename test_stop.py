import os
import json
import logging
import sys

if os.getenv('RUN_REAL_EXCHANGE_TEST') != '1':
    print("Refusing to place a real Binance futures order. Set RUN_REAL_EXCHANGE_TEST=1 to run this manual test.")
    sys.exit(0)

from dotenv import load_dotenv
import ccxt

load_dotenv(os.path.join(os.path.expanduser('~'), 'trading-bot', '.env'))

# We assume standard setup
api_key = os.getenv('BINANCE_API_KEY')
api_secret = os.getenv('BINANCE_API_SECRET')

exchange = ccxt.binance({
    'apiKey': api_key,
    'secret': api_secret,
    'enableRateLimit': True,
    'options': {
        'defaultType': 'future',
    }
})

print("Testing Algo Order placement...")
symbol = 'TRX/USDT'
market_id = exchange.market_id(symbol)

req = {
    'symbol': market_id,
    'side': 'SELL',
    'type': 'STOP_MARKET',
    'stopPrice': 0.10,  # some low price
    'closePosition': 'true'
}

try:
    res = exchange.fapiPrivatePostAlgoOrder(req)
    print("SUCCESS: Algo Order placed!")
    print(res)
except Exception as e:
    print(f"FAILED Algo Order: {e}")

