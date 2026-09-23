import logging

logger = logging.getLogger(__name__)

class ExchangeRules:
    def __init__(self, exchange_handler):
        self.handler = exchange_handler
        self.ex = exchange_handler.exchange

    def get_market_rules(self, symbol):
        try:
            return self.ex.market(symbol)
        except Exception:
            return {}

    def format_price(self, symbol, price):
        try:
            return float(self.ex.price_to_precision(symbol, price))
        except Exception as e:
            logger.warning(f"Failed to format price for {symbol}: {e}")
            return float(price)

    def format_amount(self, symbol, amount):
        try:
            return float(self.ex.amount_to_precision(symbol, amount))
        except Exception as e:
            logger.warning(f"Failed to format amount for {symbol}: {e}")
            return float(amount)

    def validate_amount(self, symbol, amount):
        m = self.get_market_rules(symbol)
        min_amt = float(m.get('limits', {}).get('amount', {}).get('min') or 0)
        if amount < min_amt:
            return False, f"amount {amount} < min {min_amt}"
        return True, ""

    def validate_notional(self, symbol, amount, price):
        m = self.get_market_rules(symbol)
        min_cost = float(m.get('limits', {}).get('cost', {}).get('min') or 0)
        
        # If exchange metadata is missing limits, we do not enforce an arbitrary $5 here
        # (Though we can fallback to config if passed in, we will handle that in caller)
        notional = amount * price
        if min_cost > 0 and notional < min_cost:
            return False, f"notional ${notional:.2f} < min ${min_cost:.2f}", min_cost
        return True, "", min_cost

    def validate_stop_loss(self, side, entry_price, sl_price):
        if not sl_price:
            return True, ""
        if side == 'LONG' and sl_price >= entry_price:
            return False, f"LONG SL {sl_price} must be < entry {entry_price}"
        if side == 'SHORT' and sl_price <= entry_price:
            return False, f"SHORT SL {sl_price} must be > entry {entry_price}"
        return True, ""

    def validate_take_profit(self, side, entry_price, tp_price):
        if not tp_price:
            return True, ""
        if side == 'LONG' and tp_price <= entry_price:
            return False, f"LONG TP {tp_price} must be > entry {entry_price}"
        if side == 'SHORT' and tp_price >= entry_price:
            return False, f"SHORT TP {tp_price} must be < entry {entry_price}"
        return True, ""
