import copy
import logging

from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter
from core.exchange_factory import (has_execution_adapter, live_execution_enabled,
                                   user_exchange_id)

logger = logging.getLogger(__name__)

def settings_fingerprint(st):
    return (
        st.get('api_key_enc'), st.get('api_secret_enc'),
        st.get('risk_per_trade_percent'), st.get('max_open_trades'),
        st.get('daily_loss_limit_percent'),
        st.get('strategy_mode'), st.get('paper_mode'),
        st.get('health_status'),
    )

class UserRuntime:
    def __init__(self, user_id, email, config, api_key, api_secret, settings,
                 exchange_id=None):
        """`exchange_id` is the exchange of this user's one active connection.
        None (the default) keeps the platform exchange from the config."""
        self.user_id = user_id
        self.email = email
        self.settings = settings
        self.fingerprint = settings_fingerprint(settings)

        cfg = copy.deepcopy(config)
        risk = cfg.setdefault('risk', {})
        if settings.get('risk_per_trade_percent'):
            risk['risk_per_trade_percent'] = float(settings['risk_per_trade_percent'])
        if settings.get('max_open_trades'):
            risk['max_open_trades'] = int(settings['max_open_trades'])
        if settings.get('daily_loss_limit_percent'):
            risk['daily_loss_limit_percent'] = float(settings['daily_loss_limit_percent'])
        self.paper = bool(settings.get('paper_mode'))
        self.credentialless = self.paper and not (api_key and api_secret)
        if exchange_id and not self.credentialless:
            cfg['exchange'] = exchange_id      # this user's own exchange
        self.config = cfg

        if cfg.get('exchange') == 'gateio' and not self.credentialless:
            # Gate.io sizes, symbols and protective orders differ from
            # Binance's; all of that is inside the adapter.
            from core.gateio_handler import GateioHandler
            self.exchange = GateioHandler(
                cfg, api_key=api_key, api_secret=api_secret, user_id=user_id)
        else:
            self.exchange = ExchangeHandler(
                cfg, api_key=api_key, api_secret=api_secret, user_id=user_id,
                allow_env_fallback=not self.credentialless)
        self.exchange.ensure_one_way_position_mode()    # engine-only; was inside the constructor

        self.wallet_balance = 0.0
        self.available_balance = 0.0
        self.credentials_ok = True
        self.can_enter = False

        self.startup_preflight_complete = False
        self.health_status = settings.get('health_status', 'READY')
        self.safe_mode_reason = settings.get('safe_mode_reason')
        self.last_safe_mode_reason = None

    def _trigger_safe_mode(self, reason, message, notifier, db):
        if self.health_status != 'SAFE':
            self.health_status = 'SAFE'
            self.safe_mode_reason = reason
            db.set_user_health_status(self.user_id, 'SAFE', reason)
        logger.warning(f"[user {self.user_id}] {message}")
        if notifier and self.last_safe_mode_reason != reason:
            alert_text = f"⚠️ *Safety Gate Triggered*\n\nReason: `{reason}`\nDetails: {message}\nTrading is halted until resolved."
            # notify_user delivers to the linked chat; send_message goes to
            # the owner channel. The old code passed (user_id, message) as
            # positional args to send_message(message, chat_id) — swapping
            # the two — so neither the user nor the owner ever saw the alert.
            notifier.notify_user(db, {'user_id': self.user_id}, alert_text)
            notifier.send_message(alert_text)
            self.last_safe_mode_reason = reason

    def _clear_safe_mode(self, notifier, db):
        if self.health_status == 'SAFE':
            self.health_status = 'READY'
            self.safe_mode_reason = None
            db.set_user_health_status(self.user_id, 'READY', None)
            msg = f"Safety Gate Cleared. Trading resumed."
            logger.info(f"[user {self.user_id}] {msg}")
            if notifier:
                alert_text = f"✅ *{msg}*"
                notifier.notify_user(db, {'user_id': self.user_id}, alert_text)
                notifier.send_message(alert_text)
            self.last_safe_mode_reason = None

    # ------------------------------------------------------------------
    # Account-level reconciliation.
    #
    # The WHOLE exchange account is compared against EVERY live row this user
    # has (OPEN or PENDING, any strategy). The same check runs at startup and
    # on every live cycle, so a position or order that appears mid-run (a
    # manual trade on the same account, a crash between two writes) is caught
    # within one cycle instead of at the next restart.
    #
    # Correlation: run_live writes the DB row BEFORE it sends an order ("row
    # before order"), so every legitimate bot position already has a PENDING or
    # OPEN row for its symbol by the time the exchange can show it. A fill
    # that step 1 has not yet promoted is covered by its PENDING row, and a
    # partial fill is at most the row's amount. Orders are matched by the
    # stored ids (entry / stop / take-profit).
    #
    # Nothing here places, cancels or adopts anything: an orphan only raises
    # the existing, persisted SAFE_MODE, which blocks entries until /resume.
    # ------------------------------------------------------------------
    @staticmethod
    def _position_side_amount(p):
        """(side, abs size) of a ccxt position. One-way mode: positionAmt is the
        signed net size; fall back to contracts + side if it is missing."""
        info = p.get('info') or {}
        amt = float(info.get('positionAmt', 0) or 0)
        if amt == 0:
            amt = float(p.get('contracts') or 0)
            if (p.get('side') or '').lower() == 'short':
                amt = -amt
        return ('LONG' if amt > 0 else 'SHORT'), abs(amt)

    def _fetch_open_regular_orders(self):
        """Every resting regular (non-conditional) order on the account.

        Binance USD-M futures MUST be read from the futures endpoint. An
        unscoped ccxt fetch_open_orders() resolves to the SPOT endpoint
        (api/v3/openOrders) even with defaultType='future' (verified on ccxt
        4.5.68), which left orphan detection blind to every regular futures
        order. The raw futures reply is parsed with ccxt's own parser, so the
        orders have exactly the unified shape the symbol-scoped calls return.
        Raises if the account cannot be read - the caller decides what that
        means (SAFE at startup, entries held for the cycle).
        """
        ex = self.exchange
        if getattr(ex, 'exchange_id', 'binance') == 'gateio':
            # Gate.io: the adapter lists the futures account's resting orders
            # (base units) and raises when the list may be incomplete.
            return ex.fetch_account_open_orders()
        if (getattr(ex, 'exchange_id', 'binance') == 'binance'
                and getattr(ex, 'market_type', 'futures') == 'futures'):
            fn = getattr(ex.exchange, 'fapiPrivateGetOpenOrders', None)
            if fn is None:
                raise RuntimeError('futures open-orders endpoint unavailable in this ccxt build')
            ex.exchange.load_markets()          # cached after the first call; maps BOMEUSDT -> BOME/USDT:USDT
            return ex.exchange.parse_orders(fn() or [])
        opts = getattr(ex.exchange, 'options', None)
        if isinstance(opts, dict):
            opts.setdefault('fetchOpenOrders', {})['warnWithoutSymbol'] = False
            opts['warnOnFetchOpenOrdersWithoutSymbol'] = False
        return ex.exchange.fetch_open_orders() or []

    def _fetch_open_algo_orders(self):
        """Binance keeps conditional orders (stops / take-profits) in the algo
        service, which fetch_open_orders() never returns."""
        ex = self.exchange
        if getattr(ex, 'exchange_id', 'binance') == 'gateio':
            # Gate.io keeps stops / take-profits as price-triggered orders.
            return ex.fetch_account_trigger_orders()
        fn = getattr(ex.exchange, 'fapiPrivateGetOpenAlgoOrders', None)
        if fn is None or getattr(ex, 'exchange_id', 'binance') != 'binance' \
                or getattr(ex, 'market_type', 'futures') != 'futures':
            return []
        res = fn()
        if isinstance(res, list):
            return res
        return (res or {}).get('orders') or (res or {}).get('rows') or []

    def _account_orphans(self, db):
        """Return (orphan_positions, orphan_orders) for this user's account.
        Raises if the exchange cannot be read - the caller decides what an
        unreadable account means."""
        from core.supply_demand import _same_level
        ex = self.exchange
        norm = ex.normalize_symbol

        positions = ex.fetch_positions_cached(max_age_s=0) or []
        open_orders = self._fetch_open_regular_orders()
        algo_orders = self._fetch_open_algo_orders()

        live_open = [t for t in db.get_open_trades(user_id=self.user_id, include_paper=False)
                     if not getattr(t, 'is_paper', False)]
        live_pending = [t for t in db.get_pending_trades(user_id=self.user_id)
                        if not getattr(t, 'is_paper', False)]

        book, known_ids, unplaced = {}, set(), set()
        for t in live_open + live_pending:
            sym = norm(t.pair)
            b = book.setdefault(sym, {'sides': set(), 'amount': 0.0})
            b['sides'].add(t.side)
            b['amount'] += float(t.amount or 0)
            for oid in (getattr(t, 'entry_order_id', None), getattr(t, 'stop_order_id', None),
                        getattr(t, 'tp_order_id', None)):
                if oid:
                    known_ids.add(str(oid))
        for t in live_pending:
            if not getattr(t, 'entry_order_id', None):
                # Order sent but its id never saved: step 1 of run_live owns
                # this case (adopt it, or SAFE if ambiguous).
                unplaced.add((norm(t.pair), 'buy' if t.side == 'LONG' else 'sell'))

        def fmt(sym, amt):
            try:
                return float(ex.rules.format_amount(sym, amt))
            except Exception:
                return float(amt)

        orphan_positions = []
        for p in positions:
            sym = norm(p.get('symbol', ''))
            side, amt = self._position_side_amount(p)
            if not sym or amt <= 0:
                continue
            amt_n = fmt(sym, amt)
            if amt_n <= 0:
                continue                      # below one exchange step: not a position
            b = book.get(sym)
            if b is None:
                reason = 'untracked'
            elif side not in b['sides']:
                reason = 'side_mismatch'
            else:
                cap = fmt(sym, b['amount'])
                if amt_n <= cap or _same_level(amt_n, cap):
                    continue                  # tracked; partial fills are <= the row
                reason = f'size_exceeds_tracked({cap:g})'
            orphan_positions.append({'symbol': sym, 'side': side, 'amount': amt_n,
                                     'reason': reason})

        orphan_orders = []
        for o in open_orders:
            oid = str(o.get('id') or '')
            if oid in known_ids:
                continue
            sym = norm(o.get('symbol', ''))
            side = (o.get('side') or '').lower()
            reduce_only = bool(o.get('reduceOnly') or (o.get('info') or {}).get('reduceOnly') in (True, 'true'))
            if (sym, side) in unplaced and (o.get('type') or '').lower() == 'limit' and not reduce_only:
                continue
            orphan_orders.append({'id': oid, 'symbol': sym, 'side': side,
                                  'amount': o.get('amount'), 'type': o.get('type'),
                                  'kind': 'regular'})
        for o in algo_orders:
            oid = str(o.get('algoId') or o.get('orderId') or '')
            if oid and oid in known_ids:
                continue
            orphan_orders.append({'id': oid, 'symbol': norm(o.get('symbol', '')),
                                  'side': (o.get('side') or '').lower(),
                                  'amount': o.get('quantity') or o.get('origQty'),
                                  'type': o.get('orderType') or o.get('algoType') or o.get('type'),
                                  'kind': 'algo'})
        return orphan_positions, orphan_orders

    @staticmethod
    def _describe(items, order=False):
        if order:
            return '; '.join(f"{o['symbol']} {o['side']} {o['amount']} {o['type']} "
                             f"[{o['kind']} {o['id']}]" for o in items)
        return '; '.join(f"{p['symbol']} {p['side']} {p['amount']:g} ({p['reason']})"
                         for p in items)

    def _act_on_orphans(self, positions, orders, notifier, db, when):
        if positions:
            detail = self._describe(positions)
            logger.warning(f"[user {self.user_id}] ORPHAN_POSITION detected at {when}: {detail}")
            self._trigger_safe_mode('ORPHAN_POSITION', f"Orphan position(s) at {when}: {detail}",
                                    notifier, db)
            return True
        if orders:
            detail = self._describe(orders, order=True)
            logger.warning(f"[user {self.user_id}] ORPHAN_ORDER detected at {when}: {detail}")
            self._trigger_safe_mode('ORPHAN_ORDER', f"Orphan order(s) at {when}: {detail}",
                                    notifier, db)
            return True
        return False

    def reconcile_startup(self, db, notifier=None):
        if self.credentialless:
            self.startup_preflight_complete = True
            return

        # Startup reconciliation should only run once per process lifecycle.
        # It answers "Is this runtime safe to start trading?"
        # It does NOT decide "Has an operator resolved every existing SAFE condition?"
        if self.startup_preflight_complete:
            return

        from datetime import datetime, timezone
        try:
            positions, orders = self._account_orphans(db)
        except Exception as e:
            self._trigger_safe_mode('EXCHANGE_API_ERROR',
                                    f"Failed to fetch exchange state: {str(e)[:200]}", notifier, db)
            return

        self._act_on_orphans(positions, orders, notifier, db,
                             datetime.now(timezone.utc).isoformat(timespec='seconds'))
        # We do NOT clear health_status here; only an explicit /resume clears SAFE.
        self.startup_preflight_complete = True

    def reconcile_cycle(self, db, notifier=None):
        """Account-level orphan check on EVERY live cycle. Returns True only
        when new entries may proceed this cycle.

        - orphan found           -> persisted SAFE_MODE, False
        - account unreadable     -> False for this cycle only (no SAFE latch:
                                    a network blip must not need /resume);
                                    the check simply runs again next cycle
        - already SAFE           -> still checked and logged, False
        Paper runtimes are untouched.
        """
        if self.paper or self.credentialless:
            return True
        from datetime import datetime, timezone
        when = datetime.now(timezone.utc).isoformat(timespec='seconds')
        try:
            positions, orders = self._account_orphans(db)
        except Exception as e:
            logger.warning(f"[user {self.user_id}] account reconciliation unavailable at {when} "
                           f"- new entries held this cycle: {str(e)[:200]}")
            return False
        if self._act_on_orphans(positions, orders, notifier, db, when):
            return False
        return self.health_status != 'SAFE'

    def refresh_balances(self):
        if self.credentialless:
            return
        self.available_balance = self.exchange.get_balance()
        self.wallet_balance = self.exchange.get_wallet_balance()

    def __repr__(self):
        return f'<UserRuntime {self.user_id} {self.email}>'


class RuntimeRegistry:
    def __init__(self, config):
        self.config = config
        self._runtimes = {}
        self._cw = ConfigWriter()

    def _can_enter(self, u):
        if u['status'] != 'active' or not u['bot_enabled']:
            return False
        if not u.get('paper_mode') and not u['api_connected'] and u.get('role') != 'admin':
            return False
        return bool(u['sub_active'] or u['role'] == 'admin')

    def _needs_runtime(self, u, users_with_open_trades):
        if not u['api_connected'] and not u.get('paper_mode') and u.get('role') != 'admin':
            return False
        return self._can_enter(u) or u['id'] in users_with_open_trades

    def sync(self, db):
        try:
            users = db.list_trading_roster()
            with_open = {t.user_id for t in db.get_open_trades(include_paper=True) if t.user_id}
        except Exception as e:
            logger.error(f'Could not load users: {e}')
            return list(self._runtimes.values())

        wanted = {u['id']: u for u in users if self._needs_runtime(u, with_open)}

        for uid in list(self._runtimes):
            if uid not in wanted:
                logger.info(f'[user {uid}] stopped trading — removing runtime')
                old_rt = self._runtimes.pop(uid, None)
                if old_rt and hasattr(old_rt.exchange, 'close'):
                    old_rt.exchange.close()

        for uid, u in wanted.items():
            try:
                st = db.get_user_settings(uid)
            except Exception as e:
                logger.error(f'[user {uid}] could not read settings: {e}')
                continue

            existing = self._runtimes.get(uid)
            if existing is not None:
                if existing.fingerprint == settings_fingerprint(st):
                    existing.can_enter = self._can_enter(u)
                    continue
                logger.info(f'[user {uid}] settings changed — rebuilding runtime')
                old_rt = self._runtimes.pop(uid, None)
                if old_rt and hasattr(old_rt.exchange, 'close'):
                    old_rt.exchange.close()

            try:
                key = self._cw.decrypt_secret(st.get('api_key_enc'))
                secret = self._cw.decrypt_secret(st.get('api_secret_enc'))
                if not key or not secret:
                    if not st.get('paper_mode'):
                        logger.warning(f'[user {uid}] marked active but has no usable API key')
                        continue
                    key = secret = ''
                # The key belongs to ONE exchange: the user's active connection.
                # It is only ever given to that exchange's adapter, and a key
                # for an exchange without one never reaches a live runtime.
                platform_exchange = self.config.get('exchange', 'binance')
                exchange_id = (user_exchange_id(db, uid, platform_exchange)
                               if key else platform_exchange)
                if exchange_id != platform_exchange and not has_execution_adapter(exchange_id):
                    if not st.get('paper_mode'):
                        logger.warning(f'[user {uid}] connected to {exchange_id}, which has no '
                                       f'live execution adapter - no runtime')
                        continue
                    key = secret = ''          # paper needs no key; never send it elsewhere
                    exchange_id = platform_exchange
                elif (exchange_id != platform_exchange and not st.get('paper_mode')
                        and not live_execution_enabled(exchange_id, self.config)):
                    # The dashboard already refuses Live here; the engine does
                    # not rely on that and sends no real order either.
                    logger.warning(f'[user {uid}] live trading on {exchange_id} is not '
                                   f'switched on for this platform - no runtime')
                    continue
                rt = UserRuntime(uid, u["email"], self.config, key, secret, st,
                                 exchange_id=exchange_id)
                rt.can_enter = self._can_enter(u)
                self._runtimes[uid] = rt
                mode = 'trading' if rt.can_enter else 'managing open positions only'
                logger.info(f'[user {uid}] {u["email"]} — runtime started ({mode})')
                # Preflight check will be called by trading loop with notifier
            except Exception as e:
                logger.error(f'[user {uid}] could not start runtime: {e}')

        return list(self._runtimes.values())

    def drop(self, user_id):
        old_rt = self._runtimes.pop(user_id, None)
        if old_rt and hasattr(old_rt.exchange, 'close'):
            old_rt.exchange.close()

