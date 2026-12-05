import math
import os
import time
import ccxt
import pandas as pd
import logging
import threading

logger = logging.getLogger(__name__)

def margin_leverage_for(exchange):
    """Leverage a paper position's margin is worked out at.

    The single implementation used by both the live engine and the
    paper-forward tool: the figure ``run_live``/``calculate_position_size``
    reads for its own margin check. Unknown or unusable -> 1, the strictest
    (the largest margin requirement), never a guessed 10x.
    """
    try:
        value = max(float(exchange._calculate_dynamic_leverage(None)), 1.0)
    except Exception:
        return 1.0
    return value if math.isfinite(value) else 1.0


class ExchangeHandler:
    def __init__(self, config, api_key=None, api_secret=None, user_id=None,
                 allow_env_fallback=True, client_class=None):
        """`api_key`/`api_secret` are already-decrypted credentials for a
        specific user. When omitted the handler falls back to the platform
        credentials in .env (single-user / owner mode).

        Pass `allow_env_fallback=False` when the caller must NEVER act as the
        platform owner — a paper runtime for a user who has no key of their
        own. Without it, handing in empty credentials silently produces a
        client authenticated as the OWNER, which is the exact opposite of what
        such a caller is asking for.

        `client_class` replaces the ccxt class looked up by exchange id (the
        dashboard passes its own ccxt reference); default behaviour is
        unchanged.
        """
        self.config = config
        self.user_id = user_id
        self.exchange_id = config.get('exchange', 'binance')
        self.dry_run = config.get('dry_run', True)
        self.market_type = config.get('market_type', 'spot')
        self.leverage_config = config.get('risk', {}).get('leverage', {'default': 10})
        self.margin_mode = config.get('risk', {}).get('margin_mode', 'isolated')
        self._leverage_cache = {}  # Tracks leverage set per symbol
        self._ohlcv_cache = {}     # (symbol, timeframe) -> (fetched_at, df)
        self._ohlcv_lock = threading.Lock()   # thread-safe cache access
        self._ohlcv_paused_until = 0.0   # market data paused after a 429 (see fetch_ohlcv)
        self._positions_cache = None   # (fetched_at, [positions])
        self.public_only = False       # set below when credentials are refused

        exchange_class = client_class or getattr(ccxt, self.exchange_id)

        if api_key and api_secret:
            api_key, secret = api_key, api_secret
        elif allow_env_fallback:
            raw_api_key = os.getenv(f"{self.exchange_id.upper()}_API_KEY")
            raw_secret = os.getenv(f"{self.exchange_id.upper()}_API_SECRET")
            from core.config_writer import ConfigWriter
            cw = ConfigWriter()
            api_key = cw.decrypt_secret(raw_api_key) if raw_api_key else None
            secret = cw.decrypt_secret(raw_secret) if raw_secret else None
        else:
            api_key = secret = None
            self.public_only = True
            logger.info(f"[user {user_id}] exchange client is PUBLIC DATA ONLY "
                        f"— no credentials, cannot place or read orders")

        # CCXT defaultType for perpetuals is typically 'swap', but Binance expects 'future'
        if self.market_type == 'futures':
            ccxt_market_type = 'future' if self.exchange_id == 'binance' else 'swap'
        else:
            ccxt_market_type = self.market_type

        self.exchange = exchange_class({
            'apiKey': api_key,
            'secret': secret,
            'enableRateLimit': True,
            'options': {'defaultType': ccxt_market_type}
        })

        if config.get('use_testnet', False):
            self.exchange.set_sandbox_mode(True)
            logger.info(f"Enabled {self.exchange_id} Sandbox / Testnet mode.")

        # One-way position mode is no longer forced here: constructing a
        # handler must not write to the account (the dashboard builds them
        # just to read balances). The trading engine calls
        # ensure_one_way_position_mode() explicitly where it creates its
        # clients - see main.py and UserRuntime.

        if not self.dry_run and not self.public_only:
            try:
                self.exchange.check_required_credentials()
                mode_label = "TESTNET" if config.get('use_testnet', False) else "LIVE"
                who = f" [user {user_id}]" if user_id else ""
                logger.info(f"Connected to {self.exchange_id} ({mode_label} MODE - {self.market_type.upper()}){who}")
            except Exception as e:
                logger.error(f"Failed to authenticate: {e}. Bot will stay idle until valid keys are set via Dashboard.")
        else:
            logger.info(f"Initialized {self.exchange_id} in DRY RUN mode ({self.market_type.upper()}).")

        from core.exchange_rules import ExchangeRules
        self.rules = ExchangeRules(self)

    def ensure_one_way_position_mode(self):
        """Force Binance futures One-way position mode (prevents Hedge Mode
        API errors -4061). Same call, same conditions and same error handling
        as the constructor used to run - plus it is skipped when the client has
        no credentials (the call could only fail with 'requires apiKey').
        Engine-only: the dashboard never calls this."""
        if not (self.market_type == 'futures' and not self.dry_run and self.exchange_id == 'binance'):
            return
        if self.public_only or not getattr(self.exchange, 'apiKey', None):
            return
        try:
            self.exchange.set_position_mode(False)  # False = One-way mode
            logger.info("Position mode set to One-way (non-hedge).")
        except Exception as e:
            err_msg = str(e)
            if "-4059" not in err_msg and "No need to change" not in err_msg:
                logger.warning(f"Could not set position mode (may already be correct): {e}")

    def close(self):
        """Close the underlying HTTP session to prevent CLOSE-WAIT socket leaks."""
        if hasattr(self, 'exchange'):
            try:
                # ccxt sync version uses requests.Session
                if hasattr(self.exchange, 'session') and self.exchange.session:
                    self.exchange.session.close()
            except Exception as e:
                logger.debug(f"Error closing exchange session: {e}")

    # ──────────────────────────────────────────────
    # Futures-Specific Setup
    # ──────────────────────────────────────────────
    def setup_futures_symbol(self, symbol, atr_pct=None):
        """Set leverage and margin mode for a futures symbol.
        Re-evaluates leverage if ATR regime has shifted.
        Returns True if leverage is confirmed, False if setup failed."""
        if self.market_type != 'futures' or self.dry_run:
            return True

        leverage = self._calculate_dynamic_leverage(atr_pct)

        # Skip API call if leverage is already set to this exact value
        if self._leverage_cache.get(symbol) == leverage:
            return True

        try:
            # Set margin mode (isolated/cross) — may fail if already set, that's OK
            try:
                self.exchange.set_margin_mode(self.margin_mode, symbol)
            except Exception:
                pass  # Already set or symbol doesn't support changing

            reply = self.exchange.set_leverage(leverage, symbol)
            # Verify what the exchange actually set, like the Gate adapter
            # does from its own reply. Mismatch fails the setup (fail closed,
            # retried next cycle); a reply that carries no leverage field
            # falls back to one read-back, and only a readable MISMATCH
            # blocks — an unreadable reply alone does not (logged, so it is
            # visible rather than silently trusted).
            confirmed = None
            if isinstance(reply, dict):
                try:
                    confirmed = int(reply.get('leverage'))
                except (TypeError, ValueError):
                    confirmed = None
            if confirmed is None and self.exchange_id == 'binance':
                try:
                    market_id = self.exchange.market(self.get_exchange_symbol(symbol))['id']
                    rb = self.exchange.fapiPrivateGetLeverage({'symbol': market_id}) or {}
                    confirmed = int(rb.get('leverage'))
                except Exception as e:
                    logger.warning(f"[{symbol}] leverage read-back unavailable, "
                                   f"proceeding on set_leverage success: {type(e).__name__}")
            if confirmed is not None and confirmed != leverage:
                logger.error(f"[{symbol}] leverage mismatch: asked {leverage}x, "
                             f"exchange confirms {confirmed}x - setup failed, retried next cycle")
                self._leverage_cache.pop(symbol, None)
                return False
            self._leverage_cache[symbol] = leverage
            logger.info(f"[{symbol}] Futures: {leverage}x leverage, {self.margin_mode} margin"
                         + (f", ATR%={atr_pct:.2f}%" if atr_pct else "")
                         + (f" (exchange-confirmed {confirmed}x)" if confirmed is not None else ""))
            return True
        except Exception as e:
            logger.error(f"[{symbol}] Failed to setup futures params: {e}")
            # Don't fake-succeed — remove from cache so we retry next cycle
            self._leverage_cache.pop(symbol, None)
            return False

    def _calculate_dynamic_leverage(self, atr_pct):
        """Auto-select leverage based on coin volatility."""
        if isinstance(self.leverage_config, (int, float)):
            return int(self.leverage_config)

        default = self.leverage_config.get('default', 10)
        if atr_pct is None:
            return default

        # Thresholds configurable — must match the timeframe's ATR scale
        high_thr = self.leverage_config.get('high_volatility_threshold', 1.8)
        med_thr = self.leverage_config.get('medium_volatility_threshold', 0.9)
        if atr_pct > high_thr:
            return self.leverage_config.get('high_volatility', 5)
        elif atr_pct > med_thr:
            return self.leverage_config.get('medium_volatility', 10)
        else:
            return self.leverage_config.get('low_volatility', 20)

    def get_leverage(self, symbol):
        """Return current leverage for symbol (cached)."""
        if isinstance(self.leverage_config, (int, float)):
            return int(self.leverage_config)
        if symbol in self._leverage_cache:
            return self._leverage_cache[symbol]
        # For dry-run, compute dynamic leverage instead of just defaulting, so margin math is accurate
        return self._calculate_dynamic_leverage(None)

    # ──────────────────────────────────────────────
    # Market Data
    # ──────────────────────────────────────────────
    # After a rate-limit answer (429, or 418: already banned) market data
    # pauses instead of firing the rest of the cycle's requests into it -
    # Binance answers repeated 429s with an IP ban. Its Retry-After is used
    # when given, within these bounds.
    RATE_LIMIT_PAUSE_S = 60
    RATE_LIMIT_PAUSE_BOUNDS = (10, 300)

    def _pause_market_data(self, exc):
        headers = getattr(self.exchange, 'last_response_headers', None) or {}
        try:
            wait = float(next((v for k, v in headers.items() if str(k).lower() == 'retry-after'), ''))
        except (TypeError, ValueError):
            wait = self.RATE_LIMIT_PAUSE_S
        lo, hi = self.RATE_LIMIT_PAUSE_BOUNDS
        wait = min(max(wait, lo), hi)
        now = time.time()
        if now >= getattr(self, '_ohlcv_paused_until', 0.0):
            logger.warning(f"{self.exchange_id} rate limit reached - market data paused for {wait:.0f}s "
                           f"({type(exc).__name__}: {str(exc)[:160]})")
        self._ohlcv_paused_until = max(getattr(self, '_ohlcv_paused_until', 0.0), now + wait)

    def fetch_ohlcv(self, symbol, timeframe, limit=250):
        """Closed candles as a DataFrame, or None. A rate-limit answer pauses
        market data (see _pause_market_data); a timeout or dropped connection
        is tried once more before it counts as a failure."""
        if time.time() < getattr(self, '_ohlcv_paused_until', 0.0):
            return None
        try:
            ex_sym = self.get_exchange_symbol(symbol)
            for attempt in (1, 2):
                try:
                    ohlcv = self.exchange.fetch_ohlcv(ex_sym, timeframe, limit=limit + 1)
                    break
                except (ccxt.RateLimitExceeded, ccxt.DDoSProtection) as e:
                    self._pause_market_data(e)
                    return None
                except ccxt.NetworkError as e:
                    if attempt == 2:
                        raise
                    logger.info(f"OHLCV for {symbol}: {type(e).__name__} - trying once more")
                    time.sleep(1)
            if not ohlcv:
                return None
            df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            tf_seconds = self.exchange.parse_timeframe(timeframe)
            now_ms = self.exchange.milliseconds()
            if ohlcv[-1][0] + (tf_seconds * 1000) > now_ms:
                df = df.iloc[:-1]
            df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
            for col in ['open', 'high', 'low', 'close', 'volume']:
                df[col] = pd.to_numeric(df[col], errors='coerce')
            return df
        except Exception as e:
            logger.error(f"Error fetching OHLCV for {symbol}: {type(e).__name__}: {e}")
            return None

    @staticmethod
    def _timeframe_seconds(timeframe):
        """'1h' -> 3600, by ccxt's own parser. None for one it cannot read."""
        try:
            return int(ccxt.Exchange.parse_timeframe(str(timeframe))) or None
        except Exception:
            return None

    def fetch_ohlcv_cached(self, symbol, timeframe, limit=200, max_age_s=900):
        """Higher-timeframe candles change slowly — cache them so the 1h trend
        filter doesn't cost 50 extra API calls every 60s cycle.

        Two limits on the cache, both about a candle CLOSING:
          - a frame cached before the timeframe's latest bar boundary is
            refetched even inside max_age_s. A 1h bar closing at 04:00 was
            otherwise judged against a 4h frame cached at 03:50, which does
            not hold the 4h bar that closed at the same moment;
          - when the refetch fails the old frame is still served ("stale
            beats nothing"), but only if it was fetched inside the current
            bar. One fetched before the boundary is missing the candle that
            just closed, so prices, stops and zones read from it are not the
            market's any more: nothing is returned and the pair sits out.
        """
        key = (symbol, timeframe)
        now = time.time()
        tf_s = self._timeframe_seconds(timeframe)
        with self._ohlcv_lock:
            cached = self._ohlcv_cache.get(key)
            if cached and (now - cached[0]) < max_age_s:
                if not tf_s or int(cached[0] // tf_s) == int(now // tf_s):
                    return cached[1]
        df = self.fetch_ohlcv(symbol, timeframe, limit=limit)
        with self._ohlcv_lock:
            if df is not None:
                self._ohlcv_cache[key] = (now, df)
            elif cached and (int(cached[0] // tf_s) == int(now // tf_s) if tf_s
                             else (now - cached[0]) < max_age_s):
                return cached[1]   # stale beats nothing - but never across a bar close
        return df

    def fetch_positions_cached(self, max_age_s=30):
        """Open positions, cached briefly. Several checks per cycle need this
        same list (reconciliation, untracked-position alerts), and it is a
        weight-heavy authenticated call."""
        now = time.time()
        if self._positions_cache and (now - self._positions_cache[0]) < max_age_s:
            return self._positions_cache[1]
        response = self.exchange.fetch_positions()
        if not isinstance(response, list):
            raise ValueError('invalid Binance futures position response')
        live = []
        for position in response:
            raw = position.get('info') or {}
            amount = float(raw['positionAmt'])
            if not math.isfinite(amount) or not position.get('symbol'):
                raise ValueError('invalid Binance futures position evidence')
            if amount:
                if raw.get('positionSide') not in (None, 'BOTH'):
                    raise ValueError('hedge-mode position cannot be reconciled')
                live.append(position)
        self._positions_cache = (now, live)
        return live

    def get_untracked_positions(self, tracked_pairs):
        """Exchange positions the bot has no DB record of. These distort
        available balance and carry no bot-managed stop."""
        if self.dry_run or self.market_type != 'futures':
            return []
        try:
            out = []
            for p in self.fetch_positions_cached():
                amt = float(p['info'].get('positionAmt', 0) or 0)
                symbol = self.normalize_symbol(p.get('symbol', ''))

                # The dashboard and strategy logic use the normalized pair (e.g. BTC/USDT)
                # tracked_pairs is expected to contain normalized symbols.
                if not symbol or symbol in tracked_pairs:
                    continue

                out.append({
                        'symbol': p['symbol'],
                        'amount': amt,
                        'notional': abs(amt) * float(p['info'].get('markPrice', 0) or 0),
                        'unrealized': float(p['info'].get('unRealizedProfit', 0) or 0),
                        'margin': float(p['info'].get('initialMargin', 0) or 0),
                    })
            return out
        except Exception as e:
            logger.error(f"Could not check for untracked positions: {e}")
            return []

    def fetch_ticker(self, symbol):
        try:
            ex_sym = self.get_exchange_symbol(symbol)
            return self.exchange.fetch_ticker(ex_sym)
        except Exception as e:
            logger.error(f"Error fetching ticker for {symbol}: {e}")
            return None

    @staticmethod
    def _num(value):
        if value is None: return 0.0
        try: return float(value)
        except (ValueError, TypeError): return 0.0

    @staticmethod
    def normalize_symbol(symbol: str) -> str:
        """Central symbol normalization. Maps BTC/USDT:USDT and BTCUSDT to BTC/USDT."""
        if not symbol:
            return ""
        # Strip trailing :USDT for ccxt futures format
        s = symbol.split(':')[0].upper()
        # Ensure slash exists if missing (e.g. BTCUSDT -> BTC/USDT)
        if '/' not in s and s.endswith('USDT') and len(s) > 4:
            s = s[:-4] + '/USDT'
        return s

    def get_exchange_symbol(self, symbol: str) -> str:
        """Map internal bot symbol to the exact CCXT market symbol (e.g. BTC/USDT -> BTC/USDT:USDT)."""
        if not self.exchange.markets:
            try:
                self.exchange.load_markets()
            except Exception:
                pass
        
        markets = self.exchange.markets or {}
        if symbol in markets:
            return symbol
            
        if self.market_type == 'futures':
            parts = symbol.split('/')
            if len(parts) == 2:
                perp_symbol = f"{symbol}:{parts[1]}"
                if perp_symbol in markets:
                    return perp_symbol
                    
        return symbol


    def get_actual_balance(self, currency='USDT'):
        """Always fetches real available balance from exchange, ignoring dry_run flag.
        Used strictly for dashboard display, NOT for trading logic."""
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
        """Always fetches real wallet equity from exchange, ignoring dry_run flag.
        Used strictly for dashboard display, NOT for trading logic."""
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

    def get_balance(self, currency='USDT'):
        """Available (free) balance — used for MARGIN capacity checks."""
        if self.dry_run:
            return 10000.0
        try:
            balance = self.exchange.fetch_balance()
            free = balance.get('free', {}).get(currency)
            if free is None:
                free = balance.get('info', {}).get('availableBalance')
            return self._num(free)
        except Exception as e:
            logger.error(f"Error fetching balance: {e}")
            return 0.0

    def get_wallet_balance(self, currency='USDT'):
        """Realized wallet equity — used for RISK sizing.

        Deliberately NOT the free/available balance: that figure moves with the
        floating PnL of every open position (including ones this bot did not
        open), which made risk-per-trade swing wildly between cycles."""
        if self.dry_run:
            return 10000.0
        try:
            balance = self.exchange.fetch_balance()
            if self.exchange_id == 'binance':
                wallet = balance.get('info', {}).get('totalWalletBalance')
                if wallet not in (None, ''):
                    return self._num(wallet)
            
            # Generic ccxt fallback
            total = balance.get('total', {}).get(currency)
            if total not in (None, ''):
                return self._num(total)
            return 0.0     # unfunded futures wallet — a real state, not an error
        except Exception as e:
            logger.error(f"Error fetching wallet balance: {e}")
            return 0.0

    # ──────────────────────────────────────────────
    # Position Sizing (works for $1 to $500+ balance)
    # ──────────────────────────────────────────────
    def calculate_position_size(self, symbol, balance, risk_pct, entry_price, stop_loss,
                                wallet_balance=None):
        """`balance` = available margin (caps exposure).
        `wallet_balance` = realized equity (sets risk). Falls back to `balance`."""
        if stop_loss is None or entry_price == stop_loss:
            logger.error(f"[{symbol}] Mandatory stop-loss missing/invalid. Refusing to size.")
            return 0.0

        risk_base = wallet_balance if wallet_balance and wallet_balance > 0 else balance
        risk_dollars = risk_base * (risk_pct / 100.0)
        sl_distance = abs(entry_price - stop_loss)
        if sl_distance <= 0:
            return 0.0

        amount = risk_dollars / sl_distance
        leverage = self.get_leverage(symbol)
        notional = amount * entry_price

        # ── NEW: Cap notional so required margin never exceeds safe % of balance ──
        max_margin_usage_pct = self.config.get('risk', {}).get('max_margin_usage_percent', 20.0)
        max_notional = balance * leverage * (max_margin_usage_pct / 100.0)
        if notional > max_notional:
            logger.warning(f"[{symbol}] Position CAPPED: ${notional:.2f} -> ${max_notional:.2f} "
                           f"(margin safety: {max_margin_usage_pct}% of ${balance:.2f})")
            amount = max_notional / entry_price
            notional = max_notional

        # Minimum notional check via ExchangeRules
        _, _, min_cost = self.rules.validate_notional(symbol, amount, entry_price)
        min_trade_value = max(min_cost, self.config.get('risk', {}).get('min_trade_value', 5.0))

        if notional < min_trade_value:
            # Bump up to minimum notional — but NEVER past the same margin cap
            min_amount = min_trade_value / entry_price
            min_notional = min_amount * entry_price
            if min_notional > max_notional:
                logger.warning(f"[{symbol}] Min trade value ${min_trade_value:.2f} exceeds margin-safety cap "
                               f"${max_notional:.2f}. Skipping trade.")
                return 0.0
            margin_needed = min_notional / leverage
            if margin_needed <= balance * (max_margin_usage_pct / 100.0):
                amount = min_amount
                logger.info(f"[{symbol}] Size bumped to min notional: ${min_trade_value:.0f}")
            else:
                logger.warning(f"[{symbol}] Balance ${balance:.2f} too low for min notional ${min_trade_value:.0f}.")
                return 0.0

        amount = self.rules.format_amount(symbol, amount)
        
        # Final safety verification before returning
        valid_amt, msg_amt = self.rules.validate_amount(symbol, amount)
        if not valid_amt:
            logger.warning(f"[{symbol}] Final amount rejected: {msg_amt}")
            return 0.0
        
        valid_notional, msg_notional, _ = self.rules.validate_notional(symbol, amount, entry_price)
        if not valid_notional:
            logger.warning(f"[{symbol}] Final notional rejected: {msg_notional}")
            return 0.0

        return amount

    # ──────────────────────────────────────────────
    # Trade Execution
    # ──────────────────────────────────────────────
    # place_take_profit_order and place_stop_loss_order are defined once, at
    # the bottom of this class. An earlier copy of the take-profit method sat
    # here and was shadowed by that one; two implementations of the same order
    # path is a trap for the next edit, so only the live one remains.
    def execute_market_buy(self, symbol, amount, side='LONG'):
        """Open a position at market, sized in base units by the caller.

        Used by the portfolio strategies, which decide size from a weight
        rather than from a stop distance, so none of `execute_trade`'s
        bracket machinery applies. Returns the ccxt order (with `filled` and
        `average` populated where the exchange gives them) or None.
        """
        if self.public_only:
            logger.error(f"[{symbol}] refusing a market order: this client has "
                         f"no credentials")
            return None
        try:
            amount = self.rules.format_amount(symbol, amount)
        except Exception as e:
            logger.error(f"[{symbol}] could not round the order size: {e}")
            return None
        if amount <= 0:
            logger.warning(f"[{symbol}] size rounds to zero — skipping")
            return None

        if self.dry_run:
            logger.info(f"[DRY RUN] market {side} {amount} {symbol}")
            return {'id': 'dryrun', 'filled': amount, 'average': None}

        try:
            order = self.exchange.create_order(
                self.get_exchange_symbol(symbol), 'market', 'buy' if side == 'LONG' else 'sell', amount)
            filled = float(order.get('filled') or 0)
            if filled <= 0:
                # An order that reports nothing filled must NOT be treated as a
                # position: the caller would record size the account does not
                # hold and later try to close it.
                logger.error(f"[{symbol}] market {side} reported 0 filled — "
                             f"treating as a failure")
                return None
            logger.info(f"[{symbol}] market {side} filled {filled} @ "
                        f"{order.get('average')}")
            return order
        except Exception as e:
            logger.error(f"[{symbol}] market {side} failed: {e}")
            return None

    def place_limit_entry(self, symbol, side, amount, price, client_id=None):
        """A resting limit ENTRY order (not reduceOnly — this opens a position).

        The zone strategy is defined by waiting at a price rather than chasing
        one, so this order carries its whole edge. It sits on the book until
        price comes back to it, or until it is cancelled.
        """
        if self.public_only:
            logger.error(f"[{symbol}] refusing a limit order: no credentials")
            return None
        try:
            amount = self.rules.format_amount(symbol, amount)
            price = self.rules.format_price(symbol, price)
        except Exception as e:
            logger.error(f"[{symbol}] could not round the limit order: {e}")
            return None
        if amount <= 0 or price <= 0:
            return None
        # Check the ROUNDED order against the market's minimums before sending:
        # a size under the amount step (UNI) or a value under the minimum
        # notional (DUSK) is refused by the exchange anyway. Same 'rejected'
        # result the caller already handles, without the round trip.
        ok_amt, why = self.rules.validate_amount(symbol, amount)
        if ok_amt:
            ok_amt, why, _ = self.rules.validate_notional(symbol, amount, price)
        if not ok_amt:
            logger.warning(f"[{symbol}] limit order not sent - below exchange minimum: {why}")
            return {'error': 'rejected', 'message': f'pre-check: {why}'}
        if self.dry_run:
            logger.info(f"[DRY RUN] limit {side} {amount} {symbol} @ {price}")
            return {'id': 'dryrun', 'status': 'open'}
        try:
            # The row's own id travels with the order (newClientOrderId), so an
            # order whose reply is lost can be found again by it.
            if client_id:
                order = self.exchange.create_order(
                    self.get_exchange_symbol(symbol), 'limit', 'buy' if side == 'LONG' else 'sell',
                    amount, price, {'newClientOrderId': str(client_id)})
            else:
                order = self.exchange.create_order(
                    self.get_exchange_symbol(symbol), 'limit', 'buy' if side == 'LONG' else 'sell',
                    amount, price)
            logger.info(f"[{symbol}] limit {side} {amount} @ {price} resting "
                        f"(id {order.get('id')})")
            return order
        except ccxt.NetworkError as e:
            logger.error(f"[{symbol}] limit order UNKNOWN STATE (NetworkError): {e}")
            return {'error': 'unknown', 'message': str(e)}
        except ccxt.ExchangeError as e:
            logger.error(f"[{symbol}] limit order REJECTED (ExchangeError): {e}")
            return {'error': 'rejected', 'message': str(e)}
        except Exception as e:
            logger.error(f"[{symbol}] limit order UNKNOWN STATE (Exception): {e}")
            return {'error': 'unknown', 'message': str(e)}

    def fetch_venue_account_id(self):
        """Return the USD-M futures account code, independent of the API key."""
        rows = self.exchange.fapiPrivateV3GetBalance()
        aliases = {row.get('accountAlias') for row in rows if row.get('accountAlias')}
        if len(aliases) != 1:
            raise ValueError('futures account identity is ambiguous')
        return aliases.pop()

    def fetch_execution_history(self, symbol, since, until):
        """Read private fills in bounded pages without skipping same-time fills."""
        if until - since > 80 * 24 * 3600 * 1000:
            raise ValueError('fill history outside the verified replay horizon')
        width = 6 * 24 * 3600 * 1000
        slices = [(start, min(start + width - 1, until))
                  for start in range(since, until + 1, width)]
        output = []
        pages = 0
        while slices:
            start, end = slices.pop()
            rows = self.exchange.fetch_my_trades(symbol, since=start, limit=1000,
                                                params={'until': end})
            pages += 1
            if not isinstance(rows, list) or pages > 64:
                raise ValueError('fill history page budget or availability exceeded')
            if len(rows) >= 1000:
                if end - start < (1000 if self.exchange_id == 'gateio' else 1):
                    raise ValueError('saturated fill history at one venue time unit')
                middle = (start + end) // 2
                slices.extend(((start, middle), (middle + 1, end)))
            else:
                output.extend(rows)
        return output

    def fetch_settlement_schedule(self, symbol, opened_at, closed_at):
        """Read the public finalized funding rates that bound a trade."""
        if closed_at - opened_at >= 7 * 24 * 3600 * 1000:
            return None
        margin = 24 * 3600 * 1000
        since = opened_at - margin
        history = self.exchange.fetch_funding_rate_history(
            symbol, since=since, limit=500, params={'until': closed_at + margin},
        )
        if not history or len(history) >= 500:
            return None
        times = {row.get('timestamp') for row in history if isinstance(row.get('timestamp'), int)}
        if not times or min(times) > opened_at:
            return None
        # A recent flat trade need not wait for the next published rate if the
        # whole trade is inside one UTC hour. For longer exposures require a
        # later published bound, which also gives account postings time to arrive.
        if max(times) < closed_at and opened_at // 3600000 != closed_at // 3600000:
            return None
        return history

    def get_marked_equity(self):
        if self.public_only:
            raise RuntimeError('marked equity unavailable without credentials')
        info = (self.exchange.fetch_balance() or {}).get('info') or {}
        return float(info['totalMarginBalance'])

    def get_margin_snapshot(self, require_positive=True):
        """Account-level margin figures for the live margin budget, from ONE
        balance read: wallet, available, position margin, open-order margin.

        Raises when any figure cannot be read or parsed - the caller must
        treat that as "no new entries" (fail closed), never as zero usage.
        """
        if self.public_only:
            raise RuntimeError('no credentials - margin snapshot unavailable')
        info = (self.exchange.fetch_balance() or {}).get('info') or {}
        out = {}
        for key, field in (('wallet', 'totalWalletBalance'),
                           ('available', 'availableBalance'),
                           ('position_margin', 'totalPositionInitialMargin'),
                           ('order_margin', 'totalOpenOrderInitialMargin')):
            value = info.get(field)
            if value in (None, ''):
                raise ValueError(f'{field} missing from the balance reply')
            out[key] = float(value)
        if require_positive and out['wallet'] <= 0:
            raise ValueError('wallet balance is not positive')
        return out

    def find_entry_by_client_id(self, symbol, client_id):
        """Find the entry order that carries `client_id`: ('found', order id),
        ('absent', None) or ('unknown', None).

        'absent' is returned only when the exchange DEFINITIVELY has no order
        with that client id (ccxt.OrderNotFound). A timeout, a network or auth
        error, a reply that cannot be read, or an order whose client id is not
        the one asked for is 'unknown': the caller must settle nothing on it.
        """
        if self.dry_run or self.public_only or not client_id:
            return ('unknown', None)
        try:
            o = self.exchange.fetch_order(None, symbol, {'origClientOrderId': str(client_id)})
        except ccxt.OrderNotFound:
            return ('absent', None)
        except Exception as e:
            logger.warning(f"[{symbol}] could not look up client order id {client_id} "
                           f"({type(e).__name__}): {str(e)[:200]} - unknown")
            return ('unknown', None)
        if not isinstance(o, dict) or not o.get('id'):
            return ('unknown', None)
        info = o.get('info') if isinstance(o.get('info'), dict) else {}
        got = o.get('clientOrderId') or info.get('clientOrderId')
        if str(got or '') != str(client_id):
            logger.warning(f"[{symbol}] lookup of client order id {client_id} returned an order "
                           f"carrying {got!r} - not taken")
            return ('unknown', None)
        return ('found', str(o['id']))

    def fetch_entry_order(self, symbol, order_id):
        """State of a resting entry order: (status, filled, avg_price).

        status is one of 'open' | 'closed' | 'gone' | 'unknown'.
          'gone'    - the exchange DEFINITIVELY does not know the id
                      (ccxt.OrderNotFound), or it was cancelled / expired /
                      rejected with nothing filled. Treated as cancelled rather
                      than assumed filled, because assuming a fill would invent
                      a position.
          'unknown' - the state could NOT be verified: timeout, network error,
                      rate limit, auth error, any other exception, or a reply
                      that cannot be parsed. Callers must not settle on it -
                      the order may still be live - and retry next cycle.
        """
        if self.dry_run or self.public_only:
            return ('gone', 0.0, None)
        try:
            o = self.exchange.fetch_order(order_id, symbol)
        except ccxt.OrderNotFound as e:
            logger.warning(f"[{symbol}] order {order_id} not found on the exchange: {str(e)[:200]}")
            return ('gone', 0.0, None)
        except Exception as e:
            logger.warning(f"[{symbol}] could not verify order {order_id} "
                           f"({type(e).__name__}): {str(e)[:200]} - state unknown")
            return ('unknown', 0.0, None)
        if not isinstance(o, dict):
            logger.warning(f"[{symbol}] malformed reply for order {order_id} - state unknown")
            return ('unknown', 0.0, None)
        st = (o.get('status') or '').lower()
        try:
            filled = float(o.get('filled') or 0)
            avg = o.get('average') or o.get('price')
            avg = float(avg) if avg else None
        except (TypeError, ValueError):
            logger.warning(f"[{symbol}] malformed fill data for order {order_id} - state unknown")
            return ('unknown', 0.0, None)
        if st in ('closed', 'filled'):
            return ('closed', filled, avg)
        if st in ('canceled', 'cancelled', 'expired', 'rejected'):
            # A cancel can still have left a partial fill behind.
            return ('closed' if filled > 0 else 'gone', filled, avg)
        if st == 'open':
            return ('open', filled, avg)
        logger.warning(f"[{symbol}] unrecognised status {st!r} for order {order_id} - state unknown")
        return ('unknown', filled, avg)

    def cancel_entry_order(self, symbol, order_id):
        if self.dry_run or self.public_only:
            return True
        # Delegate to cancel_order which handles BOTH regular and algo orders.
        # The old code only called self.exchange.cancel_order() which silently
        # fails for algo order IDs (stops placed via stopLossPrice).
        return self.cancel_order(order_id, symbol)

    def close_position(self, symbol, side, amount):
        """Flatten a position with a reduceOnly market order. Returns bool.

        reduceOnly is what makes this safe: without it, a rounding difference
        between our recorded size and the exchange's could OPEN a position on
        the other side instead of closing this one.
        """
        if self.public_only:
            logger.error(f"[{symbol}] refusing to close: this client has no "
                         f"credentials")
            return False
        if self.dry_run:
            logger.info(f"[DRY RUN] close {side} {amount} {symbol}")
            return True
        try:
            amount = self.rules.format_amount(symbol, amount)
        except Exception:
            pass
        if amount <= 0:
            return False
        try:
            order = self.exchange.create_order(
                self.get_exchange_symbol(symbol), 'market', 'sell' if side == 'LONG' else 'buy', amount,
                params={'reduceOnly': True})
            self._positions_cache = None
            logger.info(f"[{symbol}] closed {side} {amount}")
            return order
        except Exception as e:
            logger.error(f"[{symbol}] close failed: {e}")
            return False

    def execute_trade(self, side, symbol, risk_config, latest_candle,
                      stop_loss=None, take_profit=None, cached_balance=None,
                      wallet_balance=None, bracket_fn=None):
        """`bracket_fn(entry_price) -> (stop_loss, take_profit)` recomputes the
        bracket from the price actually filled. The candle close used for
        sizing can be a whole timeframe old, and a stop derived from it can
        land on the wrong side of the fill."""
        price = float(latest_candle['close'])
        # Size against a live price where possible; the candle close is stale
        # by design (the unclosed candle is dropped).
        if not self.dry_run:
            try:
                tick = self.exchange.fetch_ticker(symbol)
                if tick and tick.get('last'):
                    price = float(tick['last'])
            except Exception:
                pass
        balance = cached_balance if cached_balance is not None else self.get_balance()
        risk_pct = risk_config.get('risk_per_trade_percent', 2.0)

        amount = self.calculate_position_size(symbol, balance, risk_pct, price, stop_loss,
                                              wallet_balance=wallet_balance)
        if amount <= 0:
            logger.warning(f"[{symbol}] Position size 0. Aborting trade.")
            return None

        ccxt_side = 'buy' if side == 'LONG' else 'sell'
        leverage = self.get_leverage(symbol)
        notional = amount * price
        margin = notional / leverage
        logger.info(f"[{symbol}] {side} | qty: {amount:.6f} @ ${price:.2f} | "
                     f"{leverage}x lev | margin: ${margin:.2f} | notional: ${notional:.2f}")

        entry_atr = float(latest_candle.get('atr', 0) or 0)
        entry_atr = entry_atr if entry_atr > 0 else None  # also filters NaN

        if self.dry_run:
            return {
                'id': f"mock_{pd.Timestamp.now().timestamp()}",
                'pair': symbol, 'side': side, 'amount': amount,
                'entry_price': price, 'stop_loss': stop_loss,
                'take_profit': take_profit, 'stop_order_id': None,
                'entry_atr': entry_atr, 'is_paper': True
            }

        try:
            order = self.exchange.create_order(self.get_exchange_symbol(symbol), 'market', ccxt_side, amount)
            # 'filled' is what actually executed; 'amount' is only what we asked
            # for. On a partial fill they differ, and recording the requested
            # size would inflate every PnL figure for this trade.
            filled_amount = float(order.get('filled') or order.get('amount') or amount)
            entry_price = float(order.get('average') or price)

            # Rebuild the bracket around the price we actually got. Using the
            # pre-trade estimate here is how a stop ends up on the wrong side
            # of the entry after a fast move.
            if bracket_fn:
                try:
                    new_sl, new_tp = bracket_fn(entry_price)
                    if new_sl and new_tp:
                        stop_loss, take_profit = new_sl, new_tp
                except Exception as e:
                    logger.error(f"[{symbol}] bracket recompute failed ({e}); keeping estimate")

            # Validate SL/TP sides via ExchangeRules
            sl_valid, sl_msg = self.rules.validate_stop_loss(side, entry_price, stop_loss)
            tp_valid, tp_msg = self.rules.validate_take_profit(side, entry_price, take_profit)

            if not sl_valid or not tp_valid:
                logger.error(f"[{symbol}] Invalid protective orders: SL({sl_msg}) TP({tp_msg}). Aborting and closing.")
                try:
                    self.exchange.create_order(
                        self.get_exchange_symbol(symbol), 'market', 'sell' if side == 'LONG' else 'buy',
                        filled_amount, params={'reduceOnly': True})
                except Exception as e:
                    logger.critical(f"[{symbol}] could not unwind after bad stop: {e}")
                return None

            # Place exchange-side stop with retry + fail-safe
            stop_order_id = None
            if stop_loss:
                for attempt in range(3):
                    stop_order_id = self.place_stop_loss_order(symbol, side, filled_amount, stop_loss)
                    if stop_order_id:
                        break
                    logger.warning(f"[{symbol}] Stop-loss attempt {attempt+1}/3 failed. Retrying...")
                    time.sleep(1)

                if not stop_order_id:
                    # FAIL-SAFE: Close the position immediately — no naked leveraged positions!
                    logger.critical(f"[{symbol}] CRITICAL: Could not place stop-loss after 3 attempts. "
                                    f"Emergency closing position (fail-safe).")
                    close_side = 'sell' if side == 'LONG' else 'buy'
                    close_params = {'reduceOnly': True} if self.market_type == 'futures' else {}
                    try:
                        self.exchange.create_order(
                            self.get_exchange_symbol(symbol), 'market', close_side, filled_amount,
                            params=close_params
                        )
                        logger.info(f"[{symbol}] Fail-safe emergency close executed successfully.")
                    except Exception as fs_err:
                        logger.critical(f"[{symbol}] FAIL-SAFE CLOSE ALSO FAILED — "
                                        f"MANUAL INTERVENTION NEEDED: {fs_err}")
                    return None  # Don't log this as a successful trade

            tp_order_id = None
            if take_profit:
                tp_order_id = self.place_take_profit_order(symbol, side, filled_amount, take_profit)

            return {
                'id': str(order['id']), 'pair': symbol, 'side': side,
                'amount': filled_amount, 'entry_price': entry_price,
                'stop_loss': stop_loss, 'take_profit': take_profit,
                'stop_order_id': stop_order_id, 'tp_order_id': tp_order_id,
                'entry_atr': entry_atr
            }
        except Exception as e:
            logger.error(f"Live order failed on {symbol}: {e}")
            return None

    # ──────────────────────────────────────────────
    # Exchange-Side Stop Orders
    # ──────────────────────────────────────────────
    def find_protection_by_client_id(self, symbol, client_id):
        """Return an observed Binance conditional order by its immutable client ID."""
        if self.dry_run or self.public_only or self.exchange_id != 'binance':
            return 'unsupported', None
        try:
            market = self.exchange.market(self.get_exchange_symbol(symbol))
            row = self.exchange.fapiPrivateGetAlgoOrder(
                {'symbol': market['id'], 'clientAlgoId': client_id},
            )
        except ccxt.OrderNotFound:
            return 'absent', None
        except Exception:
            return 'unknown', None
        if not isinstance(row, dict) or row.get('clientAlgoId') != client_id or not row.get('algoId'):
            return 'unknown', None
        return 'found', str(row['algoId'])

    def place_stop_loss_order(self, symbol, trade_side, amount, stop_price, client_id=None):
        if self.dry_run: return None
        try:
            close_side = 'sell' if trade_side == 'LONG' else 'buy'
            stop_price_r = self.rules.format_price(symbol, stop_price)
            
            if self.market_type == 'futures':
                params = {'reduceOnly': True}
                if self.exchange_id == 'binance':
                    params['stopLossPrice'] = stop_price_r
                    if client_id:
                        params['clientAlgoId'] = client_id
                    # Trigger basis, explicit: last traded price. This is what
                    # Binance used by default anyway; stating it makes the
                    # behaviour deterministic and matches the candle-price
                    # maths the signals are built on (Gate's adapter already
                    # pins price_type 0 = last price).
                    params['workingType'] = 'CONTRACT_PRICE'
                else:
                    params['stopPrice'] = stop_price_r
                    
                order = self.exchange.create_order(
                    self.get_exchange_symbol(symbol), 'market', close_side, amount, None, params
                )
            else:
                if trade_side != 'LONG': return None
                limit_price = self.rules.format_price(symbol, stop_price * 0.998)
                order = self.exchange.create_order(
                    self.get_exchange_symbol(symbol), 'STOP_LOSS_LIMIT', 'sell', amount, limit_price,
                    {'stopPrice': stop_price_r}
                )

            if order is None: return None
            logger.info(f"[{symbol}] Resting exchange stop placed: {order['id']} @ stop {stop_price_r}")
            return str(order['id'])
        except Exception as e:
            logger.error(f"[{symbol}] Failed to place exchange-side stop: {e}")
            return None

    def place_take_profit_order(self, symbol, trade_side, amount, tp_price, client_id=None):
        if self.dry_run: return None
        try:
            close_side = 'sell' if trade_side == 'LONG' else 'buy'
            tp_price_r = self.rules.format_price(symbol, tp_price)
            
            if self.market_type == 'futures':
                params = {'reduceOnly': True}
                if self.exchange_id == 'binance':
                    params['stopPrice'] = tp_price_r  # Binance uses stopPrice for TAKE_PROFIT_MARKET
                    if client_id:
                        params['clientAlgoId'] = client_id
                    # Same explicit trigger basis as the stop leg (last price).
                    params['workingType'] = 'CONTRACT_PRICE'
                else:
                    params['takeProfitPrice'] = tp_price_r
                    
                order = self.exchange.create_order(
                    self.get_exchange_symbol(symbol), 'TAKE_PROFIT_MARKET' if self.exchange_id == 'binance' else 'market',
                    close_side, amount, None, params
                )
            else:
                if trade_side != 'LONG': return None
                order = self.exchange.create_order(
                    self.get_exchange_symbol(symbol), 'limit', 'sell', amount, tp_price_r
                )

            if order is None: return None
            logger.info(f"[{symbol}] Resting exchange TP placed: {order['id']} @ tp {tp_price_r}")
            return str(order['id'])
        except Exception as e:
            logger.error(f"[{symbol}] Failed to place exchange-side TP: {e}")
            return None

    def cancel_order(self, order_id, symbol):
        if self.dry_run or not order_id or order_id == 'local_stop':
            return True
        try:
            self.exchange.cancel_order(order_id, symbol)
            return True
        except Exception as e1:
            if self.exchange_id == 'binance':
                # Algo orders use a different cancel endpoint
                try:
                    market = self.exchange.market(symbol)
                    self.exchange.fapiPrivateDeleteAlgoOrder({
                        'algoId': order_id, 'symbol': market['id']
                    })
                    logger.info(f"[{symbol}] Cancelled algo order {order_id}")
                    return True
                except Exception as e2:
                    logger.warning(f"[{symbol}] Could not cancel order {order_id}: {e2}")
            else:
                logger.warning(f"[{symbol}] Could not cancel order {order_id}: {e1}")
            return False

    def fetch_order_status(self, order_id, symbol):
        """State of a bracket (SL/TP) order, as a dict with 'status' one of:
          'open'    - live and protecting (NEW / WORKING / PENDING / TRIGGERING)
          'closed'  - filled / fired (FILLED / FINISHED / TRIGGERED)
          'stale'   - cancelled / expired / rejected / failed
          'gone'    - DEFINITIVELY unknown to the exchange: OrderNotFound on
                      both the regular and the algo lookup
          'unknown' - could NOT be verified: timeout, network error, rate
                      limit, auth error, any other exception, or a reply
                      without a recognisable status. Callers must not treat
                      it as missing - the order may still be live.
        Returns None only in dry-run or without an order id.
        """
        if self.dry_run or not order_id or order_id == 'local_stop':
            return None
        try:
            return self.exchange.fetch_order(order_id, symbol)
        except Exception as e1:
            regular_not_found = isinstance(e1, ccxt.OrderNotFound)
            if self.exchange_id != 'binance':
                if regular_not_found:
                    return {'status': 'gone'}
                logger.warning(f"[{symbol}] could not verify order {order_id} "
                               f"({type(e1).__name__}): {str(e1)[:200]} - state unknown")
                return {'status': 'unknown'}
            # Algo orders (placed via stopLossPrice) live under Binance's
            # /fapi/v1/algoOrder endpoint - unified fetch_order won't find them.
            # Use single-order query by algoId.
            try:
                market = self.exchange.market(self.get_exchange_symbol(symbol))
                result = self.exchange.fapiPrivateGetAlgoOrder({
                    'algoId': order_id, 'symbol': market['id']
                })
            except ccxt.OrderNotFound as e2:
                if regular_not_found:
                    logger.warning(f"[{symbol}] order {order_id} not found (regular or algo)")
                    return {'status': 'gone'}
                logger.warning(f"[{symbol}] could not verify order {order_id}: regular lookup "
                               f"{type(e1).__name__}, algo lookup not found - state unknown")
                return {'status': 'unknown'}
            except Exception as e2:
                logger.warning(f"[{symbol}] could not verify algo order {order_id} "
                               f"({type(e2).__name__}): {str(e2)[:200]} - state unknown")
                return {'status': 'unknown'}

            if not isinstance(result, dict):
                logger.warning(f"[{symbol}] malformed reply for algo order {order_id} - state unknown")
                return {'status': 'unknown'}
            algo_status = (result.get('algoStatus') or '').upper()
            logger.debug(f"[{symbol}] Algo order {order_id} status: {algo_status}")

            # Binance spells it CANCELED (one L). Matching only the
            # two-L spelling meant a cancelled stop fell through to
            # 'open', so the bot believed a protective order was still
            # live and never replaced it. TRIGGERING / TRIGGERED follow
            # ccxt: still working / fired.
            if algo_status in ('FILLED', 'FINISHED', 'TRIGGERED'):
                mapped_status = 'closed'
            elif algo_status in ('CANCELED', 'CANCELLED', 'EXPIRED',
                                 'REJECTED', 'FAILED'):
                mapped_status = 'stale'
            elif algo_status in ('NEW', 'WORKING', 'PENDING', 'TRIGGERING'):
                mapped_status = 'open'
            else:
                # Missing or unrecognised status: we cannot tell whether the
                # position is protected - neither 'open' (could hide a
                # missing stop) nor 'stale' (would duplicate a live one).
                logger.warning(f"[{symbol}] unrecognised algo status "
                               f"{algo_status!r} on {order_id} - state unknown")
                mapped_status = 'unknown'

            return {
                'status': mapped_status,
                'average': result.get('avgFillPrice'),
                'price': result.get('triggerPrice'),
                'execution_order_id': result.get('actualOrderId'),
                'algo_status': algo_status,  # preserve original for caller inspection
            }
