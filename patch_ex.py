#!/usr/bin/env python3
import os

path = '/home/ubuntu/trading-bot/core/exchange_handler.py'
with open(path, 'r') as f:
    content = f.read()

# Add new methods before get_balance
new_methods = """
    def get_actual_balance(self, currency='USDT'):
        \"\"\"Always fetches real available balance from exchange, ignoring dry_run flag.
        Used strictly for dashboard display, NOT for trading logic.\"\"\"
        try:
            balance = self.exchange.fetch_balance()
            free = balance.get('free', {}).get(currency)
            if free is None:
                free = balance.get('info', {}).get('availableBalance')
            return self._num(free)
        except Exception as e:
            logger.error(f"Error fetching actual balance: {e}")
            raise

    def get_actual_wallet_balance(self, currency='USDT'):
        \"\"\"Always fetches real wallet equity from exchange, ignoring dry_run flag.
        Used strictly for dashboard display, NOT for trading logic.\"\"\"
        try:
            balance = self.exchange.fetch_balance()
            if self.exchange_id == 'binance':
                wallet = balance.get('info', {}).get('totalWalletBalance')
                if wallet not in (None, ''):
                    return self._num(wallet)
            
            # Fallback
            total = balance.get('total', {}).get(currency)
            if total is None:
                total = balance.get('info', {}).get('totalWalletBalance')
            return self._num(total)
        except Exception as e:
            logger.error(f"Error fetching actual wallet balance: {e}")
            raise
"""

if 'def get_actual_wallet_balance' not in content:
    content = content.replace("    def get_balance(self, currency='USDT'):", new_methods + "\n    def get_balance(self, currency='USDT'):")
    with open(path, 'w') as f:
        f.write(content)
    print("Added actual balance methods to exchange_handler.py")
else:
    print("Methods already exist in exchange_handler.py")
