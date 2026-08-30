"""Per-subscriber trading context for the multi-user engine.

Market data is identical for everyone, so the engine fetches candles and
indicators once per cycle and hands the same dataframes to every user. Only
signal evaluation (which depends on each user's own cooldowns) and execution
(which depends on their keys, balance and risk settings) are per-user.
"""
import copy
import logging

from core.exchange_handler import ExchangeHandler
from core.strategy import Strategy
from core.risk_manager import RiskManager
from core.config_writer import ConfigWriter

logger = logging.getLogger(__name__)


def settings_fingerprint(st):
    """Identifies the settings a runtime was built from. Any change here means
    the cached runtime is stale and must be rebuilt: credentials are baked into
    the ExchangeHandler and risk limits into the RiskManager, so neither can be
    updated in place."""
    return (
        st.get('api_key_enc'), st.get('api_secret_enc'),
        st.get('risk_per_trade_percent'), st.get('max_open_trades'),
        st.get('daily_loss_limit_percent'),
        # Without these two, a user switching strategy — or turning paper mode
        # OFF — would keep running the old settings until the service was
        # restarted. That is the same class of bug as the ignored key rotation,
        # and here it would mean real orders while the dashboard said paper.
        st.get('strategy_mode'), st.get('paper_mode'),
    )


class UserRuntime:
    def __init__(self, user_id, email, config, api_key, api_secret, settings):
        self.user_id = user_id
        self.email = email
        self.settings = settings
        self.fingerprint = settings_fingerprint(settings)

        # A copy so one user's risk limits never leak into another's config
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
        # A paper user with no key of their own must NOT be handed the
        # platform's .env credentials, which is what ExchangeHandler falls back
        # to. Nothing on the paper path places an order today, but an
        # authenticated handle sitting on an unproven strategy's runtime is
        # one refactor away from trading the owner's account. Public data only.
        self.credentialless = self.paper and not (api_key and api_secret)
        # allow_env_fallback=False is what actually enforces this. Passing
        # empty strings alone does NOT: ExchangeHandler reads them as "no
        # per-user credentials" and loads the platform's .env keys instead.
        self.exchange = ExchangeHandler(
            cfg, api_key=api_key, api_secret=api_secret, user_id=user_id,
            allow_env_fallback=not self.credentialless)
        self.strategy = Strategy(cfg)
        self.risk_manager = RiskManager(cfg['risk'])

        self.wallet_balance = 0.0
        self.available_balance = 0.0
        self.credentials_ok = True
        self.can_enter = False        # set by the registry each cycle

    def refresh_balances(self):
        # No credentials means no balance to read; asking anyway just fills the
        # log with authentication errors every cycle.
        if self.credentialless:
            return
        self.available_balance = self.exchange.get_balance()
        self.wallet_balance = self.exchange.get_wallet_balance()

    def __repr__(self):
        return f"<UserRuntime {self.user_id} {self.email}>"


class RuntimeRegistry:
    """Keeps one live ExchangeHandler per trading user and rebuilds the roster
    each cycle so subscriptions starting, stopping or lapsing take effect
    without a restart."""

    def __init__(self, config):
        self.config = config
        self._runtimes = {}      # user_id -> UserRuntime
        self._cw = ConfigWriter()

    def _can_enter(self, u):
        """Allowed to OPEN new positions."""
        if u['status'] != 'active' or not u['bot_enabled']:
            return False
        # A paper run places no orders, so it needs no credentials. Requiring
        # them would mean handing a real API key to an unproven strategy just
        # to watch it on simulated fills — exactly backwards.
        if not u.get('paper_mode') and not u['api_connected']:
            return False
        # Admins keep trading even if their own subscription row lapses
        return bool(u['sub_active'] or u['role'] == 'admin')

    def _needs_runtime(self, u, users_with_open_trades):
        """A runtime is also needed for anyone holding an open position, even
        with their bot stopped or their subscription lapsed. Otherwise stopping
        the bot would abandon a live position: no stop management, no exit
        recorded, and the DB row stuck OPEN for ever."""
        if not u['api_connected'] and not u.get('paper_mode'):
            return False
        return self._can_enter(u) or u['id'] in users_with_open_trades

    def sync(self, db):
        """Returns the current UserRuntime list. Each carries `can_enter`,
        which separates 'manage what is open' from 'open something new'."""
        try:
            users = db.list_trading_roster()
            # include_paper: this decides who still needs a runtime to manage
            # something open. A paper momentum book needs one just as much —
            # without it, stopping the bot would strand those positions OPEN
            # for ever and the experiment would stop with no exit recorded.
            with_open = {t.user_id for t
                         in db.get_open_trades(include_paper=True) if t.user_id}
        except Exception as e:
            logger.error(f"Could not load users: {e}")
            return list(self._runtimes.values())

        wanted = {u['id']: u for u in users if self._needs_runtime(u, with_open)}

        for uid in list(self._runtimes):
            if uid not in wanted:
                logger.info(f"[user {uid}] stopped trading — removing runtime")
                old_rt = self._runtimes.pop(uid, None)
                if old_rt and hasattr(old_rt.exchange, 'close'):
                    old_rt.exchange.close()

        for uid, u in wanted.items():
            try:
                st = db.get_user_settings(uid)
            except Exception as e:
                logger.error(f"[user {uid}] could not read settings: {e}")
                continue

            existing = self._runtimes.get(uid)
            if existing is not None:
                if existing.fingerprint == settings_fingerprint(st):
                    # Entry permission can change between cycles without the
                    # runtime needing to be rebuilt
                    existing.can_enter = self._can_enter(u)
                    continue
                # Credentials or risk limits changed — the old runtime holds a
                # stale exchange client and stale risk config, so drop it.
                logger.info(f"[user {uid}] settings changed — rebuilding runtime")
                # Carry the strategy's risk state across the rebuild. These
                # dicts hold post-loss cooldowns and the one-entry-per-candle
                # guard; losing them would let a user who merely lowered their
                # risk setting trigger an immediate re-entry on a pair that
                # had just stopped out.
                carried = (dict(existing.strategy.last_loss_time),
                           dict(existing.strategy.last_signal_candle))
                old_rt = self._runtimes.pop(uid, None)
                if old_rt and hasattr(old_rt.exchange, 'close'):
                    old_rt.exchange.close()
            else:
                carried = None

            try:
                key = self._cw.decrypt_secret(st.get('api_key_enc'))
                secret = self._cw.decrypt_secret(st.get('api_secret_enc'))
                if not key or not secret:
                    # A paper run simulates every fill and sends nothing to the
                    # exchange, so it needs no credentials — UserRuntime builds
                    # a public-data-only client for this case.
                    if not st.get('paper_mode'):
                        logger.warning(f"[user {uid}] marked active but has no "
                                       f"usable API key")
                        continue
                    key = secret = ''
                rt = UserRuntime(uid, u['email'], self.config, key, secret, st)
                if carried:
                    rt.strategy.last_loss_time, rt.strategy.last_signal_candle = carried
                rt.can_enter = self._can_enter(u)
                self._runtimes[uid] = rt
                mode = "trading" if rt.can_enter else "managing open positions only"
                logger.info(f"[user {uid}] {u['email']} — runtime started ({mode})")
            except Exception as e:
                logger.error(f"[user {uid}] could not start runtime: {e}")

        return list(self._runtimes.values())

    def drop(self, user_id):
        old_rt = self._runtimes.pop(user_id, None)
        if old_rt and hasattr(old_rt.exchange, 'close'):
            old_rt.exchange.close()
