import copy
import logging
import math

from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter
from core.exchange_factory import (has_execution_adapter, live_execution_enabled,
                                   paper_exchange_id, user_exchange_id)
from core.strategy_access import live_map, pro_map
from core.supply_demand import user_risk_percent

logger = logging.getLogger(__name__)

# Startup reconciliation cycles a network/rate-limit failure may be retried
# before it latches SAFE (about ten minutes on the 60 s cycle).
STARTUP_TRANSIENT_RETRIES = 10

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
        # This account's own "Risk per trade (%)", or None when it has no
        # usable one (unset, unreadable, outside the dashboard's range): the
        # strategy's own risk_percent sizes its entries then. Kept on this
        # runtime and handed to each sizing call - never written to a
        # strategy object, which every account shares. An unusable value is
        # skipped rather than raised: a failed constructor is an account with
        # no runtime, and nothing managing the positions it already holds.
        self.risk_percent = user_risk_percent(settings.get('risk_per_trade_percent'))
        if self.risk_percent is not None:
            risk['risk_per_trade_percent'] = self.risk_percent
        if settings.get('max_open_trades'):
            risk['max_open_trades'] = int(settings['max_open_trades'])
        if settings.get('daily_loss_limit_percent'):
            risk['daily_loss_limit_percent'] = float(settings['daily_loss_limit_percent'])
        self.paper = bool(settings.get('paper_mode'))
        self.credentialless = self.paper and not (api_key and api_secret)
        # The venue this runtime trades, whatever the platform's own exchange
        # is. A paper account that chose Gate.io must see GATE's candles and
        # size its stops from them - falling back to the platform exchange is
        # a different market, not a safer default.
        # Remember the PLATFORM venue first: rows written before venue
        # provenance existed belong to it (that is where they were opened).
        self.platform_venue = str(cfg.get('exchange', 'binance')).lower()
        if exchange_id:
            cfg['exchange'] = exchange_id
        self.config = cfg

        if cfg.get('exchange') == 'gateio':
            # Gate.io sizes, symbols and protective orders differ from
            # Binance's; all of that is inside the adapter. A credentialless
            # paper account gets a PUBLIC-DATA-ONLY Gate client: the adapter
            # never takes the platform's .env credentials.
            from core.gateio_handler import GateioHandler
            self.exchange = GateioHandler(
                cfg, api_key=api_key, api_secret=api_secret, user_id=user_id)
        else:
            self.exchange = ExchangeHandler(
                cfg, api_key=api_key, api_secret=api_secret, user_id=user_id,
                allow_env_fallback=not self.credentialless)
        # Read back from the adapter rather than the config: that is the venue
        # whose data and rules this runtime actually uses.
        self.venue = getattr(self.exchange, 'exchange_id', cfg.get('exchange'))
        # A PAPER runtime must never make a signed account-state change, even
        # when the account has stored keys. Position mode is an execution
        # setting, not a market-data read.
        if not self.paper:
            self.exchange.ensure_one_way_position_mode()  # engine-only

        self.wallet_balance = 0.0
        self.available_balance = 0.0
        self.marked_equity = None
        self.credentials_ok = True
        self.can_enter = False
        # Whether the account is Pro right now. Set by RuntimeRegistry.sync on
        # every cycle and deliberately not part of the fingerprint: a plan
        # that starts or lapses must never rebuild the runtime, and with it
        # the exchange client that is managing open positions. False until
        # it is known to be otherwise.
        self.pro = False

        self.startup_preflight_complete = False
        self.startup_transient_failures = 0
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

    def _row_venue(self, t):
        """The venue a row was EXECUTED on, lower-case.

        A row written before venue provenance existed has none: it belongs to
        the platform exchange, which is where it was opened. Guessing the
        runtime's current venue there would silently adopt a position that
        lives somewhere else.
        """
        venue = getattr(t, 'exchange', None) or getattr(self, 'platform_venue', None)
        venue = str(venue or '').strip().lower()
        return venue or None

    def _split_by_venue(self, rows):
        """(rows of this venue, rows of another venue).

        Reconciliation compares this account's rows against ONE exchange
        account. A row executed on another venue is not missing from this
        account - it is simply not here, and checking it would report a live
        position as absent (or an absent one as orphaned) in both directions.
        """
        here = str(getattr(self, 'venue', None)
                   or getattr(self.exchange, 'exchange_id', '') or '').lower()
        mine, foreign = [], []
        for t in rows:
            venue = self._row_venue(t)
            (mine if venue in (None, here) else foreign).append(t)
        return mine, foreign

    def _account_orphans(self, db):
        """Return (orphan_positions, orphan_orders) for this user's account.
        Raises if the exchange cannot be read - the caller decides what an
        unreadable account means.

        Rows executed on ANOTHER venue are set aside on `self._foreign_rows`
        (never mixed into this account's book) and reported by the reconciler
        as their own condition: a real position on a venue the bot is no
        longer watching is unmanaged, and saying so is the only honest answer.
        """
        from core.supply_demand import _same_level
        ex = self.exchange
        norm = ex.normalize_symbol

        positions = ex.fetch_positions_cached(max_age_s=0) or []
        open_orders = self._fetch_open_regular_orders()
        algo_orders = self._fetch_open_algo_orders()

        open_all = [t for t in db.get_open_trades(user_id=self.user_id, include_paper=False)
                    if not getattr(t, 'is_paper', False)]
        pending_all = [t for t in db.get_pending_trades(user_id=self.user_id)
                       if not getattr(t, 'is_paper', False)]
        live_open, foreign_open = self._split_by_venue(open_all)
        live_pending, foreign_pending = self._split_by_venue(pending_all)
        self._foreign_rows = foreign_open + foreign_pending

        book, known_ids, unplaced = {}, set(), set()
        for t in live_open + live_pending:
            sym = norm(t.pair)
            b = book.setdefault(sym, {'sides': set(), 'amount': 0.0})
            b['sides'].add(t.side)
            b['amount'] += float(t.amount or 0)
            for oid in (getattr(t, 'entry_order_id', None), getattr(t, 'stop_order_id', None),
                        getattr(t, 'tp_order_id', None),
                        # The break-even swap's replacement stop is a live
                        # exchange order the row owns: forgetting it made the
                        # resume sweep see the position's own protection as an
                        # orphan and cancel it.
                        getattr(t, 'be_stop_order_id', None)):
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

    def _act_on_orphans(self, positions, orders, notifier, db, when, foreign=None):
        if foreign:
            # A real row on another venue: the position exists, the bot is not
            # watching that exchange, and nothing here can protect it. This is
            # NOT an orphan (the exchange account it lives on was never read),
            # so it gets its own reason and its own sentence.
            venues = sorted({self._row_venue(t) or 'unknown' for t in foreign})
            detail = '; '.join(f"{t.pair} {t.side} {float(t.amount or 0):g} on "
                               f"{self._row_venue(t) or 'unknown'}" for t in foreign)
            logger.error(f"[user {self.user_id}] POSITION_ON_OTHER_VENUE at {when}: {detail} "
                         f"(this runtime trades {getattr(self, 'venue', '?')})")
            self._trigger_safe_mode(
                'POSITION_ON_OTHER_VENUE',
                f"This account holds {len(foreign)} position(s) or resting order(s) on "
                f"{', '.join(venues)} while the bot is connected to "
                f"{getattr(self, 'venue', 'another venue')}: {detail}. They are not being "
                f"managed here. Close or reconnect them on their own exchange, then /resume.",
                notifier, db)
            return True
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
        # Paper places nothing on the exchange, so what the real account holds
        # is not its business - the same rule reconcile_cycle() follows. A
        # paper account with a key connected was latched SAFE for a manual
        # position it had nothing to do with.
        if self.paper or self.credentialless:
            self.startup_preflight_complete = True
            return

        # Startup reconciliation should only run once per process lifecycle.
        # It answers "Is this runtime safe to start trading?"
        # It does NOT decide "Has an operator resolved every existing SAFE condition?"
        if self.startup_preflight_complete:
            return

        from datetime import datetime, timezone
        import ccxt
        try:
            positions, orders = self._account_orphans(db)
        except Exception as e:
            # A rate limit (429) or a network blip at startup is not a fault in
            # the account: latching SAFE for it left user 1 needing a manual
            # /resume after two quick restarts (2026-10-21). Entries stay held
            # (startup_preflight_complete is still False) and the check runs
            # again next cycle; only a failure that persists, or one that is
            # not a network error, latches SAFE as before.
            if (isinstance(e, ccxt.NetworkError)
                    and self.startup_transient_failures < STARTUP_TRANSIENT_RETRIES):
                self.startup_transient_failures += 1
                logger.warning(f"[user {self.user_id}] startup check deferred "
                               f"({self.startup_transient_failures}/{STARTUP_TRANSIENT_RETRIES}), "
                               f"exchange unreadable: {str(e)[:160]} - entries held, retried next cycle")
                return
            self._trigger_safe_mode('EXCHANGE_API_ERROR',
                                    f"Failed to fetch exchange state: {str(e)[:200]}", notifier, db)
            return

        self._act_on_orphans(positions, orders, notifier, db,
                             datetime.now(timezone.utc).isoformat(timespec='seconds'),
                             foreign=getattr(self, '_foreign_rows', ()))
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
        if self._act_on_orphans(positions, orders, notifier, db, when,
                                foreign=getattr(self, '_foreign_rows', ())):
            return False
        return self.health_status != 'SAFE'

    def daily_loss_limit_reached(self, db, current_equity=None,
                                 strategy=None, paper=None):
        """True when NEW live entries must be held for today's realized loss.

        The rule is the one the dashboard shows as "Daily loss vs limit":
        today's realized real-money PnL (db.get_daily_loss: CLOSED rows whose
        exit falls on today's UTC date) against daily_loss_limit_percent of
        the balance the day started with (wallet now - realized today).

        - limit unset or 0        -> no limit, False
        - no net loss today       -> False
        - loss >= the limit       -> True
        - anything that cannot be worked out (loss unreadable, limit or
          balance unusable) -> True: entries are held, fail closed
        Only a hold on entries: the caller clears can_enter and nothing else,
        so positions and resting entries are managed as usual. Never raises -
        it runs inside the per-user cycle.

        Paper: a paper runtime is untouched (returns False) unless the caller
        passes ``current_equity`` (and normally ``strategy``), which is how the
        isolated paper books enforce their own profile limit on their own curve.
        """
        # Real money: unchanged. A paper book only takes part when its caller
        # asks explicitly (``current_equity`` given), so every existing paper
        # runtime keeps its old "untouched" behaviour.
        is_paper = self.paper if paper is None else bool(paper)
        if is_paper and current_equity is None:
            return False
        if self.credentialless:
            return False
        try:
            raw = self.config['risk'].get('daily_loss_limit_percent')
            if raw is None:
                return False
            limit_pct = float(raw)
            if not math.isfinite(limit_pct) or limit_pct < 0:
                raise ValueError(f'unusable daily_loss_limit_percent {raw!r}')
            if limit_pct == 0:
                return False
            if is_paper:
                # One book, one curve: a losing day in another book must not
                # stop this one's entries.
                pnl = float(db.paper_daily_loss(self.user_id, strategy))
                wallet = float(current_equity)
            else:
                pnl = float(db.get_daily_loss(user_id=self.user_id))
                wallet = float(self.wallet_balance)
            if not math.isfinite(pnl):
                raise ValueError(f'unusable daily loss {pnl!r}')
            if pnl >= 0:
                return False
            if not math.isfinite(wallet) or wallet <= 0:
                raise ValueError(f'wallet balance unknown ({wallet!r})')
            loss = -pnl
            limit = (wallet + loss) * limit_pct / 100.0
            reached = loss >= limit
        except Exception as e:
            logger.warning(f"[user {self.user_id}] daily loss limit could not be checked "
                           f"- new entries held this cycle: {str(e)[:200]}")
            return True
        # Logged on change only: a reached limit holds until the UTC day ends.
        if reached and not getattr(self, '_daily_loss_held', False):
            logger.warning(f"[user {self.user_id}] daily loss limit reached: lost {loss:.4f} today, "
                           f"limit {limit:.4f} ({limit_pct:g}%) - new entries held, "
                           f"open positions still managed")
        self._daily_loss_held = reached
        return reached

    def losing_streak_reached(self, db):
        """True when NEW live entries must be held for a run of losses.

        The most recent `risk.losing_streak_limit` CLOSED real-money trades
        (by exit time) are all losses (pnl < 0). The intent is the same as
        the daily loss limit - a market or a mode that has turned against the
        strategy - but it catches slow bleeds that never trip a same-day
        percentage.

        - limit unset, 0 or negative -> rule off, False
        - fewer closed trades than the limit -> False (not enough history)
        - a zero-pnl close breaks the streak (conservative: keeps trading)
        - anything unreadable -> False: this rule is a courtesy brake, not a
          safety gate; it must not block an account on bad data. (The daily
          loss limit, which IS a safety gate, fails closed instead.)
        Only a hold on entries: positions and resting entries are managed as
        usual, exactly like the daily loss limit. Never raises.
        """
        if self.paper or self.credentialless:
            return False
        try:
            raw = self.config['risk'].get('losing_streak_limit')
            if raw is None:
                return False
            limit = int(raw)
            if limit <= 0:
                return False
            pnls = db.get_recent_real_close_pnls(user_id=self.user_id, limit=limit)
            if len(pnls) < limit:
                return False
            reached = all(p < 0 for p in pnls)
        except Exception as e:
            logger.warning(f"[user {self.user_id}] losing streak could not be checked "
                           f"- rule skipped this cycle: {str(e)[:200]}")
            return False
        if reached and not getattr(self, '_losing_streak_held', False):
            logger.warning(f"[user {self.user_id}] losing streak: last {limit} real closes all lost "
                           f"- new entries held, open positions still managed")
        self._losing_streak_held = reached
        return reached

    def peak_drawdown_limit_reached(self, db, start_equity=None,
                                    current_equity=None, strategy=None,
                                    paper=None):
        """True when NEW entries must be held for a peak-to-trough drawdown.

        This is the slow-bleed brake the daily loss limit cannot provide: a
        book that loses 2% a day never trips a 10% daily limit but is still
        30% down a month later. `risk.max_drawdown_percent` is measured from
        the highest equity the book has reached, not from its starting stake.

        Real money: realized closes give the equity curve; the curve is
        anchored at (wallet now - realized total) so it is in account
        currency, and current equity is the wallet including floating PnL.
        Paper: the book's own start equity and the caller's current equity
        (which includes open paper PnL), scoped to that strategy.

        - limit unset or 0 -> False
        - too little history to compute -> False (nothing to protect yet)
        - anything unreadable -> True: safety gate, fail closed
        Only an entry hold; positions and resting entries are managed.
        """
        try:
            raw = self.config['risk'].get('max_drawdown_percent')
            if raw is None:
                return False
            limit = float(raw)
            if not math.isfinite(limit) or limit < 0:
                raise ValueError(f'unusable max_drawdown_percent {raw!r}')
            if limit == 0:
                return False
            is_paper = self.paper if paper is None else bool(paper)
            curve = db.realized_pnl_curve(self.user_id, strategy=strategy,
                                          paper=is_paper)
            if curve is None:
                raise ValueError('realized equity curve unreadable')
            if is_paper:
                if start_equity is None:
                    raise ValueError('paper start equity missing')
                start = float(start_equity)
                current = float(current_equity if current_equity is not None
                                else start + sum(curve))
            else:
                # Realized money anchors the curve; the CURRENT equity must
                # include the open positions' mark loss (the caller passes
                # wallet + floating). Measuring the drawdown from the wallet
                # alone hid exactly the open loss a drawdown brake exists to
                # catch: a book could sit 20% under water with no realized
                # closes and never trip.
                wallet = float(self.wallet_balance)
                current = (float(current_equity)
                           if current_equity is not None else wallet)
                # Deposits and withdrawals are not trading. Anchoring the
                # whole curve to the CURRENT wallet charges a withdrawal as a
                # loss (a 300 withdrawal on a 1,000 account reads as a 30 %
                # drawdown and holds entries) and lets a deposit mask a real
                # breach. When `risk.cash_flow_adjusted_drawdown` is on, the
                # curve is rebuilt from the last detected cash movement.
                # Off by default: this changes how an EXISTING limit is
                # measured, so it is the owner's switch, not an engine default.
                flow = None
                if bool(self.config.get('risk', {}).get(
                        'cash_flow_adjusted_drawdown', False)):
                    flow = (db.last_external_flow(self.user_id)
                            if hasattr(db, 'last_external_flow') else None)
                if flow is not None:
                    after = db.realized_pnl_since(self.user_id, flow.at, paper=False)
                    if after is None:
                        raise ValueError('equity curve after the cash flow is unreadable')
                    curve = after
                    start = wallet - sum(after)
                    logger.info(f"[user {self.user_id}] drawdown curve rebased after a "
                                f"cash movement of {float(flow.external_flow):+.2f} at "
                                f"{flow.at} - deposits and withdrawals are not trading")
                else:
                    start = wallet - sum(curve)
            if not (math.isfinite(start) and math.isfinite(current)) or start <= 0:
                raise ValueError(f'unusable equity start/current ({start!r}/{current!r})')
            peak = start
            equity = start
            for pnl in curve:
                if not math.isfinite(pnl):
                    raise ValueError(f'unusable realized pnl {pnl!r}')
                equity += pnl
                peak = max(peak, equity)
            # Current equity can be below the last realized point while
            # trades are open; that floating loss belongs in the drawdown.
            if current < equity:
                peak = max(peak, equity)
            dd = (peak - current) / peak * 100.0 if peak > 0 else 0.0
            reached = dd >= limit
        except Exception as e:
            logger.warning(f"[user {self.user_id}] peak drawdown could not be checked "
                           f"- new entries held this cycle: {str(e)[:200]}")
            return True
        if reached and not getattr(self, '_drawdown_held', False):
            logger.warning(f"[user {self.user_id}] peak drawdown {dd:.1f}% reached "
                           f"limit {limit:g}% - new entries held, open positions still managed")
        self._drawdown_held = reached
        return reached

    def refresh_balances(self):
        if self.credentialless:
            return
        self.available_balance = self.exchange.get_balance()
        self.wallet_balance = self.exchange.get_wallet_balance()
        # The drawdown brake needs wallet + floating PnL, not the realised
        # wallet alone. Read it from the venue when the adapter can; when it
        # cannot, leave it None so the caller uses the wallet instead of
        # feeding NaN into the brake (which fails closed and holds every
        # healthy account out of new entries).
        marked = getattr(self.exchange, 'get_marked_equity', None)
        if callable(marked):
            try:
                self.marked_equity = float(marked())
                return
            except Exception as e:                # noqa: BLE001 - reported
                logger.warning(f"[user {self.user_id}] marked equity "
                               f"unavailable: {e}")
        try:
            positions = self.exchange.fetch_positions_cached()
            unreal = sum(float((p or {}).get('unrealized') or 0.0)
                         for p in positions)
            self.marked_equity = float(self.wallet_balance) + unreal
        except Exception as e:                    # noqa: BLE001 - reported
            self.marked_equity = None
            logger.warning(f"[user {self.user_id}] marked equity "
                           f"unavailable: {e}")

    def account_entry_budget(self, db, strategy, *, max_open,
                             max_same_side_positions,
                             max_total_stop_risk_pct, equity, paper=False):
        """Account-wide entry budget, not per-strategy.

        The strategy engines enforce their own caps over rows of their own
        strategy. A live account can hold a retired strategy's position while
        the active one enters, so those caps must be narrowed by the *other*
        strategies' exposure here. This is a conservative pre-trade guard; the
        engine still performs its own checks with the narrowed values.
        """
        try:
            from core.order_constraints import concurrent_stop_risk_dollars
            rows = [t for t in db.get_open_trades(user_id=self.user_id,
                                                 include_paper=True)
                    if getattr(t, 'strategy', None) != strategy
                    and bool(getattr(t, 'is_paper', False)) == bool(paper)]
            pending = [t for t in db.get_pending_trades(user_id=self.user_id)
                       if getattr(t, 'strategy', None) != strategy
                       and bool(getattr(t, 'is_paper', False)) == bool(paper)]
            slots = int(max_open) - len(rows) - len(pending)
            out = {'ok': True, 'reason': None, 'other_positions':
                   len(rows), 'other_pending': len(pending),
                   'max_open': max(0, slots),
                   'max_same_side': max_same_side_positions,
                   'max_total_stop_risk_pct': max_total_stop_risk_pct}
            if slots <= 0:
                out.update(ok=False, reason='account_slots_full')
                return out
            cap = float(max_total_stop_risk_pct or 0.0)
            if cap > 0:
                other_risk, unmeasurable = concurrent_stop_risk_dollars(
                    list(rows) + list(pending))
                if unmeasurable:
                    out.update(ok=False, reason='account_stop_risk_unknown')
                    return out
                remaining = cap - (other_risk / float(equity) * 100.0
                                   if equity and equity > 0 else cap)
                if remaining <= 0:
                    out.update(ok=False, reason='account_stop_risk_full',
                               max_total_stop_risk_pct=0.0)
                    return out
                out['max_total_stop_risk_pct'] = remaining
            cap_side = max_same_side_positions
            if cap_side is None:
                # Same derived default run_live uses, but now account-wide.
                cap_side = max(2, (int(max_open) + 1) // 2)
            if cap_side is not None and int(cap_side) > 0:
                cap_side = int(cap_side)
                counts = {'LONG': 0, 'SHORT': 0}
                for t in list(rows) + list(pending):
                    side = (getattr(t, 'side', '') or '').upper()
                    if side in counts:
                        counts[side] += 1
                # run_live takes one cap for either side; use the tighter
                # remaining allowance so neither side can breach the account
                # total. If a side is already full, entries are held.
                remaining_side = min(cap_side - counts['LONG'],
                                     cap_side - counts['SHORT'])
                if remaining_side <= 0:
                    out.update(ok=False, reason='account_side_cap_full',
                               max_same_side=0)
                    return out
                out['max_same_side'] = remaining_side
            return out
        except Exception as e:                    # noqa: BLE001 - reported
            logger.warning(f"[user {self.user_id}] account entry budget "
                           f"unavailable - entries held: {e}")
            return {'ok': False, 'reason': 'account_budget_unreadable',
                    'max_open': 0, 'max_same_side': 0,
                    'max_total_stop_risk_pct': 0.0, 'other_positions': 0,
                    'other_pending': 0}

    def __repr__(self):
        return f'<UserRuntime {self.user_id} {self.email}>'


class RuntimeRegistry:
    def __init__(self, config):
        self.config = config
        self._runtimes = {}
        self._cw = ConfigWriter()
        # (user, reason) warnings already logged once, so a held venue switch
        # does not repeat itself every cycle.
        self._warned = set()

    def _can_enter(self, u, live_ok=None):
        if u['status'] != 'active' or not u['bot_enabled']:
            return False
        if not u.get('paper_mode') and not u['api_connected'] and u.get('role') != 'admin':
            return False
        # Real money needs Live access (admin, confirmed paid, or approved).
        # The dashboard checks it when the mode is switched; the engine does
        # not rely on that: a revoked approval or a lapsed paid plan stops new
        # real-money entries here, while open positions are still managed.
        if not u.get('paper_mode') and live_ok is not None and live_ok.get(u['id']) is not True:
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
            # A resting LIVE entry order needs its runtime as much as an open
            # position does: the stop and target are only placed by the cycle
            # that sees it fill, and the TTL only runs there too. Without
            # this, an account that could no longer ENTER (bot stopped,
            # subscription lapsed) and held nothing but resting entries was
            # dropped, and a later fill was a position with no stop.
            with_open |= {t.user_id for t in db.get_pending_trades()
                          if t.user_id and not getattr(t, 'is_paper', False)}
            # A closed trade whose protective-order cleanup has not completed
            # still needs its runtime: the leftover reduceOnly order can only
            # be cancelled by the same close path that set the flag.
            cleanup = getattr(db, 'get_pending_cleanup', None)
            if callable(cleanup):
                with_open |= {t.user_id for t in cleanup()
                              if t.user_id and not getattr(t, 'is_paper', False)}
        except Exception as e:
            logger.error(f'Could not load users: {e}')
            # Without the roster nobody's plan is known: no Pro-only entries
            # until it can be read again. The runtimes themselves are kept,
            # as before, so everything already open is still managed.
            for rt in self._runtimes.values():
                rt.pro = False
                # Hold entries too: the entitlement read is what says this
                # account may trade at all. Keeping can_enter True on an
                # unreadable roster let a lapsed or blocked account keep
                # opening positions for as long as the outage lasted.
                rt.can_enter = False
            return list(self._runtimes.values())

        wanted = {u['id']: u for u in users if self._needs_runtime(u, with_open)}
        # Pro entitlement, read once per cycle for everyone who has a runtime.
        # Applied to the existing runtimes here, before the loop below can
        # skip one (unreadable settings, a failed rebuild) and leave it with
        # last cycle's answer.
        pro = pro_map(db, wanted.values())
        live_ok = live_map(db, wanted.values())
        for uid, rt in self._runtimes.items():
            rt.pro = pro.get(uid, False)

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

            # The venue THIS account must trade, resolved before the rebuild
            # decision: a paper account that switched to Gate.io has to be
            # rebuilt onto Gate data, not left on the platform's.
            platform_exchange = self.config.get('exchange', 'binance')
            if st.get('paper_mode'):
                want_venue = paper_exchange_id(db, uid, platform_exchange)
            else:
                want_venue = user_exchange_id(db, uid, platform_exchange)

            existing = self._runtimes.get(uid)
            if existing is not None:
                held_venue = (getattr(existing, 'venue', None)
                              or getattr(existing.exchange, 'exchange_id', platform_exchange))
                venue_changed = held_venue != want_venue
                if not venue_changed and existing.fingerprint == settings_fingerprint(st):
                    existing.can_enter = self._can_enter(u, live_ok)
                    continue
                if venue_changed and uid in with_open:
                    # Switching venue under an open position would hand it to
                    # an engine reading another market: the old venue's stop
                    # would then be managed against someone else's candles.
                    # The old runtime keeps managing - entries are held until
                    # the book is flat, exactly as the dashboard refuses to
                    # swap a live connection with positions open.
                    existing.can_enter = False
                    if (uid, 'venue_switch') not in self._warned:
                        self._warned.add((uid, 'venue_switch'))
                        logger.warning(
                            f'[user {uid}] venue change {held_venue} -> {want_venue} held: '
                            f'positions are still open on {held_venue}. Entries are '
                            f'blocked until that book is flat; the switch is applied '
                            f'by the next runtime build.')
                    continue
                logger.info(f'[user {uid}] settings changed - rebuilding runtime'
                            + (f' ({held_venue} -> {want_venue})' if venue_changed else ''))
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
                exchange_id = want_venue
                if exchange_id != platform_exchange and not has_execution_adapter(exchange_id):
                    if not st.get('paper_mode'):
                        logger.warning(f'[user {uid}] connected to {exchange_id}, which has no '
                                       f'live execution adapter - no runtime')
                        continue
                    # Paper needs no key; never send it elsewhere. There is
                    # also no adapter for this venue's market data, so the
                    # platform's is used - loudly, never silently.
                    key = secret = ''
                    logger.warning(f'[user {uid}] paper venue {exchange_id} has no market-data '
                                   f'adapter in this release - falling back to '
                                   f'{platform_exchange} data and saying so')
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
                rt.can_enter = self._can_enter(u, live_ok)
                rt.pro = pro.get(uid, False)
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

