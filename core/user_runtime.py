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
        if not u.get('paper_mode') and not u['api_connected']:
            return False
        return bool(u['sub_active'] or u['role'] == 'admin')

    def _needs_runtime(self, u, users_with_open_trades):
        if not u['api_connected'] and not u.get('paper_mode'):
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
            except Exception as e:
                logger.error(f'[user {uid}] could not start runtime: {e}')

        return list(self._runtimes.values())

    def drop(self, user_id):
        old_rt = self._runtimes.pop(user_id, None)
        if old_rt and hasattr(old_rt.exchange, 'close'):
            old_rt.exchange.close()
