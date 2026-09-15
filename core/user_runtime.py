import copy
import logging

from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter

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
    def __init__(self, user_id, email, config, api_key, api_secret, settings):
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
        self.config = cfg

        self.paper = bool(settings.get('paper_mode'))
        self.credentialless = self.paper and not (api_key and api_secret)
        self.exchange = ExchangeHandler(
            cfg, api_key=api_key, api_secret=api_secret, user_id=user_id,
            allow_env_fallback=not self.credentialless)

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

    def reconcile_startup(self, db, notifier=None):
        if self.credentialless:
            self.startup_preflight_complete = True
            return
            
        # Startup reconciliation should only run once per process lifecycle.
        # It answers "Is this runtime safe to start trading?"
        # It does NOT decide "Has an operator resolved every existing SAFE condition?"
        if self.startup_preflight_complete:
            return

        try:
            positions = self.exchange.fetch_positions_cached(max_age_s=0)
            
            if hasattr(self.exchange.exchange, 'options'):
                if 'fetchOpenOrders' not in self.exchange.exchange.options:
                    self.exchange.exchange.options['fetchOpenOrders'] = {}
                self.exchange.exchange.options['fetchOpenOrders']['warnWithoutSymbol'] = False
                
            open_orders = self.exchange.exchange.fetch_open_orders()
            
            exch_positions = []
            if positions:
                exch_positions = [p for p in positions if abs(float(p['info'].get('positionAmt', 0) or 0)) > 0]
                
            db_open = db.get_open_trades(user_id=self.user_id, include_paper=False)
            db_pending = db.get_pending_trades(user_id=self.user_id)
            
            db_open_syms = {self.exchange.normalize_symbol(t.pair) for t in db_open if not getattr(t, 'is_paper', False)}
            db_order_ids = set()
            
            for t in db_open:
                if not getattr(t, 'is_paper', False):
                    if getattr(t, 'stop_order_id', None): db_order_ids.add(str(t.stop_order_id))
                    if getattr(t, 'tp_order_id', None): db_order_ids.add(str(t.tp_order_id))
            
            for t in db_pending:
                if not getattr(t, 'is_paper', False):
                    if getattr(t, 'entry_order_id', None): db_order_ids.add(str(t.entry_order_id))

            orphan_positions = []
            for p in exch_positions:
                sym = self.exchange.normalize_symbol(p.get('symbol', ''))
                if sym and sym not in db_open_syms:
                    orphan_positions.append(sym)
                    
            if orphan_positions:
                self._trigger_safe_mode('ORPHAN_POSITION', f"Orphan positions detected: {', '.join(orphan_positions)}", notifier, db)
                self.startup_preflight_complete = True
                return

            orphan_orders = []
            if open_orders:
                for o in open_orders:
                    if str(o['id']) not in db_order_ids:
                        orphan_orders.append(str(o['id']))
                        
            if orphan_orders:
                self._trigger_safe_mode('ORPHAN_ORDER', f"Orphan orders detected: {', '.join(orphan_orders)}", notifier, db)
                self.startup_preflight_complete = True
                return

            # We made it through the checks without finding any NEW orphans.
            # We do NOT clear health_status here; only an explicit /resume clears SAFE.
            self.startup_preflight_complete = True

        except Exception as e:
            self._trigger_safe_mode('EXCHANGE_API_ERROR', f"Failed to fetch exchange state: {e}", notifier, db)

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
                rt = UserRuntime(uid, u["email"], self.config, key, secret, st)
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

