"""Gate.io USDT perpetual (swap) adapter.

Gives the engine the SAME interface and the SAME internal units as the
Binance `ExchangeHandler`, so strategy code stays exchange-agnostic. Every
Gate.io-specific rule lives in this file:

  symbols     internal 'BTC/USDT'  <->  ccxt 'BTC/USDT:USDT'  <->  Gate 'BTC_USDT'.
              On Gate the bare 'BTC/USDT' is the SPOT market in ccxt, so the
              base class's "is the symbol a known market?" shortcut would send
              futures orders to spot. Here a symbol only ever resolves to a
              linear USDT-settled swap, or not at all.

  quantities  Gate sizes are whole CONTRACTS (BTC_USDT: 1 contract = 0.0001
              BTC; DOGE_USDT: 1 contract = 10 DOGE). The engine works in base
              units (coins) everywhere - trade rows, PnL, risk sizing - so
              amounts are converted at this boundary, in both directions, and
              always rounded DOWN to whole contracts.

  protection  Stop-loss and take-profit are Gate "price-triggered orders"
              (/futures/usdt/price_orders): a separate service with its own id
              space, like Binance's algo orders. They are created as
              reduce-only market orders on the CLOSING side, read back after
              creation, and their ids are stored as 'trg-<id>' so a trigger id
              can never be mistaken for a regular order id.

  margin      Gate has no separate margin-mode call: a position leverage > 0
              IS isolated margin, leverage 0 is cross. Only isolated, one-way
              (single) position mode is supported; anything else fails closed
              before an entry is sent. This adapter never changes the
              account's position mode.

Verified against the installed ccxt (4.2.82) request builders and parsers;
see tests/test_gateio_*.py, which drive a real ccxt.gateio client against a
simulated Gate REST API.
"""
import logging
import math
import time
from decimal import Decimal, ROUND_FLOOR

import ccxt

from core.exchange_handler import ExchangeHandler
from core.exchange_rules import ExchangeRules
from core import exchange_errors as xerr

logger = logging.getLogger(__name__)

EXCHANGE_ID = 'gateio'
LABEL = 'Gate.io'
SETTLE = 'usdt'
TRIGGER_PREFIX = 'trg-'
OPEN_ORDER_PAGE = 100          # Gate's maximum page size for order listings
_EPS = Decimal('1e-9')         # absorbs float noise before flooring to contracts

# Gate.io futures TESTNET. ccxt 4.2.82 still points its sandbox at
# fx-api-testnet.gateio.ws, which now answers 502; the current host is below
# (https://www.gate.com/docs/developers/apiv4/en/). Only that retired host is
# replaced, so a ccxt build that already knows the right one is left alone.
RETIRED_TESTNET_HOST = 'fx-api-testnet.gateio.ws'
TESTNET_API_URL = 'https://api-testnet.gateapi.io/api/v4'

# Gate regular futures order: finish_as values that mean "fully executed".
_FILLED = ('filled',)


def gate_client_class(ccxt_module=ccxt):
    """The ccxt class for Gate.io. Older ccxt builds (4.2.x) export it as both
    `gateio` and `gate`; newer ones (4.5.x, as on production) only as `gate`,
    so looking it up by the name 'gateio' alone raises AttributeError there."""
    cls = getattr(ccxt_module, 'gateio', None) or getattr(ccxt_module, 'gate', None)
    if cls is None:
        raise RuntimeError('this ccxt build has no Gate.io client')
    return cls


class GateVerificationError(Exception):
    """A connection check failed. `code` is internal, `message` is safe to
    show the account holder (no exchange text, no credentials)."""

    def __init__(self, code, message):
        super().__init__(code)
        self.code = code
        self.message = message


def is_trigger_id(order_id):
    return str(order_id or '').startswith(TRIGGER_PREFIX)


def _raw_trigger_id(order_id):
    return str(order_id)[len(TRIGGER_PREFIX):]


def _dec(value, default='0'):
    try:
        if value in (None, ''):
            return Decimal(default)
        return Decimal(str(value))
    except Exception:
        return Decimal(default)


class GateioRules(ExchangeRules):
    """Precision / limit rules in the engine's units (base amount, quote
    price), derived from Gate's contract metadata."""

    def __init__(self, handler):
        self.handler = handler
        self.ex = handler._client

    def get_market_rules(self, symbol):
        try:
            return self.handler._market(symbol)
        except Exception:
            return {}

    def format_price(self, symbol, price):
        m = self.handler._market(symbol)
        return float(self.ex.price_to_precision(m['symbol'], price))

    def format_amount(self, symbol, amount):
        """Base amount rounded DOWN to a whole number of contracts. Raises for
        a market that cannot be resolved - never returns the input unrounded."""
        h = self.handler
        return h.to_base(symbol, h.to_contracts(symbol, amount))

    def min_amount(self, symbol):
        h = self.handler
        return h.to_base(symbol, h.min_contracts(symbol))

    def validate_amount(self, symbol, amount):
        try:
            min_amt = self.min_amount(symbol)
        except Exception:
            return False, f"{symbol} is not a Gate.io USDT perpetual market"
        if amount < min_amt:
            return False, f"amount {amount} < min {min_amt}"
        return True, ""

    def validate_notional(self, symbol, amount, price):
        """Gate has no separate minimum notional: the floor is one minimum
        order (in contracts) at the given price."""
        try:
            min_cost = self.min_amount(symbol) * float(price)
        except Exception:
            return False, f"{symbol} is not a Gate.io USDT perpetual market", 0.0
        notional = amount * price
        if notional < min_cost:
            return False, f"notional ${notional:.2f} < min ${min_cost:.2f}", min_cost
        return True, "", min_cost


class _GateClientView:
    """What `handler.exchange` is on a Gate handler.

    Strategy and runtime code reads a few things straight off the ccxt client
    (`exchange.exchange.fetch_open_orders(pair)`, `fetch_my_trades(pair)`).
    On Gate those need the swap symbol and return CONTRACT sizes, so this view
    answers them in the engine's symbols and base units and passes everything
    else through to the real client unchanged.
    """

    def __init__(self, handler):
        object.__setattr__(self, '_h', handler)

    def __getattr__(self, name):
        return getattr(self._h._client, name)

    def fetch_open_orders(self, symbol=None, since=None, limit=None, params=None):
        h = self._h
        if symbol is None:
            return h.fetch_account_open_orders()
        m = h._market(symbol)
        raw = h._client.fetch_open_orders(m['symbol'], since, limit, dict(params or {})) or []
        return [h._normalize_order(o) for o in raw]

    def fetch_my_trades(self, symbol=None, since=None, limit=None, params=None):
        h = self._h
        m = h._market(symbol)
        raw = h._client.fetch_my_trades(m['symbol'], since, limit, dict(params or {})) or []
        out = []
        for t in raw:
            t = dict(t)
            try:
                raw = t.get('info') or {}
                contracts = raw.get('size', t.get('amount'))
                t['exact_base_quantity'] = str(abs(_dec(contracts)) * _dec(m['contractSize']))
                t['amount'] = float(t['exact_base_quantity'])
            except Exception:
                pass
            out.append(t)
        return out

    def fetch_ticker(self, symbol, params=None):
        return self._h._client.fetch_ticker(self._h.get_exchange_symbol(symbol), dict(params or {}))

    def fetch_ohlcv(self, symbol, timeframe='1m', since=None, limit=None, params=None):
        return self._h._client.fetch_ohlcv(self._h.get_exchange_symbol(symbol), timeframe, since,
                                           limit, dict(params or {}))

    def create_order(self, *a, **k):
        # Raw order placement would bypass the contract conversion and the
        # reduce-only guarantees. Everything goes through the handler.
        raise NotImplementedError('use the GateioHandler order methods, not the raw client')


class GateioHandler(ExchangeHandler):
    """ExchangeHandler for Gate.io USDT perpetuals."""

    def __init__(self, config, api_key=None, api_secret=None, user_id=None,
                 allow_env_fallback=False, client_class=None):
        cfg = dict(config or {})
        cfg['exchange'] = EXCHANGE_ID
        # Never the platform's .env credentials: a Gate client only ever acts
        # for the user whose key was handed in.
        super().__init__(cfg, api_key=api_key, api_secret=api_secret, user_id=user_id,
                         allow_env_fallback=False,
                         client_class=client_class or gate_client_class())
        self._client = self.exchange                 # the real ccxt.gateio client
        self._load_usdt_perpetuals_only()
        if cfg.get('use_testnet', False):
            self._use_current_testnet_host()
        self.exchange = _GateClientView(self)
        self.rules = GateioRules(self)
        self._supported = None                        # (loaded_at, {internal symbols})

    def _load_usdt_perpetuals_only(self):
        """Make load_markets() fetch USDT-settled perpetual contracts and
        nothing else. ccxt would otherwise also pull spot, margin, BTC-settled
        swaps, delivery futures and every option chain - dozens of requests
        this adapter never uses, several of which do not exist on Gate's
        testnet (BTC-settled contracts answer 404 there, delivery 504) and
        would make the whole market load fail."""
        c = self._client
        options = getattr(c, 'options', None)
        if isinstance(options, dict):
            options.setdefault('swap', {})['fetchMarkets'] = {'settlementCurrencies': [SETTLE]}
            options.setdefault('future', {})['fetchMarkets'] = {'settlementCurrencies': []}
        for name in ('fetch_spot_markets', 'fetch_option_markets'):
            if callable(getattr(c, name, None)):
                setattr(c, name, lambda params={}: [])

    def _use_current_testnet_host(self):
        api = (getattr(self._client, 'urls', None) or {}).get('api') or {}
        for scope in ('public', 'private'):
            routes = api.get(scope)
            if not isinstance(routes, dict):
                continue
            for name, url in list(routes.items()):
                if isinstance(url, str) and RETIRED_TESTNET_HOST in url:
                    routes[name] = TESTNET_API_URL

    def is_testnet(self):
        """True only when EVERY futures route of this client points at the
        Gate.io testnet host."""
        api = (getattr(self._client, 'urls', None) or {}).get('api') or {}
        urls = [(api.get(scope) or {}).get('futures') for scope in ('public', 'private')]
        return all(isinstance(u, str) and u.startswith(TESTNET_API_URL) for u in urls)

    # ── never used on Gate ──────────────────────────────────────────
    def ensure_one_way_position_mode(self):
        """No-op. Gate's dual (hedge) mode is DETECTED - by the margin
        snapshot and the position read, both of which fail closed - and never
        switched from here: the switch fails with open positions and would be
        a write to the user's account that they did not ask for."""
        return None

    def execute_market_buy(self, symbol, amount, side='LONG'):
        logger.error(f"[{symbol}] market entries are not supported on {LABEL} in this release")
        return None

    def execute_trade(self, *args, **kwargs):
        logger.error(f"market-entry trades are not supported on {LABEL} in this release")
        return None

    # ── logging without secrets ─────────────────────────────────────
    def _safe(self, exc):
        """Exception text for the SERVER LOG, with the credentials removed
        should an exchange ever echo them back."""
        text = f"{type(exc).__name__}: {str(exc)[:300]}"
        for secret in (getattr(self._client, 'secret', None), getattr(self._client, 'apiKey', None)):
            if secret and isinstance(secret, str) and len(secret) >= 4:
                text = text.replace(secret, '***')
        return text

    def _category(self, exc):
        return xerr.classify_exchange_error(exc, EXCHANGE_ID)

    # ── markets / symbols / contract size ───────────────────────────
    def _markets(self):
        if not self._client.markets:
            self._client.load_markets()
        return self._client.markets or {}

    def _market(self, symbol):
        """The linear USDT-settled swap market for an internal or ccxt symbol.
        Raises ccxt.BadSymbol when there is none - never falls back to spot."""
        base = self.normalize_symbol(symbol or '')
        if not base.endswith('/USDT'):
            raise ccxt.BadSymbol(f'{symbol} is not a USDT pair')
        m = self._markets().get(f'{base}:USDT')
        if (not m or not m.get('swap') or not m.get('linear')
                or (m.get('settle') or '').upper() != 'USDT'):
            raise ccxt.BadSymbol(f'{symbol} is not a Gate.io USDT perpetual')
        return m

    @staticmethod
    def _tradable(m):
        info = m.get('info') or {}
        if info.get('in_delisting') in (True, 'true', 'True'):
            return False
        status = info.get('status')
        return status in (None, '', 'trading') and m.get('active', True) is not False

    def get_exchange_symbol(self, symbol):
        """Internal 'BTC/USDT' -> ccxt 'BTC/USDT:USDT'. Always the swap form,
        even when the market list is unavailable - never the spot symbol."""
        try:
            return self._market(symbol)['symbol']
        except Exception:
            base = self.normalize_symbol(symbol or '')
            return f'{base}:USDT' if base else symbol

    def supported_pairs(self, max_age_s=3600):
        """Internal symbols of every tradable Gate USDT perpetual."""
        now = time.time()
        if self._supported and (now - self._supported[0]) < max_age_s:
            return self._supported[1]
        out = set()
        for sym, m in self._markets().items():
            if (m.get('swap') and m.get('linear') and (m.get('settle') or '').upper() == 'USDT'
                    and (m.get('quote') or '').upper() == 'USDT' and self._tradable(m)):
                out.add(self.normalize_symbol(sym))
        self._supported = (now, out)
        return out

    def supports_symbol(self, symbol):
        try:
            return self.normalize_symbol(symbol) in self.supported_pairs()
        except Exception:
            return False

    def tradable_market(self, market):
        """The subset of the engine's shared market-data dict this exchange can
        actually trade. An unreadable market list yields nothing (fail closed)."""
        try:
            ok = self.supported_pairs()
        except Exception as e:
            logger.warning(f"[user {self.user_id}] {LABEL} market list unavailable - "
                           f"no entries this cycle: {self._safe(e)}")
            return {}
        return {p: m for p, m in market.items() if self.normalize_symbol(p) in ok}

    def contract_size(self, symbol):
        cs = _dec(self._market(symbol).get('contractSize'))
        if cs <= 0:
            raise ValueError(f'{symbol}: contract size unavailable')
        return cs

    def min_contracts(self, symbol):
        lim = ((self._market(symbol).get('limits') or {}).get('amount') or {}).get('min')
        return max(1, int(math.ceil(float(lim or 0))))

    def to_contracts(self, symbol, base_amount):
        """Whole contracts for a base amount, rounded DOWN (never up: rounding
        up would take more risk than was sized)."""
        q = (_dec(base_amount) / self.contract_size(symbol)) + _EPS
        return int(q.to_integral_value(rounding=ROUND_FLOOR)) if q > 0 else 0

    def to_base(self, symbol, contracts):
        return float(abs(_dec(contracts)) * self.contract_size(symbol))

    # ── account ─────────────────────────────────────────────────────
    def _futures_account(self):
        """The raw USDT futures account object."""
        bal = self._client.fetch_balance({'type': 'swap', 'settle': SETTLE}) or {}
        info = bal.get('info')
        if isinstance(info, list):
            rows = [r for r in info if isinstance(r, dict)]
            info = next((r for r in rows if str(r.get('currency', 'USDT')).upper() == 'USDT'),
                        rows[0] if rows else None)
        if not isinstance(info, dict):
            raise ValueError('futures account missing from the balance reply')
        return info

    @staticmethod
    def _field(acct, name):
        value = acct.get(name)
        if value in (None, ''):
            raise ValueError(f'{name} missing from the balance reply')
        return float(value)

    def get_actual_balance(self, currency='USDT'):
        try:
            return self._field(self._futures_account(), 'available')
        except Exception as e:
            logger.error(f"Error fetching actual balance: {self._safe(e)}")
            raise

    def get_actual_wallet_balance(self, currency='USDT'):
        try:
            return self._field(self._futures_account(), 'total')
        except Exception as e:
            logger.error(f"Error fetching actual wallet balance: {self._safe(e)}")
            raise

    def get_balance(self, currency='USDT'):
        if self.dry_run:
            return 10000.0
        try:
            return self._field(self._futures_account(), 'available')
        except Exception as e:
            logger.error(f"Error fetching balance: {self._safe(e)}")
            return 0.0

    def get_wallet_balance(self, currency='USDT'):
        """Realised wallet equity. Gate's `total` excludes unrealised PnL, the
        same quantity as Binance's totalWalletBalance."""
        if self.dry_run:
            return 10000.0
        try:
            return self._field(self._futures_account(), 'total')
        except Exception as e:
            logger.error(f"Error fetching wallet balance: {self._safe(e)}")
            return 0.0

    def fetch_venue_account_id(self):
        uid = self._futures_account().get('user')
        if uid in (None, '', 0):
            raise ValueError('Gate futures account UID unavailable')
        return str(uid)

    def fetch_funding_history(self, symbol, since, limit):
        market = self._market(symbol)
        rows = self._client.privateFuturesGetSettleAccountBook({
            'settle': SETTLE, 'contract': market['id'], 'type': 'fund',
            'from': since // 1000, 'limit': limit,
        })
        if not isinstance(rows, list):
            return None
        result = []
        for row in rows:
            if row.get('contract') != market['id'] or row.get('type') != 'fund':
                raise ValueError('unattributed Gate funding history row')
            result.append({'symbol': market['symbol'], 'currency': market['settle'],
                           'id': row.get('id'), 'timestamp': int(_dec(row['time']) * 1000),
                           'amount': row['change'], 'info': row})
        return result

    def get_marked_equity_snapshot(self):
        account = self._futures_account()
        if (account.get('in_dual_mode') in (True, 'true', 'True') or
                account.get('enable_credit') in (True, 'true', 'True') or
                account.get('margin_mode') not in (None, '', 0, '0')):
            raise ValueError('unsupported Gate margin account mode')
        equity = self._field(account, 'total') + self._field(account, 'unrealised_pnl')
        cashflow = self._field(account['history'], 'dnw')
        native = str(account['user'])
        return equity, cashflow, native

    def get_marked_equity(self):
        account = self._futures_account()
        return self._field(account, 'total') + self._field(account, 'unrealised_pnl')

    def get_margin_snapshot(self, require_positive=True):
        """The same structure the Binance handler returns:
        {wallet, available, position_margin, order_margin}. Raises (the caller
        then sends no entries) when a figure is missing or is not a finite
        number of zero or more, the account is in dual/hedge mode, or it is
        not a classic futures account.

        Margin in use is never under-reported. Gate's `total` is position
        margin + order margin + available, so `total - available` is what the
        account has locked. Gate has answered `position_margin` 0 with an
        isolated position open (2026-10-11: total 11.10, available 10.32,
        both margin figures 0), which left the 50% account cap unenforced.
        When the two margin figures add up to less than what is locked, the
        difference is counted as position margin: the larger figure wins."""
        if self.public_only:
            raise RuntimeError('no credentials - margin snapshot unavailable')
        acct = self._futures_account()
        if acct.get('in_dual_mode') in (True, 'true', 'True'):
            raise RuntimeError('dual (hedge) position mode is not supported')
        mode = acct.get('margin_mode')
        if mode not in (None, '') and str(mode) != '0':
            raise RuntimeError('only the classic futures account mode is supported')
        out = {'wallet': self._field(acct, 'total'),
               'available': self._field(acct, 'available'),
               'position_margin': self._field(acct, 'position_margin'),
               'order_margin': self._field(acct, 'order_margin')}
        for name, value in out.items():
            if not math.isfinite(value) or value < 0:
                raise ValueError(f'{name} in the balance reply is not a finite number of zero or more')
        if require_positive and out['wallet'] <= 0:
            raise ValueError('wallet balance is not positive')
        locked = out['wallet'] - out['available']
        if locked > out['position_margin'] + out['order_margin']:
            out['position_margin'] = locked - out['order_margin']
        return out

    # ── leverage / margin mode ──────────────────────────────────────
    def setup_futures_symbol(self, symbol, atr_pct=None):
        """Isolated margin at the configured leverage, VERIFIED from the
        exchange's reply. False (no entry) if the market is unsupported, the
        mode is not isolated one-way, or the resulting leverage differs."""
        if self.market_type != 'futures' or self.dry_run:
            return True
        leverage = self._calculate_dynamic_leverage(atr_pct)
        if self._leverage_cache.get(symbol) == leverage:
            return True
        self._leverage_cache.pop(symbol, None)
        if self.margin_mode != 'isolated':
            logger.error(f"[{symbol}] {LABEL}: only isolated margin is supported "
                         f"(configured: {self.margin_mode}) - no entry")
            return False
        try:
            m = self._market(symbol)
            if not self._tradable(m):
                logger.warning(f"[{symbol}] {LABEL} market is not trading - no entry")
                return False
            max_lev = ((m.get('limits') or {}).get('leverage') or {}).get('max')
            if max_lev and leverage > float(max_lev):
                logger.warning(f"[{symbol}] {LABEL} allows at most {max_lev}x; "
                               f"{leverage}x is configured - no entry")
                return False
            resp = self._client.set_leverage(leverage, m['symbol'])
        except Exception as e:
            logger.error(f"[{symbol}] {LABEL} leverage setup failed "
                         f"({self._category(e)}): {self._safe(e)}")
            return False
        if not self._leverage_confirmed(resp, leverage):
            logger.error(f"[{symbol}] {LABEL} did not confirm isolated {leverage}x - no entry")
            return False
        self._leverage_cache[symbol] = leverage
        logger.info(f"[{symbol}] Futures: {leverage}x leverage, isolated margin ({LABEL}, verified)")
        return True

    @staticmethod
    def _leverage_confirmed(resp, leverage):
        """Does Gate's echoed position really say isolated `leverage`x one-way?

        Three fields decide it:
          leverage         the ISOLATED leverage. '0' means the position is on
                           cross margin instead, so it must match AND be > 0.
          mode             'single' in one-way mode, 'dual_*' in hedge mode.
          pos_margin_mode  Gate's own word for it: 'isolated' or 'cross'.

        `cross_leverage_limit` is deliberately NOT part of this. It is the
        leverage that would apply IF the position were on cross margin, and
        Gate keeps it at the contract's default (75 on BNB_USDT) whatever the
        isolated leverage is. Requiring it to be 0 rejected a correctly set
        isolated position and cost a real canary attempt on 2026-10-02:
        Gate had answered leverage='10', mode='single',
        pos_margin_mode='isolated', cross_leverage_limit='75'.

        A MISSING pos_margin_mode is accepted: older Gate replies omit it and
        a leverage above zero already means isolated, so the field is
        corroboration rather than the only evidence. A present one that says
        anything but 'isolated' fails.
        """
        if not isinstance(resp, dict):          # a list reply means dual mode
            return False
        try:
            got = float(resp.get('leverage') or 0)
        except (TypeError, ValueError):
            return False
        if got <= 0 or abs(got - float(leverage)) > 1e-9:
            return False
        if (resp.get('mode') or 'single') != 'single':
            return False
        return str(resp.get('pos_margin_mode') or 'isolated').strip().lower() == 'isolated'

    # ── positions ───────────────────────────────────────────────────
    def fetch_positions_cached(self, max_age_s=30):
        """Open positions in the engine's structure: `contracts` is the BASE
        size (coins) and info.positionAmt is the signed base size, exactly
        what the Binance handler exposes. Raises on dual-mode positions."""
        now = time.time()
        if self._positions_cache and (now - self._positions_cache[0]) < max_age_s:
            return self._positions_cache[1]
        raw = self._client.fetch_positions(None, {'type': 'swap', 'settle': SETTLE})
        if not isinstance(raw, list):
            raise ValueError('invalid Gate futures position response')
        live = []
        for p in raw:
            info = dict(p.get('info') or {})
            size = Decimal(str(info['size']))
            if not size.is_finite() or not p.get('symbol'):
                raise ValueError('invalid Gate position evidence')
            if size == 0:
                continue
            if (info.get('mode') or 'single') != 'single':
                raise RuntimeError('dual (hedge) mode position on the account - not supported')
            sym = p.get('symbol')
            m = self._markets().get(sym) or {}
            cs = _dec(m.get('contractSize') or p.get('contractSize'))
            if cs <= 0:
                raise ValueError(f'{sym}: contract size unavailable for an open position')
            base = float(abs(size) * cs)
            signed = base if size > 0 else -base
            info.update({'positionAmt': repr(signed),
                         'markPrice': info.get('mark_price'),
                         'unRealizedProfit': info.get('unrealised_pnl'),
                         'initialMargin': info.get('margin')})
            q = dict(p)
            q.update({'info': info, 'contracts': base, 'contractSize': 1.0,
                      'side': 'long' if size > 0 else 'short',
                      'gate_contracts': float(abs(size))})
            live.append(q)
        self._positions_cache = (now, live)
        return live

    # ── order normalisation ─────────────────────────────────────────
    def _normalize_order(self, order):
        """A ccxt Gate order with amounts converted to base units."""
        o = dict(order or {})
        sym = o.get('symbol')
        info = o.get('info') or {}
        try:
            cs = self.contract_size(sym)
        except Exception:
            return o
        size = abs(_dec(info.get('size'), default=str(o.get('amount') or 0)))
        left = abs(_dec(info.get('left'), default=str(o.get('remaining') or 0)))
        o['amount'] = float(size * cs)
        o['remaining'] = float(left * cs)
        o['filled'] = float(max(size - left, Decimal(0)) * cs)
        reduce_only = info.get('is_reduce_only')
        if reduce_only is not None:
            o['reduceOnly'] = reduce_only in (True, 'true', 'True')
        return o

    def _entry_state(self, order, symbol):
        """(status, filled_base, avg_price) for a regular futures order."""
        if not isinstance(order, dict):
            return ('unknown', 0.0, None)
        info = order.get('info') if isinstance(order.get('info'), dict) else {}
        try:
            cs = self.contract_size(symbol)
            if info.get('size') in (None, ''):
                return ('unknown', 0.0, None)
            size = abs(_dec(info.get('size')))
            left = abs(_dec(info.get('left')))
            filled = float(max(size - left, Decimal(0)) * cs)
            px = _dec(info.get('fill_price'))
            avg = float(px) if px > 0 else None
        except Exception:
            return ('unknown', 0.0, None)
        status = str(info.get('status') or '').lower()
        finish = str(info.get('finish_as') or '').lower()
        if status == 'open':
            return ('open', filled, avg)
        if status == 'finished':
            if finish in _FILLED:
                return ('closed', filled, avg)
            # cancelled / ioc / poc / liquidated / reduce_only / ... : the
            # order is over. Whatever filled is a real position.
            return ('closed' if filled > 0 else 'gone', filled, avg)
        return ('unknown', filled, avg)

    # ── entries ─────────────────────────────────────────────────────
    def place_limit_entry(self, symbol, side, amount, price, client_id=None):
        """Resting limit ENTRY (not reduce-only). `amount` is in base units.

        Returns the order dict, None when nothing could have been sent, or
        {'error': 'rejected'|'unknown', 'message': <internal category>}:
        'rejected' is a definitive refusal, 'unknown' means the order may
        exist and must NOT be re-sent.
        """
        if self.public_only:
            logger.error(f"[{symbol}] refusing a limit order: no credentials")
            return None
        try:
            m = self._market(symbol)
            contracts = self.to_contracts(symbol, amount)
            price = self.rules.format_price(symbol, price)
            min_contracts = self.min_contracts(symbol)
        except Exception as e:
            logger.error(f"[{symbol}] could not round the limit order: {self._safe(e)}")
            return None
        if not self._tradable(m):
            logger.warning(f"[{symbol}] {LABEL} market is not trading - order not sent")
            return None
        if contracts < min_contracts or price <= 0:
            logger.warning(f"[{symbol}] {amount} is below one {LABEL} order "
                           f"({min_contracts} contract(s) of {m.get('contractSize')}) - not sent")
            return None
        if self.dry_run:
            logger.info(f"[DRY RUN] limit {side} {contracts} contracts {symbol} @ {price}")
            return {'id': 'dryrun', 'status': 'open'}
        try:
            # The row's own id travels with the order as Gate's `text`, so an
            # order whose reply is lost can be found again by it.
            if client_id:
                order = self._client.create_order(m['symbol'], 'limit',
                                                  'buy' if side == 'LONG' else 'sell', contracts, price,
                                                  {'text': 't-' + str(client_id)})
            else:
                order = self._client.create_order(m['symbol'], 'limit',
                                                  'buy' if side == 'LONG' else 'sell', contracts, price)
        except Exception as e:
            cat = self._category(e)
            if isinstance(e, ccxt.ExchangeError) and cat not in xerr.AMBIGUOUS:
                logger.error(f"[{symbol}] limit order REJECTED ({cat}): {self._safe(e)}")
                return {'error': 'rejected', 'message': cat}
            logger.error(f"[{symbol}] limit order UNKNOWN STATE ({cat}): {self._safe(e)}")
            return {'error': 'unknown', 'message': cat}
        if not isinstance(order, dict) or not order.get('id'):
            logger.error(f"[{symbol}] limit order reply carried no id - UNKNOWN STATE")
            return {'error': 'unknown', 'message': xerr.UNKNOWN}
        out = self._normalize_order(order)
        logger.info(f"[{symbol}] limit {side} {contracts} contracts ({out.get('amount')}) @ {price} "
                    f"resting (id {out.get('id')})")
        return out

    def find_entry_by_client_id(self, symbol, client_id):
        """Find the entry order that carries `client_id`: ('found', order id),
        ('absent', None) or ('unknown', None).

        Gate keeps a custom id in the order's `text` ('t-<id>'). A finished
        order can be fetched BY that text only for a short while, so both the
        open orders and the recent finished ones of the contract are listed
        and matched on it. 'absent' needs both lists read successfully and no
        match; any failure, or more than one match, is 'unknown'.
        """
        if self.dry_run or self.public_only or not client_id:
            return ('unknown', None)
        want = 't-' + str(client_id)
        try:
            m = self._market(symbol)
            rows = list(self._client.fetch_open_orders(m['symbol']) or [])
            rows += list(self._client.fetch_closed_orders(m['symbol'], None, 100) or [])
        except Exception as e:
            logger.warning(f"[{symbol}] could not look up client order id {client_id} "
                           f"({self._category(e)}): {self._safe(e)} - unknown")
            return ('unknown', None)
        ids = set()
        for o in rows:
            if not isinstance(o, dict):
                return ('unknown', None)
            info = o.get('info') if isinstance(o.get('info'), dict) else {}
            if want in (str(info.get('text') or ''), str(o.get('clientOrderId') or '')) and o.get('id'):
                ids.add(str(o['id']))
        if len(ids) == 1:
            return ('found', ids.pop())
        if not ids:
            return ('absent', None)
        logger.warning(f"[{symbol}] {len(ids)} orders carry client order id {client_id} - not taken")
        return ('unknown', None)

    def fetch_entry_order(self, symbol, order_id):
        """(status, filled_base, avg): 'open' | 'closed' | 'gone' | 'unknown',
        with the same meaning as the Binance handler. Only a definitive
        ORDER_NOT_FOUND is 'gone'; every other failure is 'unknown'."""
        if self.dry_run or self.public_only:
            return ('gone', 0.0, None)
        try:
            m = self._market(symbol)
            o = self._client.fetch_order(str(order_id), m['symbol'])
        except Exception as e:
            if xerr.is_order_not_found(e, EXCHANGE_ID):
                logger.warning(f"[{symbol}] order {order_id} not found on {LABEL}")
                return ('gone', 0.0, None)
            logger.warning(f"[{symbol}] could not verify order {order_id} "
                           f"({self._category(e)}): {self._safe(e)} - state unknown")
            return ('unknown', 0.0, None)
        state = self._entry_state(o, symbol)
        if state[0] == 'unknown':
            logger.warning(f"[{symbol}] unreadable reply for order {order_id} - state unknown")
        return state

    def cancel_order(self, order_id, symbol):
        """Cancel a regular order or, for a 'trg-' id, a price-triggered
        order. True only when Gate confirmed the cancellation."""
        if self.dry_run or not order_id or order_id == 'local_stop':
            return True
        try:
            m = self._market(symbol)
            if is_trigger_id(order_id):
                self._client.cancel_order(_raw_trigger_id(order_id), m['symbol'], {'stop': True})
            else:
                self._client.cancel_order(str(order_id), m['symbol'])
            return True
        except Exception as e:
            logger.warning(f"[{symbol}] Could not cancel order {order_id} "
                           f"({self._category(e)}): {self._safe(e)}")
            return False

    # ── protection (stop-loss / take-profit) ────────────────────────
    def find_protection_by_client_id(self, symbol, client_id):
        if self.dry_run or self.public_only:
            return 'unknown', None
        try:
            market = self._market(symbol)
            ids = set()
            for status in ('open', 'finished'):
                orders = self._client.privateFuturesGetSettlePriceOrders({
                    'settle': SETTLE, 'contract': market['id'], 'status': status, 'limit': 100,
                })
                if not isinstance(orders, list) or len(orders) >= 100:
                    return 'unknown', None
                for order in orders:
                    initial = order.get('initial') or {}
                    if initial.get('text') == f't-{client_id}':
                        oid = order.get('id_string') or order.get('id')
                        if not oid or initial.get('contract') != market['id']:
                            return 'unknown', None
                        ids.add(f'{TRIGGER_PREFIX}{oid}')
            if len(ids) == 1:
                return 'found', ids.pop()
            return ('unknown' if ids else 'absent'), None
        except Exception:
            return 'unknown', None

    def place_stop_loss_order(self, symbol, trade_side, amount, stop_price, client_id=None):
        return self._place_protection('SL', symbol, trade_side, amount, stop_price, client_id)

    def place_take_profit_order(self, symbol, trade_side, amount, tp_price, client_id=None):
        return self._place_protection('TP', symbol, trade_side, amount, tp_price, client_id)

    def _place_protection(self, kind, symbol, trade_side, amount, trigger_price, client_id=None):
        """A reduce-only market order on the CLOSING side, triggered at
        `trigger_price`. Returns 'trg-<id>' or None.

        The request goes to Gate's price-order endpoint through ccxt's signed
        implicit API (POST /futures/usdt/price_orders), built here field by
        field. The unified create_order() cannot be used for this in the
        installed ccxt (4.2.82): for a MARKET trigger order it runs the order
        price 0 through price_to_precision(), which raises InvalidOrder before
        anything is sent.

          initial.size        signed contracts: negative closes a long
          initial.price '0'   market order, which Gate requires to be tif 'ioc'
          initial.reduce_only true - can only shrink the position
          trigger.rule        1 = fire when price >= trigger, 2 = price <= trigger
                              SL of a long: 2, TP of a long: 1 (mirrored for a short)
          trigger.price_type  0 = last traded price

        The created order is read back; if Gate does not report it as a
        reduce-only order on the closing side it is cancelled and treated as
        a failed placement, so a protective order can never add exposure.
        """
        if self.dry_run or self.public_only:
            return None
        close_side = 'sell' if trade_side == 'LONG' else 'buy'
        try:
            m = self._market(symbol)
            contracts = self.to_contracts(symbol, amount)
            price = self.rules.format_price(symbol, trigger_price)
            if contracts < 1 or price <= 0:
                logger.error(f"[{symbol}] {kind} not placed: size rounds to zero contracts")
                return None
            falling = (kind == 'SL') == (close_side == 'sell')      # fires as price falls
            order = self._client.privateFuturesPostSettlePriceOrders({
                'settle': SETTLE,
                'initial': {'contract': m['id'],
                            'size': -contracts if close_side == 'sell' else contracts,
                            'price': '0', 'tif': 'ioc', 'reduce_only': True,
                            **({'text': f't-{client_id}'} if client_id else {})},
                'trigger': {'strategy_type': 0, 'price_type': 0,
                            'price': self._client.price_to_precision(m['symbol'], price),
                            'rule': 2 if falling else 1},
            })
        except Exception as e:
            logger.error(f"[{symbol}] Failed to place exchange-side {kind} "
                         f"({self._category(e)}): {self._safe(e)}")
            return None
        raw_id = (order or {}).get('id') if isinstance(order, dict) else None
        if not raw_id:
            logger.error(f"[{symbol}] {kind} reply carried no id")
            return None
        trigger_id = f'{TRIGGER_PREFIX}{raw_id}'
        if not self._protection_is_closing_only(trigger_id, m, close_side):
            return None
        logger.info(f"[{symbol}] Resting exchange {kind} placed: {trigger_id} @ {price} "
                    f"({contracts} contracts, reduce-only {close_side})")
        return trigger_id

    def _protection_is_closing_only(self, trigger_id, market, close_side):
        """Read the just-created trigger order back. False (after cancelling
        it) only when Gate positively reports it is NOT reduce-only or is on
        the wrong side. An unreadable order is left for the caller's own
        verification, which treats it as unverified."""
        try:
            o = self._client.fetch_order(_raw_trigger_id(trigger_id), market['symbol'], {'stop': True})
            initial = ((o or {}).get('info') or {}).get('initial') or {}
        except Exception as e:
            logger.warning(f"[{market['symbol']}] could not read back {trigger_id} "
                           f"({self._category(e)}) - left for verification")
            return True
        if not initial:
            return True
        reduce_only = initial.get('is_reduce_only', initial.get('reduce_only'))
        close_all = initial.get('is_close', initial.get('close'))
        size = _dec(initial.get('size'))
        safe = (reduce_only in (True, 'true', 'True')) or (close_all in (True, 'true', 'True'))
        right_side = (size < 0) if close_side == 'sell' else (size > 0)
        if safe and (right_side or size == 0):
            return True
        logger.critical(f"[{market['symbol']}] {trigger_id} is NOT a reduce-only closing order "
                        f"(reduce_only={reduce_only}, size={size}) - cancelling it")
        self.cancel_order(trigger_id, market['symbol'])
        return False

    def fetch_order_status(self, order_id, symbol):
        """State of a bracket order as {'status': ...}:
          'open'    live and protecting
          'closed'  fired (trigger order: finish_as 'succeeded')
          'stale'   cancelled / failed / expired / invalid
          'gone'    DEFINITIVELY unknown to Gate (ORDER_NOT_FOUND / AUTO_ORDER_NOT_FOUND)
          'unknown' could not be verified - never treated as missing
        """
        if self.dry_run or not order_id or order_id == 'local_stop':
            return None
        trigger = is_trigger_id(order_id)
        try:
            m = self._market(symbol)
            if trigger:
                o = self._client.fetch_order(_raw_trigger_id(order_id), m['symbol'], {'stop': True})
            else:
                o = self._client.fetch_order(str(order_id), m['symbol'])
        except Exception as e:
            if xerr.is_order_not_found(e, EXCHANGE_ID):
                return {'status': 'gone'}
            logger.warning(f"[{symbol}] could not verify order {order_id} "
                           f"({self._category(e)}): {self._safe(e)} - state unknown")
            return {'status': 'unknown'}
        if not isinstance(o, dict) or not isinstance(o.get('info'), dict):
            logger.warning(f"[{symbol}] malformed reply for order {order_id} - state unknown")
            return {'status': 'unknown'}
        if not trigger:
            st, _filled, avg = self._entry_state(o, symbol)
            mapped = {'open': 'open', 'closed': 'closed', 'gone': 'stale'}.get(st, 'unknown')
            return {'status': mapped, 'average': avg, 'price': o.get('price')}
        info = o['info']
        status = str(info.get('status') or '').lower()
        finish = str(info.get('finish_as') or '').lower()
        if status == 'open':
            mapped = 'open'
        elif status == 'finished':
            if finish == 'succeeded':
                mapped = 'closed'
            elif finish in ('cancelled', 'canceled', 'failed', 'expired'):
                mapped = 'stale'
            else:
                mapped = 'unknown'
        elif status == 'invalid':
            mapped = 'stale'
        else:
            # 'inactive' or anything unrecognised: neither proven live nor
            # proven dead.
            mapped = 'unknown'
        if mapped == 'unknown':
            logger.warning(f"[{symbol}] unrecognised trigger state {status!r}/{finish!r} "
                           f"on {order_id} - state unknown")
        initial = info.get('initial') or {}
        return {'status': mapped, 'average': None,
                'execution_order_id': str(info['trade_id']) if info.get('trade_id') else None,
                'price': (info.get('trigger') or {}).get('price'),
                'reduce_only': initial.get('is_reduce_only', initial.get('reduce_only')),
                'algo_status': f'{status}/{finish}' if finish else status}

    # ── close ───────────────────────────────────────────────────────
    def close_position(self, symbol, side, amount):
        """Flatten with a reduce-only market order. Reduce-only is what keeps
        a size mismatch from opening the opposite position."""
        if self.public_only:
            logger.error(f"[{symbol}] refusing to close: this client has no credentials")
            return False
        if self.dry_run:
            logger.info(f"[DRY RUN] close {side} {amount} {symbol}")
            return True
        try:
            m = self._market(symbol)
            contracts = self.to_contracts(symbol, amount)
        except Exception as e:
            logger.error(f"[{symbol}] close failed: {self._safe(e)}")
            return False
        if contracts <= 0:
            return False
        try:
            order = self._client.create_order(m['symbol'], 'market',
                                              'sell' if side == 'LONG' else 'buy', contracts, None,
                                              {'reduceOnly': True})
            self._positions_cache = None
            logger.info(f"[{symbol}] closed {side} {contracts} contracts (reduce-only)")
            return self._normalize_order(order) if isinstance(order, dict) else {'id': None}
        except Exception as e:
            logger.error(f"[{symbol}] close failed ({self._category(e)}): {self._safe(e)}")
            return False

    # ── account-level listings (orphan detection) ───────────────────
    def fetch_account_open_orders(self):
        """Every resting REGULAR futures order on the account, base units.
        Raises when the list may be incomplete."""
        raw = self._client.fetch_open_orders(None, None, OPEN_ORDER_PAGE,
                                             {'type': 'swap', 'settle': SETTLE}) or []
        if len(raw) >= OPEN_ORDER_PAGE:
            raise RuntimeError('too many open orders to reconcile in one page')
        return [self._normalize_order(o) for o in raw]

    def fetch_account_trigger_orders(self):
        """Every open price-triggered order on the account, in the shape the
        runtime's orphan check reads algo orders in (`algoId` carries the
        'trg-' id that is stored on trade rows)."""
        raw = self._client.fetch_open_orders(None, None, OPEN_ORDER_PAGE,
                                             {'type': 'swap', 'settle': SETTLE, 'stop': True}) or []
        if len(raw) >= OPEN_ORDER_PAGE:
            raise RuntimeError('too many open trigger orders to reconcile in one page')
        out = []
        for o in raw:
            sym = o.get('symbol') or ''
            qty = o.get('amount')
            try:
                qty = self.to_base(sym, qty or 0)
            except Exception:
                pass
            out.append({'algoId': f"{TRIGGER_PREFIX}{o.get('id')}", 'symbol': sym,
                        'side': (o.get('side') or '').lower(), 'quantity': qty,
                        'orderType': 'trigger'})
        return out

    # ── connection verification ─────────────────────────────────────
    def verify_connection(self, switch_hedge=False):
        """Check a key against Gate's real authenticated endpoints: account
        access, the USDT futures account (futures permission), one-way mode,
        market access and - without placing anything - whether the key may
        trade. Returns {'wallet', 'available', 'markets', 'trade_scope',
        'switched_mode'}; raises GateVerificationError with a safe message.

        switch_hedge=True (the account holder pressed Connect, and the page
        says this happens): an account in dual (hedge) mode is switched to
        one-way - only when it holds no position and no open order. The one
        change this check can make; without it nothing is changed."""
        try:
            acct = self._futures_account()
            wallet = self._field(acct, 'total')
            available = self._field(acct, 'available')
        except Exception as e:
            cat = self._category(e)
            label = (xerr.gate_error_label(e) or '').upper()
            logger.warning(f"[user {self.user_id}] {LABEL} key check failed ({cat}): {self._safe(e)}")
            if label == 'USER_NOT_FOUND' or isinstance(e, ccxt.AccountNotEnabled):
                raise GateVerificationError(
                    'futures_not_enabled',
                    'Your Gate.io USDT perpetual futures account is not opened yet. Open it '
                    'in Gate.io and transfer USDT into it, then connect again.')
            if isinstance(e, ccxt.PermissionDenied) or label in ('FORBIDDEN', 'READ_ONLY'):
                raise GateVerificationError(
                    'futures_permission',
                    'This key cannot read your Gate.io futures account. In Gate.io open the '
                    'APIv4 key and turn ON Perpetual Futures (USDT).')
            if cat == xerr.AUTHENTICATION:
                raise GateVerificationError(
                    'auth',
                    'Gate.io rejected the API key. Check that the key and secret are correct '
                    'and active, and that the key allows this server\'s IP address.')
            if cat in (xerr.NETWORK, xerr.EXCHANGE_UNAVAILABLE, xerr.RATE_LIMIT):
                raise GateVerificationError(
                    'network', 'Gate.io could not be reached. Try again shortly.')
            raise GateVerificationError(
                'unreadable', 'Gate.io did not return your futures account. Try again shortly.')

        switched = False
        if acct.get('in_dual_mode') in (True, 'true', 'True'):
            if not switch_hedge:
                raise GateVerificationError(
                    'hedge_mode',
                    'Your Gate.io futures account is in dual (hedge) position mode. Switch it to '
                    'one-way (single) mode in Gate.io, then connect again.')
            switched = self.switch_to_one_way()

        try:
            markets = len(self.supported_pairs())
        except Exception as e:
            logger.warning(f"[user {self.user_id}] {LABEL} market list failed: {self._safe(e)}")
            raise GateVerificationError(
                'network', 'Gate.io market data could not be read. Try again shortly.')
        if not markets:
            raise GateVerificationError(
                'no_markets', 'No Gate.io USDT perpetual markets are available to this key.')

        return {'wallet': wallet, 'available': available, 'markets': markets,
                'trade_scope': self._probe_trade_scope(), 'switched_mode': switched}

    def switch_to_one_way(self):
        """Turn dual (hedge) position mode off on the USDT futures account.

        Only with nothing open: Gate.io refuses the switch while a position or
        an order is open, and a position opened in hedge mode is not one this
        bot could manage - so it checks first and leaves the account as it
        was. True once the account reads one-way; GateVerificationError
        (safe message) otherwise."""
        try:
            raw = self._client.fetch_positions(None, {'type': 'swap', 'settle': SETTLE})
            if not isinstance(raw, list):
                raise ValueError('invalid Gate futures position response')
            held = sorted({p.get('symbol') or '?' for p in raw
                           if _dec((p.get('info') or {}).get('size')) != 0})
            orders = self.fetch_account_open_orders() + self.fetch_account_trigger_orders()
        except Exception as e:
            logger.warning(f"[user {self.user_id}] {LABEL} pre-switch read failed: {self._safe(e)}")
            raise GateVerificationError(
                'hedge_mode',
                'Your Gate.io futures account is in dual (hedge) position mode and its positions '
                'could not be read to switch it safely. Switch it to one-way (single) mode in '
                'Gate.io, then connect again.')
        if held:
            raise GateVerificationError(
                'hedge_mode_open',
                'Your Gate.io futures account is in dual (hedge) position mode and has open '
                f'positions ({", ".join(held[:5])}). Close them, or switch to one-way (single) '
                'mode in Gate.io yourself, then connect again.')
        if orders:
            raise GateVerificationError(
                'hedge_mode_orders',
                'Your Gate.io futures account is in dual (hedge) position mode and has '
                f'{len(orders)} open order(s). Cancel them, or switch to one-way (single) mode '
                'in Gate.io yourself, then connect again.')
        try:
            self._client.set_position_mode(False, None, {'settle': SETTLE})
            acct = self._futures_account()
        except Exception as e:
            logger.warning(f"[user {self.user_id}] {LABEL} position-mode switch failed: {self._safe(e)}")
            raise GateVerificationError(
                'hedge_mode_switch',
                'Gate.io did not accept the switch to one-way mode (the key may lack trade '
                'permission). Switch it to one-way (single) mode in Gate.io, then connect again.')
        if acct.get('in_dual_mode') in (True, 'true', 'True'):
            raise GateVerificationError(
                'hedge_mode_switch',
                'Gate.io still reports dual (hedge) mode. Switch it to one-way (single) mode in '
                'Gate.io, then connect again.')
        self._positions_cache = None
        logger.info(f"[user {self.user_id}] {LABEL} futures account switched from hedge to one-way mode "
                    f"(nothing was open)")
        return True

    def _probe_trade_scope(self):
        """Whether the key may TRADE futures, found without placing or
        changing anything: cancelling an order id that cannot exist is
        answered ORDER_NOT_FOUND for a trading key and refused for a
        read-only one."""
        try:
            probe = self._market('BTC/USDT')['symbol']
        except Exception:
            probe = next(iter(sorted(self.supported_pairs())), None)
            probe = self.get_exchange_symbol(probe) if probe else None
        if not probe:
            return 'unconfirmed'
        try:
            self._client.cancel_order('1', probe)
            return 'confirmed'
        except Exception as e:
            cat = self._category(e)
            if cat == xerr.ORDER_NOT_FOUND:
                return 'confirmed'
            if cat == xerr.AUTHENTICATION:
                logger.warning(f"[user {self.user_id}] {LABEL} key has no futures trading scope")
                raise GateVerificationError(
                    'read_only',
                    'This key can read your account but cannot place trades. In Gate.io open '
                    'the APIv4 key and set Perpetual Futures (USDT) to Read and Trade.')
            if cat in (xerr.NETWORK, xerr.EXCHANGE_UNAVAILABLE, xerr.RATE_LIMIT):
                raise GateVerificationError(
                    'network', 'Gate.io could not be reached. Try again shortly.')
            logger.info(f"[user {self.user_id}] {LABEL} trade-scope probe inconclusive ({cat})")
            return 'unconfirmed'
