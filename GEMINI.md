# Trading Bot Architecture Rules (Crypto Futures)

This rulefile documents critical architectural decisions and edge cases discovered while making this trading bot production-ready. Always adhere to these constraints when modifying the codebase.

## 1. Strategy Isolation & Duck-Typing
The bot uses multiple signal generators (e.g., `SMCStrategy`, `SupplyDemand`) that run through a shared execution engine (`sd_mod.run_live`, `sd_mod.run_paper`). 
- **Rule**: Strategies must remain strictly isolated. They are responsible *only* for signal generation and tracking their own in-memory signal state (`_last_bar`, `_cooldown`, `_zone_fills`). 
- **Rule**: Never leak state between strategies. Each strategy object is instantiated globally and must handle its own state tracking per `(user_id, pair)`.

## 2. Database & Serialization (`zone_key`)
SQLite and MySQL databases handle serialization differently. 
- **Rule**: NEVER use Python `tuple`s for database identifiers like `zone_key`. When stored in the DB and retrieved, tuples become stringified `"(val1, val2)"`, breaking idempotency checks (like `max_fills_per_zone`).
- **Standard**: Always format `zone_key` as a string: `{user_id}_{pair}_{STRATEGY_PREFIX}_{z['type']}_{z['born_ts']}`.

## 3. Binance API Quirks (TP/SL Brackets)
When querying open orders to verify existing brackets, be aware of Binance's specific API fields.
- **Rule**: On Binance USDT-M Futures, `TAKE_PROFIT_MARKET` orders *also* carry a `stopPrice` field. 
- **Standard**: Always check if an order is a Take Profit (e.g., contains `take_profit`, `limit`) *before* checking if it has a `stopPrice` to classify it as a Stop Loss. Otherwise, TP orders will masquerade as SL orders and break bracket management.

## 4. Strategy Switching & Orphaned Positions
When a user switches their active strategy, the bot must not abandon open positions from the old strategy.
- **Rule**: Active loops must query `db.get_open_trades()` across *all* active strategies for a user, not just the currently selected one.
- **Standard**: Run retiring strategies in a `can_enter=False` mode (managing existing trades, opening no new ones) rather than skipping their execution branch entirely.

## 5. Legacy Code Warning
- **Rule**: `mean_reversion` and `momentum` strategies, along with `_ScopedDB` and `RiskManager`, have been completely deprecated and removed from the core loop. Do not attempt to re-integrate them or rely on them for live trading paths. Stick to `SMC` and `SupplyDemand`.
