from sqlalchemy import create_engine, event, inspect, text, func
from sqlalchemy.orm import sessionmaker, scoped_session
from database.models import (Base, Trade, BotState, DailyStats, User,
                             Subscription, UserSettings, AuditLog,
                             Coupon, CouponRedemption, ShadowSignal,
                             SignalEvent, PaperFunding, PositionReservation, VenueExecutionEvent,
                             PaymentEntitlement, ProtectionIntent, FundingCoverage)
from datetime import datetime, timezone, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
import json
import logging
import os
import math
import secrets
import statistics
import hashlib

logger = logging.getLogger(__name__)

# Paper rows are simulated fills. They must be invisible to anything that
# reports real money or drives a real risk decision — otherwise a $100 paper
# run swamps the platform figures for accounts holding $10, and paper losses
# count against a real daily-loss limit. `is_paper IS NULL` covers every row
# written before the column existed.
REAL_ONLY = "AND (is_paper = 0 OR is_paper IS NULL)"


def _iso(value):
    """ISO text for a DATETIME that may arrive as a datetime OR as text.

    The report queries use raw `text()` SQL, which bypasses SQLAlchemy's
    DateTime mapping: MariaDB returns datetime objects there, SQLite returns
    the stored text. Calling .isoformat() on the SQLite value raised inside
    strategy_trades() and the Lab page silently showed no tracks at all on a
    SQLite deployment (which preflight.sh allows for a trial)."""
    if value is None:
        return None
    if hasattr(value, 'isoformat'):
        try:
            return value.isoformat()
        except Exception:
            pass
    return str(value)


def _fit_exit_reason(reason):
    """Clip an exit reason to trades.exit_reason's declared width.

    MySQL/MariaDB reject an over-long value outright (error 1406), which
    made cancel_pending() fail and leave a rejected order's row PENDING until
    a later cycle. ASCII suffix only: the column charset is not guaranteed
    to hold a unicode ellipsis."""
    if reason is None:
        return None
    width = getattr(Trade.__table__.c.exit_reason.type, 'length', None) or 64
    text_ = str(reason)
    return text_ if len(text_) <= width else text_[:width - 3] + '...'

class DBHandler:
    def __init__(self, db_path='sqlite:///database/tradingbot.db',
                 migrate=True, read_only=False):
        """Open the database.

        ``read_only=True`` (V14) is for every reporting/monitoring/analysis
        tool. Such a handler does NOT run ``create_all`` or the column
        migrations, and on SQLite it sets ``PRAGMA query_only`` on every
        connection, so a read-only consumer cannot add a table, a column or a
        row to a database another process is serving.

        This exists because a reporting probe once opened the LIVE staging
        database through the default handler: ``Base.metadata.create_all``
        then created the new ``funding_coverage`` table in a database the
        task explicitly said not to modify. Nothing was lost (the table was
        empty and no existing row changed) but the write should never have
        been possible from a read path.
        """
        self.read_only = bool(read_only)
        self.migrate_enabled = bool(migrate) and not self.read_only and (
            os.environ.get('VIZHI_DB_READONLY', '') not in ('1', 'true', 'yes'))
        if db_path.startswith('sqlite'):
            # WAL keeps the web app readable while the engine writes
            self.engine = create_engine(db_path, connect_args={
                'check_same_thread': False, 'timeout': 30})
            if self.read_only:
                @event.listens_for(self.engine, 'connect')
                def _query_only(dbapi_con, _record):
                    dbapi_con.execute('PRAGMA query_only=1')
            else:
                with self.engine.connect() as c:
                    c.execute(text('PRAGMA journal_mode=WAL'))
        else:
            # MySQL/MariaDB: recycle before the server's wait_timeout so a bot
            # idling overnight doesn't wake up to a dead connection.
            self.engine = create_engine(db_path, pool_pre_ping=True,
                                        pool_recycle=1800, pool_size=5, max_overflow=10)
        if self.migrate_enabled:
            Base.metadata.create_all(self.engine)
            self._migrate()
        session_factory = sessionmaker(bind=self.engine)
        self.Session = scoped_session(session_factory)
        if self.migrate_enabled and self.get_bot_state() is None:
            self.set_bot_state('running')

    def _migrate(self):
        """Adds columns to an existing table — create_all only creates, it
        never alters. This runs for MySQL as well as SQLite: assuming MySQL
        would always be created fresh broke the moment a column was added
        after the database already existed."""
        is_sqlite = self.engine.url.drivername.startswith('sqlite')
        # MySQL rejects VARCHAR without a length; SQLite accepts either.
        varchar = 'VARCHAR' if is_sqlite else 'VARCHAR(64)'
        integer = 'INTEGER'
        # MySQL has no BOOLEAN type of its own — it aliases TINYINT(1).
        boolean = 'BOOLEAN' if is_sqlite else 'TINYINT(1)'

        migrations = {
            'users': {
                'telegram_chat_id': varchar,
                'telegram_code': varchar,
                'telegram_username': varchar,
                'reset_token': varchar,
                'reset_token_expires': 'DATETIME',
            },
            'trades': {
                'exchange': varchar,
                'stop_order_id': varchar,
                'entry_atr': 'FLOAT',
                'exit_reason': varchar,
                'user_id': integer,
                'tp_order_id': varchar,
                'strategy': varchar,
                'is_paper': boolean,
                'entry_order_id': varchar,
                'zone_key': varchar,
                # ── V3.1 intelligence metadata ──
                'signal_score': 'FLOAT',
                'entry_reason': 'VARCHAR' if is_sqlite else 'VARCHAR(500)',
                'market_regime': 'VARCHAR' if is_sqlite else 'VARCHAR(32)',
                'signal_metadata': 'TEXT',
                'original_stop_loss': 'FLOAT',
                'fees': 'FLOAT',
                'initial_amount': 'FLOAT',
                'initial_entry_price': 'FLOAT',
                'settlement_status': varchar,
                'emergency_order_id': varchar,
                'venue_account': varchar,
                'intent_time': 'DATETIME',
                'settlement_evidence': 'TEXT',
                'stop_generation': 'INTEGER NOT NULL DEFAULT 0',
                'target_generation': 'INTEGER NOT NULL DEFAULT 0',
                'cleanup_pending': f'{boolean} NOT NULL DEFAULT 0',
                'be_stop_order_id': varchar,
            },
            'signal_events': {
                'exchange': varchar,
            },
            'paper_funding': {
                'venue': varchar,
                'venue_account': varchar,
                'exchange_event_id': varchar,
            },
            'funding_coverage': {
                # V16: provenance for a funding verdict (verified zero vs
                # settled vs unverified) and a scope-wide booked count.
                'booked_total': integer,
                'verified_zero': boolean,
                'evidence_complete': boolean,
                'interval_ms': 'BIGINT',
                'next_boundary_ms': 'BIGINT',
                'window_since_ms': 'BIGINT',
                'window_until_ms': 'BIGINT',
                'schedule_source': 'VARCHAR(64)' if not is_sqlite
                                   else 'VARCHAR',
                'listing_ms': 'BIGINT',
            },
            'user_settings': {
                'strategy_mode': varchar,
                'paper_mode': boolean,
                'health_status': 'VARCHAR(16)' if not is_sqlite else 'VARCHAR',
                'safe_mode_reason': 'VARCHAR(128)' if not is_sqlite else 'VARCHAR',
            },
        }

        inspector = inspect(self.engine)
        # bot_state.value outgrew VARCHAR(255): the lifecycle registry and
        # the full risk-status snapshot are JSON documents that SQLite
        # silently stored in a VARCHAR(255) while MariaDB rejected them
        # outright ("Data too long"). Widen it on engines that enforce the
        # length; SQLite's VARCHAR is unenforced and needs no change.
        if not is_sqlite and 'bot_state' in inspector.get_table_names():
            vcol = next((c for c in inspector.get_columns('bot_state')
                         if c['name'] == 'value'), None)
            if vcol is not None and 'TEXT' not in str(vcol['type']).upper():
                try:
                    with self.engine.connect() as conn:
                        conn.execute(text(
                            'ALTER TABLE bot_state MODIFY `value` TEXT NOT NULL'))
                        conn.commit()
                    logger.info('DB migrated: bot_state.value widened to TEXT')
                except Exception as e:
                    logger.error(f'DB migration failed for bot_state.value: {e}')
        for table, cols in migrations.items():
            if table not in inspector.get_table_names():
                continue
            existing = {c['name'] for c in inspector.get_columns(table)}
            for col, coltype in cols.items():
                if col in existing:
                    continue
                try:
                    with self.engine.connect() as conn:
                        conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {col} {coltype}'))
                        conn.commit()
                    logger.info(f"DB migrated: added {table}.{col}")
                except Exception as e:
                    logger.error(f"DB migration failed for {table}.{col}: {e}")

    def get_session(self): return self.Session()

    def paper_momentum_equity(self, user_id: int, start_equity: float,
                              strategy: str = 'momentum',
                              include_funding: bool = True) -> float:
        """Starting stake plus realised paper PnL (and funding) for one strategy.

        The paper run has to compound to mean anything: sizing every entry off
        a fixed stake would hide both the growth and the drawdown, which are
        the two numbers actually worth measuring. Never floors above zero — a
        paper account that busts should read as busted. Scoped by strategy so
        two paper tracks on one user cannot fund each other.

        Funding applied through the paper_funding ledger is part of the book's
        equity: a position that paid funding has less equity than one that did
        not, and the brakes must see that. `include_funding=False` reproduces
        the pre-ledger figure for comparison.

        Raises on a database error instead of returning the starting stake: a
        silent start-equity fallback during a read outage would let the book
        size new entries off money it no longer has. Callers hold sizing and
        keep managing exits when this raises."""
        session = self.get_session()
        try:
            realised = session.query(Trade).filter(
                Trade.user_id == user_id,
                Trade.strategy == strategy,
                Trade.is_paper == True,          # noqa: E712 — SQL, not Python
                Trade.status == 'CLOSED').all()
            pnl = sum(float(t.pnl or 0.0) for t in realised)
            if include_funding:
                funding = self.paper_funding_total(user_id, strategy)
                if funding is not None:
                    pnl += funding
            return float(start_equity) + pnl
        finally:
            self.Session.remove()

    # ──────────────────────────────────────────────
    # Users & authentication
    # ──────────────────────────────────────────────
    def create_user(self, email: str, password: str, name: str = None,
                    role: str = 'user', trial_days: int = 7) -> dict:
        """Creates a user plus an optional trial subscription. Returns
        {'ok': bool, 'error': str|None, 'user_id': int|None}."""
        email = (email or '').strip().lower()
        if not email or '@' not in email:
            return {'ok': False, 'error': 'Enter a valid email address.'}
        if not password or len(password) < 8:
            return {'ok': False, 'error': 'Password must be at least 8 characters.'}
        session = self.get_session()
        try:
            if session.query(User).filter_by(email=email).first():
                return {'ok': False, 'error': 'An account with that email already exists.'}
            user = User(email=email, password_hash=generate_password_hash(password),
                        name=(name or '').strip() or None, role=role, status='active')
            session.add(user)
            session.commit()
            session.add(UserSettings(user_id=user.id))
            if trial_days > 0:
                session.add(Subscription(
                    user_id=user.id, plan='trial', status='active',
                    expires_at=datetime.now(timezone.utc) + timedelta(days=trial_days),
                    amount=0.0, notes=f'{trial_days}-day trial'))
            session.commit()
            return {'ok': True, 'error': None, 'user_id': user.id}
        except Exception as e:
            session.rollback(); logger.error(f"create_user failed: {e}")
            return {'ok': False, 'error': 'Could not create the account. Try again.'}
        finally:
            self.Session.remove()

    def verify_login(self, email: str, password: str):
        session = self.get_session()
        try:
            user = session.query(User).filter_by(email=(email or '').strip().lower()).first()
            if not user or not check_password_hash(user.password_hash, password or ''):
                return None
            if user.status != 'active':
                return {'suspended': True}
            user.last_login = datetime.now(timezone.utc)
            session.commit()
            return {'id': user.id, 'email': user.email, 'name': user.name, 'role': user.role}
        except Exception as e:
            session.rollback(); logger.error(f"verify_login failed: {e}"); return None
        finally:
            self.Session.remove()

    def get_user(self, user_id: int):
        session = self.get_session()
        try:
            u = session.query(User).filter_by(id=user_id).first()
            if not u: return None
            return {'id': u.id, 'email': u.email, 'name': u.name, 'role': u.role,
                    'status': u.status, 'created_at': u.created_at,
                    'last_login': u.last_login,
                    'telegram_chat_id': u.telegram_chat_id,
                    'telegram_username': u.telegram_username}
        finally:
            self.Session.remove()

    def set_password(self, user_id: int, new_password: str) -> bool:
        if not new_password or len(new_password) < 8:
            return False
        session = self.get_session()
        try:
            u = session.query(User).filter_by(id=user_id).first()
            if not u: return False
            u.password_hash = generate_password_hash(new_password)
            session.commit(); return True
        except Exception as e:
            session.rollback(); logger.error(f"set_password failed: {e}"); return False
        finally:
            self.Session.remove()

    def generate_reset_token(self, user_id: int) -> str:
        session = self.get_session()
        try:
            u = session.query(User).filter_by(id=user_id).first()
            if not u: return None
            token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(token.encode()).hexdigest()
            u.reset_token = token_hash
            u.reset_token_expires = datetime.now(timezone.utc) + timedelta(minutes=15)
            session.commit()
            return token
        except Exception as e:
            session.rollback(); logger.error(f"generate_reset_token failed: {e}"); return None
        finally:
            self.Session.remove()

    def validate_reset_token(self, token: str):
        if not token: return None
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        session = self.get_session()
        try:
            now = datetime.now(timezone.utc)
            u = session.query(User).filter_by(reset_token=token_hash).first()
            if not u or not u.reset_token_expires: return None
            
            exp = u.reset_token_expires
            if exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
            if exp < now: return None
            
            return u.id
        finally:
            self.Session.remove()

    def consume_reset_token(self, token: str, new_password: str) -> bool:
        if not new_password or len(new_password) < 8 or not token:
            return False
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        session = self.get_session()
        try:
            now = datetime.now(timezone.utc)
            u = session.query(User).filter_by(reset_token=token_hash).first()
            if not u or not u.reset_token_expires: return False
            
            exp = u.reset_token_expires
            if exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
            if exp < now: return False
            
            u.password_hash = generate_password_hash(new_password)
            u.reset_token = None
            u.reset_token_expires = None
            session.commit()
            return True
        except Exception as e:
            session.rollback(); logger.error(f"consume_reset_token failed: {e}"); return False
        finally:
            self.Session.remove()

    # ──────────────────────────────────────────────
    # Subscriptions
    # ──────────────────────────────────────────────
    def active_subscription(self, user_id: int):
        """Returns the live subscription dict, or None. Expiry is evaluated
        here so a lapsed row can never gate access open."""
        session = self.get_session()
        try:
            now = datetime.now(timezone.utc)
            subs = session.query(Subscription).filter_by(user_id=user_id, status='active') \
                          .order_by(Subscription.expires_at.desc()).all()
            for s in subs:
                exp = s.expires_at
                if exp and exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if exp and exp > now:
                    return {'id': s.id, 'plan': s.plan, 'expires_at': exp,
                            'days_left': max(0, (exp - now).days), 'amount': s.amount}
            return None
        finally:
            self.Session.remove()

    def grant_subscription(self, user_id: int, plan: str, days: int,
                           amount: float = 0.0, notes: str = None, payment_id=None) -> bool:
        """Extends from the current expiry if still active, else from now."""
        session = self.get_session()
        try:
            if payment_id is not None:
                payment = session.query(Subscription).filter_by(id=payment_id).with_for_update().first()
                if (payment is None or payment.user_id != user_id or payment.status != 'confirmed'
                        or not (payment.notes or '').startswith('payment ')):
                    return False
                receipt = session.get(PaymentEntitlement, payment_id)
                if receipt is not None:
                    return receipt.user_id == user_id
                legacy = session.query(Subscription).filter_by(user_id=user_id, notes=notes).first()
                if legacy is not None:
                    session.add(PaymentEntitlement(payment_id=payment_id, user_id=user_id,
                                                   subscription_id=legacy.id))
                    session.commit()
                    return True
            now = datetime.now(timezone.utc)
            current = session.query(Subscription).filter_by(user_id=user_id, status='active') \
                             .order_by(Subscription.expires_at.desc()).first()
            base = now
            if current and current.expires_at:
                exp = current.expires_at
                if exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
                if exp > now:
                    base = exp
                    current.status = 'cancelled'      # superseded by the extension
            grant = Subscription(user_id=user_id, plan=plan, status='active',
                                 started_at=now, expires_at=base + timedelta(days=days),
                                 amount=amount, notes=notes)
            session.add(grant)
            if payment_id is not None:
                session.flush()
                session.add(PaymentEntitlement(payment_id=payment_id, user_id=user_id,
                                               subscription_id=grant.id))
            session.commit(); return True
        except Exception as e:
            session.rollback(); logger.error(f"grant_subscription failed: {e}"); return False
        finally:
            self.Session.remove()

    def revoke_subscriptions(self, user_id: int) -> bool:
        session = self.get_session()
        try:
            for s in session.query(Subscription).filter_by(user_id=user_id, status='active').all():
                s.status = 'cancelled'
            session.commit(); return True
        except Exception as e:
            session.rollback(); logger.error(f"revoke_subscriptions failed: {e}"); return False
        finally:
            self.Session.remove()

    def set_user_status(self, user_id: int, status: str) -> bool:
        session = self.get_session()
        try:
            u = session.query(User).filter_by(id=user_id).first()
            if not u: return False
            u.status = status
            if status != 'active':
                st = session.query(UserSettings).filter_by(user_id=user_id).first()
                if st: st.bot_enabled = False      # suspending must stop the trading too
            session.commit(); return True
        except Exception as e:
            session.rollback(); logger.error(f"set_user_status failed: {e}"); return False
        finally:
            self.Session.remove()

    # ──────────────────────────────────────────────
    # Per-user settings
    # ──────────────────────────────────────────────
    def get_user_settings(self, user_id: int) -> dict:
        session = self.get_session()
        try:
            s = session.query(UserSettings).filter_by(user_id=user_id).first()
            if not s:
                # A READ must not create a row. Any read endpoint called with
                # an arbitrary id would otherwise write an orphan settings row
                # (F15). These are the model's own defaults.
                return {
                    'user_id': user_id, 'api_key_enc': None,
                    'api_secret_enc': None, 'api_verified': False,
                    'bot_enabled': False, 'risk_per_trade_percent': 2.0,
                    'max_open_trades': 3, 'daily_loss_limit_percent': 10.0,
                    'pairs_json': None, 'strategy_mode': '',
                    'health_status': 'READY', 'safe_mode_reason': None,
                    'paper_mode': True, 'updated_at': None}
            return {'user_id': s.user_id, 'api_key_enc': s.api_key_enc,
                    'api_secret_enc': s.api_secret_enc, 'api_verified': s.api_verified,
                    'bot_enabled': s.bot_enabled,
                    'risk_per_trade_percent': s.risk_per_trade_percent,
                    'max_open_trades': s.max_open_trades,
                    'daily_loss_limit_percent': s.daily_loss_limit_percent,
                    'pairs_json': s.pairs_json,
                    'strategy_mode': s.strategy_mode or '',
                    'health_status': s.health_status or 'READY',
                    'safe_mode_reason': s.safe_mode_reason,
                    'paper_mode': bool(s.paper_mode if s.paper_mode is not None else True),
                    'updated_at': s.updated_at}
        finally:
            self.Session.remove()

    def update_user_settings(self, user_id: int, **fields) -> bool:
        allowed = {'api_key_enc', 'api_secret_enc', 'api_verified', 'bot_enabled',
                   'risk_per_trade_percent', 'max_open_trades',
                   'daily_loss_limit_percent', 'pairs_json',
                   'strategy_mode', 'paper_mode', 'health_status', 'safe_mode_reason'}
        # Silently dropping a field here reports success for a write that never
        # happened — which is how a caller ends up believing paper mode is on
        # while the engine is still set to trade for real. Refuse instead.
        rejected = set(fields) - allowed
        if rejected:
            logger.error(f"update_user_settings({user_id}): refusing unknown "
                         f"field(s) {sorted(rejected)} — nothing was saved")
            return False
        session = self.get_session()
        try:
            s = session.query(UserSettings).filter_by(user_id=user_id).first()
            if not s:
                s = UserSettings(user_id=user_id); session.add(s)
            for k, v in fields.items():
                setattr(s, k, v)
            session.commit(); return True
        except Exception as e:
            session.rollback(); logger.error(f"update_user_settings failed: {e}"); return False
        finally:
            self.Session.remove()

    def set_user_health_status(self, user_id: int, status: str, reason: str = None) -> bool:
        session = self.get_session()
        try:
            s = session.query(UserSettings).filter_by(user_id=user_id).first()
            if not s:
                s = UserSettings(user_id=user_id)
                session.add(s)
            s.health_status = status
            s.safe_mode_reason = reason
            session.commit()
            return True
        except Exception as e:
            session.rollback(); logger.error(f"set_user_health_status failed: {e}"); return False
        finally:
            self.Session.remove()

    def list_trading_roster(self):
        """Just what the engine needs to decide who trades, in one query.

        `list_users()` issues three queries per user (subscription, settings,
        trade aggregate) — fine for the admin page, far too heavy for the
        60-second trading cycle once there are real subscribers.
        """
        session = self.get_session()
        try:
            rows = session.execute(text("""
                SELECT u.id, u.email, u.role, u.status,
                       COALESCE(us.bot_enabled, 0)                        AS bot_enabled,
                       CASE WHEN us.api_key_enc IS NULL THEN 0 ELSE 1 END AS api_connected,
                       CASE WHEN EXISTS (
                            SELECT 1 FROM subscriptions s
                            WHERE s.user_id = u.id AND s.status = 'active'
                              AND s.expires_at > :now
                       ) THEN 1 ELSE 0 END                                AS sub_active,
                       COALESCE(us.paper_mode, 1)                         AS paper_mode,
                       us.strategy_mode                                   AS strategy_mode
                FROM users u
                LEFT JOIN user_settings us ON us.user_id = u.id
            """), {'now': datetime.now(timezone.utc)}).fetchall()
            return [{'id': r[0], 'email': r[1], 'role': r[2], 'status': r[3],
                     'bot_enabled': bool(r[4]), 'api_connected': bool(r[5]),
                     'sub_active': bool(r[6]), 'paper_mode': bool(r[7]),
                     'strategy_mode': r[8] or ''} for r in rows]
        finally:
            self.Session.remove()

    def list_users(self):
        """Admin view: every user with subscription state and trade totals."""
        session = self.get_session()
        try:
            now = datetime.now(timezone.utc)
            out = []
            # 1. Fetch all users and their settings (1 query)
            users = session.query(User, UserSettings).outerjoin(UserSettings, User.id == UserSettings.user_id).order_by(User.created_at.desc()).all()
            
            # 2. Fetch all active subscriptions and group by user_id (1 query)
            active_subs = session.query(Subscription).filter_by(status='active').all()
            subs_by_user = {}
            for s in active_subs:
                # If a user has multiple, keep the latest one
                if s.user_id not in subs_by_user:
                    subs_by_user[s.user_id] = s
                else:
                    curr = subs_by_user[s.user_id]
                    if s.expires_at and curr.expires_at and s.expires_at > curr.expires_at:
                        subs_by_user[s.user_id] = s
            
            # 3. Fetch all trade aggregates grouped by user and is_paper (1 query)
            trade_aggs = session.query(
                Trade.user_id,
                func.coalesce(Trade.is_paper, False),
                func.count(Trade.id),
                func.coalesce(func.sum(Trade.pnl), 0)
            ).filter(Trade.status == 'CLOSED').group_by(Trade.user_id, func.coalesce(Trade.is_paper, False)).all()
            
            stats = {}
            for uid, is_paper, cnt, pnl in trade_aggs:
                if uid not in stats:
                    stats[uid] = {'live_c': 0, 'live_p': 0.0, 'paper_c': 0, 'paper_p': 0.0}
                if is_paper:
                    stats[uid]['paper_c'] = cnt
                    stats[uid]['paper_p'] = pnl
                else:
                    stats[uid]['live_c'] = cnt
                    stats[uid]['live_p'] = pnl

            for u, st in users:
                sub = subs_by_user.get(u.id)
                exp = sub.expires_at if sub else None
                if exp and exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
                live = bool(exp and exp > now)
                paper_mode = bool(st.paper_mode if st.paper_mode is not None else True) if st else True
                
                u_stats = stats.get(u.id, {'live_c': 0, 'live_p': 0.0, 'paper_c': 0, 'paper_p': 0.0})

                out.append({
                    'id': u.id, 'email': u.email, 'name': u.name, 'role': u.role,
                    'status': u.status, 'created_at': u.created_at, 'last_login': u.last_login,
                    'plan': sub.plan if sub else None,
                    'expires_at': exp, 'sub_active': live,
                    'days_left': max(0, (exp - now).days) if live else 0,
                    'bot_enabled': bool(st.bot_enabled) if st else False,
                    'api_connected': bool(st and st.api_key_enc),
                    'paper_mode': paper_mode,
                    'trades_live': u_stats['live_c'], 'pnl_live': round(u_stats['live_p'], 2),
                    'trades_paper': u_stats['paper_c'], 'pnl_paper': round(u_stats['paper_p'], 2),
                    'trades': u_stats['live_c'], 'pnl': round(u_stats['live_p'], 2),
                })
            return out
        finally:
            self.Session.remove()

    # ──────────────────────────────────────────────
    # Coupons
    # ──────────────────────────────────────────────
    def create_coupon(self, code, kind='free_days', value=30, plan='monthly',
                      max_uses=1, per_user_limit=1, expires_at=None,
                      notes=None, created_by=None) -> dict:
        code = (code or '').strip().upper()
        if not code or len(code) < 3:
            return {'ok': False, 'error': 'Code must be at least 3 characters.'}
        if not code.replace('-', '').replace('_', '').isalnum():
            return {'ok': False, 'error': 'Use only letters, numbers, - and _.'}
        try:
            value = float(value)
        except (TypeError, ValueError):
            return {'ok': False, 'error': 'Value must be a number.'}
        if value <= 0:
            return {'ok': False, 'error': 'Value must be greater than zero.'}
        if kind == 'percent_off' and value > 100:
            return {'ok': False, 'error': 'A percentage cannot exceed 100.'}

        session = self.get_session()
        try:
            if session.query(Coupon).filter_by(code=code).first():
                return {'ok': False, 'error': f'Code {code} already exists.'}
            c = Coupon(code=code, kind=kind, value=value, plan=plan,
                       max_uses=int(max_uses or 0), per_user_limit=int(per_user_limit or 1),
                       expires_at=expires_at, notes=notes, created_by=created_by)
            session.add(c)
            session.commit()
            return {'ok': True, 'code': code, 'id': c.id}
        except Exception as e:
            session.rollback(); logger.error(f"create_coupon failed: {e}")
            return {'ok': False, 'error': 'Could not create the coupon.'}
        finally:
            self.Session.remove()

    def list_coupons(self):
        session = self.get_session()
        try:
            now = datetime.now(timezone.utc)
            out = []
            for c in session.query(Coupon).order_by(Coupon.created_at.desc()).all():
                exp = c.expires_at
                if exp and exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                exhausted = bool(c.max_uses) and c.used_count >= c.max_uses
                out.append({
                    'id': c.id, 'code': c.code, 'kind': c.kind, 'value': c.value,
                    'plan': c.plan, 'max_uses': c.max_uses, 'used_count': c.used_count,
                    'per_user_limit': c.per_user_limit, 'expires_at': exp,
                    'active': bool(c.active), 'notes': c.notes,
                    'expired': bool(exp and exp <= now),
                    'exhausted': exhausted,
                    'usable': bool(c.active) and not exhausted and not (exp and exp <= now),
                })
            return out
        finally:
            self.Session.remove()

    def set_coupon_active(self, coupon_id, active: bool) -> bool:
        session = self.get_session()
        try:
            c = session.query(Coupon).filter_by(id=coupon_id).first()
            if not c:
                return False
            c.active = bool(active)
            session.commit(); return True
        except Exception as e:
            session.rollback(); logger.error(f"set_coupon_active failed: {e}"); return False
        finally:
            self.Session.remove()

    def delete_coupon(self, coupon_id) -> bool:
        session = self.get_session()
        try:
            session.query(CouponRedemption).filter_by(coupon_id=coupon_id).delete()
            session.query(Coupon).filter_by(id=coupon_id).delete()
            session.commit(); return True
        except Exception as e:
            session.rollback(); logger.error(f"delete_coupon failed: {e}"); return False
        finally:
            self.Session.remove()

    def redeem_coupon(self, user_id: int, code: str) -> dict:
        """Validates and applies a coupon. Every rejection reason is distinct so
        the user is told what is actually wrong."""
        code = (code or '').strip().upper()
        if not code:
            return {'ok': False, 'error': 'Enter a code.'}
        session = self.get_session()
        try:
            # Lock the coupon row for this transaction (on MySQL/Postgres) to
            # prevent TOCTOU race conditions for both max_uses and per_user_limit.
            c = session.query(Coupon).filter_by(code=code).with_for_update().first()
            if not c:
                return {'ok': False, 'error': 'That code does not exist.'}
            if not c.active:
                return {'ok': False, 'error': 'That code is no longer active.'}
            now = datetime.now(timezone.utc)
            exp = c.expires_at
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp and exp <= now:
                return {'ok': False, 'error': 'That code has expired.'}
            if c.max_uses and c.used_count >= c.max_uses:
                return {'ok': False, 'error': 'That code has already been fully used.'}
            mine = session.query(CouponRedemption).filter_by(
                coupon_id=c.id, user_id=user_id).count()
            if c.per_user_limit and mine >= c.per_user_limit:
                return {'ok': False, 'error': 'You have already used this code.'}
            if c.kind != 'free_days':
                return {'ok': False,
                        'error': 'This code applies at checkout, which is not available yet.'}

            # Increment used count safely since the row is locked.
            c.used_count += 1
            
            # Capture plain values before the session closes
            days = int(c.value)
            plan = c.plan or 'monthly'
            coupon_id = c.id

            redemption = CouponRedemption(coupon_id=coupon_id, user_id=user_id,
                                          granted_days=days)
            session.add(redemption)
            session.commit()
            redemption_id = redemption.id
        except Exception as e:
            session.rollback(); logger.error(f"redeem_coupon failed: {e}")
            return {'ok': False, 'error': 'Could not redeem that code.'}
        finally:
            self.Session.remove()

        # Granting opens its own session, so it happens after the commit above.
        # If it fails, undo the redemption so the code isn't silently burned.
        if not self.grant_subscription(user_id, plan, days, 0.0, notes=f'Coupon {code}'):
            self._undo_redemption(redemption_id, coupon_id)
            return {'ok': False, 'error': 'Could not apply the subscription. Please try again.'}
        return {'ok': True, 'days': days, 'code': code}

    def _undo_redemption(self, redemption_id, coupon_id):
        session = self.get_session()
        try:
            session.query(CouponRedemption).filter_by(id=redemption_id).delete()
            c = session.query(Coupon).filter_by(id=coupon_id).first()
            if c and c.used_count:
                c.used_count -= 1
            session.commit()
        except Exception as e:
            session.rollback(); logger.error(f"_undo_redemption failed: {e}")
        finally:
            self.Session.remove()

    def coupon_redemptions(self, coupon_id=None, limit=50):
        session = self.get_session()
        try:
            q = session.query(CouponRedemption, User.email).join(
                User, User.id == CouponRedemption.user_id)
            if coupon_id:
                q = q.filter(CouponRedemption.coupon_id == coupon_id)
            rows = q.order_by(CouponRedemption.redeemed_at.desc()).limit(limit).all()
            return [{'coupon_id': r.coupon_id, 'user_id': r.user_id, 'email': email,
                     'granted_days': r.granted_days, 'redeemed_at': r.redeemed_at}
                    for r, email in rows]
        finally:
            self.Session.remove()

    def log_action(self, user_id, action, detail=None, ip=None):
        session = self.get_session()
        try:
            session.add(AuditLog(user_id=user_id, action=action, detail=detail, ip=ip))
            session.commit()
        except Exception as e:
            session.rollback(); logger.error(f"log_action failed: {e}")
        finally:
            self.Session.remove()

    def platform_stats(self):
        session = self.get_session()
        try:
            now = datetime.now(timezone.utc)
            total = session.query(User).count()
            active_subs = 0
            mrr = 0.0
            for s in session.query(Subscription).filter_by(status='active').all():
                exp = s.expires_at
                if exp and exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
                if exp and exp > now:
                    active_subs += 1
                    if s.plan == 'monthly': mrr += (s.amount or 0)
                    elif s.plan == 'yearly': mrr += (s.amount or 0) / 12.0
            running = session.query(UserSettings).filter_by(bot_enabled=True).count()
            agg_live = session.execute(text(
                "SELECT COUNT(*), COALESCE(SUM(pnl),0) FROM trades "
                "WHERE status='CLOSED' AND (is_paper = 0 OR is_paper IS NULL)")).fetchone()
            agg_paper = session.execute(text(
                "SELECT COUNT(*), COALESCE(SUM(pnl),0) FROM trades "
                "WHERE status='CLOSED' AND is_paper = 1")).fetchone()
            return {'users': total, 'active_subs': active_subs, 'mrr': round(mrr, 2),
                    'bots_running': running, 'trades': agg_live[0] or 0,
                    'platform_pnl': round(agg_live[1] or 0.0, 2),
                    'paper_pnl': round(agg_paper[1] or 0.0, 2)}
        finally:
            self.Session.remove()

    def set_bot_state(self, state: str):
        session = self.get_session()
        try:
            bot_state = session.query(BotState).filter_by(key='status').first()
            if not bot_state: session.add(BotState(key='status', value=state))
            else: bot_state.value = state
            session.commit()
        except Exception as e: session.rollback(); logger.error(f"Error setting bot state: {e}")
        finally: self.Session.remove()

    def get_bot_state(self) -> str:
        session = self.get_session()
        try:
            bot_state = session.query(BotState).filter_by(key='status').first()
            return bot_state.value if bot_state else None
        finally: self.Session.remove()

    # ──────────────────────────────────────────────
    # Telegram linking
    # ──────────────────────────────────────────────
    def issue_telegram_code(self, user_id: int) -> str:
        """One-time code the user sends to the bot so we can learn their chat id.
        Telegram will not reveal a chat until the user speaks to the bot first."""
        code = 'SD-' + secrets.token_hex(3).upper()
        session = self.get_session()
        try:
            u = session.query(User).filter_by(id=user_id).first()
            if not u:
                return None
            u.telegram_code = code
            session.commit()
            return code
        except Exception as e:
            session.rollback(); logger.error(f"issue_telegram_code failed: {e}"); return None
        finally:
            self.Session.remove()

    def link_telegram_by_code(self, code: str, chat_id, username=None):
        """Returns the linked user's email, or None if the code is unknown."""
        session = self.get_session()
        try:
            u = session.query(User).filter_by(telegram_code=(code or '').strip().upper()).first()
            if not u:
                return None
            u.telegram_chat_id = str(chat_id)
            u.telegram_username = username
            u.telegram_code = None          # single use
            session.commit()
            return {'id': u.id, 'email': u.email, 'name': u.name}
        except Exception as e:
            session.rollback(); logger.error(f"link_telegram_by_code failed: {e}"); return None
        finally:
            self.Session.remove()

    def unlink_telegram(self, user_id: int) -> bool:
        session = self.get_session()
        try:
            u = session.query(User).filter_by(id=user_id).first()
            if not u:
                return False
            u.telegram_chat_id = None
            u.telegram_username = None
            session.commit(); return True
        except Exception as e:
            session.rollback(); logger.error(f"unlink_telegram failed: {e}"); return False
        finally:
            self.Session.remove()

    def telegram_target(self, user_id: int):
        """Chat id + display name for one user, or None if unlinked."""
        session = self.get_session()
        try:
            u = session.query(User).filter_by(id=user_id).first()
            if not u or not u.telegram_chat_id:
                return None
            return {'chat_id': u.telegram_chat_id,
                    'name': u.name or u.email.split('@')[0],
                    'username': u.telegram_username}
        finally:
            self.Session.remove()

    def user_by_telegram_chat(self, chat_id):
        """Who is messaging the bot — the reverse of `telegram_target`.

        Needed for on-demand commands: a chat can only be answered with the
        account it is linked to, and answering it with anyone else's figures
        would leak another customer's trading data.
        """
        session = self.get_session()
        try:
            u = session.query(User).filter_by(telegram_chat_id=str(chat_id)).first()
            if not u:
                u = session.query(User).filter_by(telegram_chat_id=chat_id).first()
            if not u:
                return None
            return {'id': u.id, 'email': u.email,
                    'name': u.name or u.email.split('@')[0],
                    'status': u.status}
        except Exception as e:
            logger.warning(f"user_by_telegram_chat failed: {e}")
            return None
        finally:
            self.Session.remove()

    def set_meta(self, key: str, value: str):
        """Generic key/value store on bot_state (heartbeat, etc.)."""
        session = self.get_session()
        try:
            row = session.query(BotState).filter_by(key=key).first()
            if not row: session.add(BotState(key=key, value=value))
            else: row.value = value
            session.commit()
        except Exception as e: session.rollback(); logger.error(f"Error setting meta {key}: {e}")
        finally: self.Session.remove()

    def get_meta(self, key: str) -> str:
        session = self.get_session()
        try:
            row = session.query(BotState).filter_by(key=key).first()
            return row.value if row else None
        finally: self.Session.remove()

    def compare_and_set_meta(self, key: str, old_value, new_value: str) -> bool:
        """Atomically replace `key` only if it still holds `old_value`.

        Used by the strategy-lifecycle registry so two admins/workers cannot
        both load the same revision and silently overwrite each other's
        transition. `old_value=None` means the key must not exist yet.
        """
        from sqlalchemy.exc import IntegrityError

        session = self.get_session()
        try:
            if old_value is None:
                if session.query(BotState).filter_by(key=key).first():
                    return False
                session.add(BotState(key=key, value=new_value))
                session.commit()
                return True
            result = session.query(BotState).filter(
                BotState.key == key, BotState.value == old_value
            ).update({BotState.value: new_value}, synchronize_session=False)
            session.commit()
            return result == 1
        except IntegrityError:
            session.rollback()
            if old_value is None and session.get(BotState, key) is not None:
                return False
            raise
        except Exception as e:
            session.rollback()
            logger.error(f"compare_and_set_meta {key} failed: {e}")
            raise
        finally:
            self.Session.remove()

    def observe_marked_equity(self, user_id, equity):
        """Persist the largest observed marked equity across process restarts."""
        key = f'marked_equity_peak_v1:{int(user_id)}'
        for _ in range(6):
            previous = self.get_meta(key)
            peak = float(previous) if previous is not None else equity
            if not math.isfinite(peak) or peak <= 0:
                raise ValueError('invalid stored marked-equity peak')
            if previous is not None and peak >= equity:
                return peak
            if self.compare_and_set_meta(key, previous, str(equity)):
                return equity
        raise RuntimeError('marked-equity peak update did not converge')

    def observe_cashflow_adjusted_equity(self, user_id, account, equity, cashflow):
        """Persist a marked peak denominated at the first verified net cash flow."""
        if not all(math.isfinite(v) for v in (equity, cashflow)) or equity <= 0:
            raise ValueError('invalid marked equity or cumulative net cash flow')
        key = f'equity_netflow_v1:{int(user_id)}'
        for _ in range(6):
            old = self.get_meta(key)
            past = json.loads(old) if old else {'account': account, 'basis': cashflow, 'peak': equity}
            if past['account'] != account:
                raise ValueError('marked-equity account changed')
            current = equity - (cashflow - float(past['basis']))
            peak = max(current, float(past['peak']))
            if not math.isfinite(current) or not math.isfinite(peak) or peak <= 0:
                raise ValueError('invalid adjusted equity')
            if old and past['peak'] == peak:
                return current, peak
            value = json.dumps({'account': account, 'basis': past['basis'], 'peak': peak})
            if self.compare_and_set_meta(key, old, value):
                return current, peak
        raise RuntimeError('cash-flow adjusted peak update did not converge')

    def set_meta_many(self, items: dict):
        """Upsert several bot_state keys in ONE transaction (the engine
        publishes its pair snapshot this way every cycle)."""
        session = self.get_session()
        try:
            existing = {r.key: r for r in session.query(BotState)
                        .filter(BotState.key.in_(list(items))).all()}
            for key, value in items.items():
                if key in existing:
                    existing[key].value = value
                else:
                    session.add(BotState(key=key, value=value))
            session.commit()
        except Exception as e:
            session.rollback(); logger.error(f"Error setting meta batch: {e}")
            raise
        finally: self.Session.remove()

    def get_meta_many(self, keys) -> dict:
        """{key: value} for the keys that exist, in one query."""
        session = self.get_session()
        try:
            rows = session.query(BotState).filter(BotState.key.in_(list(keys))).all()
            return {r.key: r.value for r in rows}
        finally: self.Session.remove()

    def log_trade(self, trade_data: dict) -> dict:
        session = self.get_session()
        try:
            # V3.1: cap entry_reason at the DB column width
            _reason = trade_data.get('entry_reason')
            if _reason:
                _reason = str(_reason)[:500] or None
            trade = Trade(
                user_id=trade_data.get('user_id'),
                pair=trade_data['pair'], side=trade_data['side'], amount=trade_data['amount'],
                entry_price=trade_data['entry_price'], stop_loss=trade_data.get('stop_loss'),
                take_profit=trade_data.get('take_profit'), stop_order_id=trade_data.get('stop_order_id'),
                tp_order_id=trade_data.get('tp_order_id'),
                entry_atr=trade_data.get('entry_atr'), 
                zone_key=trade_data.get('zone_key'),
                status='OPEN',
                strategy=trade_data.get('strategy', 'mean_reversion'),
                is_paper=bool(trade_data.get('is_paper', False)),
                exchange=trade_data.get('exchange'),
                # V3.1 intelligence metadata
                signal_score=trade_data.get('signal_score'),
                entry_reason=_reason,
                market_regime=trade_data.get('market_regime'),
                signal_metadata=trade_data.get('signal_metadata'),
                initial_amount=trade_data['amount'],
                initial_entry_price=trade_data['entry_price'],
                original_stop_loss=trade_data.get('stop_loss'),  # snapshot before trailing
            )
            session.add(trade)
            session.commit()
            return {
                'id': trade.id, 'user_id': trade.user_id,
                'pair': trade.pair, 'side': trade.side, 'amount': trade.amount,
                'entry_price': trade.entry_price, 'stop_loss': trade.stop_loss, 'take_profit': trade.take_profit,
                'stop_order_id': trade.stop_order_id, 'status': trade.status,
                'strategy': trade.strategy, 'is_paper': bool(trade.is_paper),
                'entry_time': trade.entry_time.isoformat(),
                'signal_score': trade.signal_score,
                'entry_reason': trade.entry_reason,
                'market_regime': trade.market_regime,
            }
        except Exception as e: session.rollback(); logger.error(f"Error logging trade: {e}"); return None
        finally: self.Session.remove()

    def close_trade(self, trade_id: int, exit_price: float, pnl: float, reason: str = None, fees: float = None,
                    *, effective_at=None, settlement_evidence=None) -> dict:
        session = self.get_session()
        try:
            trade = session.query(Trade).filter_by(id=trade_id).first()
            if not trade: return None
            # Financial guard (2026-12-05): a non-finite pnl or exit price must
            # never be written as a CLOSED row. SQLite stores NaN as NULL, and
            # every equity/drawdown query excludes NULL pnl - so a NaN close
            # used to make the loss vanish and the book silently overstate its
            # own equity. Refuse the close instead: the position stays OPEN,
            # keeps being managed, and the failure is visible in the log.
            import math as _math
            for name, value in (('exit_price', exit_price), ('pnl', pnl)):
                try:
                    usable = value is not None and _math.isfinite(float(value))
                except (TypeError, ValueError):
                    usable = False
                if not usable:
                    logger.error(
                        f"close_trade refused: trade {trade_id} has unusable "
                        f"{name}={value!r} - left OPEN so the loss cannot vanish")
                    return None
            # Idempotent settlement (2026-12-05): a close is a CONDITIONAL
            # transition, not an overwrite. A retry - a lost response, a
            # duplicated cycle, an operator re-run - used to post the P&L a
            # second time and double-count it in DailyStats. Lock the row,
            # refuse a second settlement, and return the existing close so the
            # caller reports the trade it already booked.
            close_time = effective_at or datetime.now(timezone.utc)
            values = {
                Trade.exit_price: exit_price, Trade.pnl: pnl, Trade.status: 'CLOSED',
                Trade.exit_reason: _fit_exit_reason(reason), Trade.exit_time: close_time,
                Trade.settlement_status: 'SETTLED' if effective_at is not None else trade.settlement_status,
                Trade.cleanup_pending: bool(not trade.is_paper and any((
                    trade.stop_order_id, trade.tp_order_id, trade.be_stop_order_id))),
            }
            if fees is not None:
                values[Trade.fees] = fees
            if settlement_evidence is not None:
                values[Trade.settlement_evidence] = json.dumps(settlement_evidence, sort_keys=True, default=str)
            transitioned = session.query(Trade).filter(
                Trade.id == trade_id, Trade.status == 'OPEN',
            ).update(values, synchronize_session=False)
            if transitioned != 1:
                session.rollback()
                trade = session.get(Trade, trade_id)
                if not trade or trade.status != 'CLOSED':
                    return None
                return {
                    'id': trade.id, 'user_id': trade.user_id,
                    'pair': trade.pair, 'side': trade.side,
                    'amount': trade.amount, 'entry_price': trade.entry_price,
                    'exit_price': trade.exit_price, 'status': trade.status,
                    'pnl': trade.pnl, 'exit_reason': trade.exit_reason,
                    'already_closed': True,
                }
            if not values[Trade.cleanup_pending]:
                session.query(PositionReservation).filter_by(trade_id=trade_id).delete()

            # DailyStats is the platform's real-money ledger. A paper close
            # must never touch it: paper runs are sized off a notional stake,
            # so their PnL would dwarf and misreport the real accounts.
            #
            # Both operations are committed together — the old code had two
            # separate commits, so a DailyStats failure left a closed trade
            # without a matching aggregate row and vice versa.
            if not trade.is_paper:
                # DailyStats is a counter, so it is updated with one atomic
                # statement. A read-modify-write let two concurrent closes
                # that read the same aggregate overwrite each other's
                # contribution - the platform books understate exactly the
                # losses that arrive together.
                today = close_time.strftime('%Y-%m-%d')
                wins = 1 if pnl > 0 else 0
                losses = 1 if pnl < 0 else 0
                if self.engine.url.drivername.startswith('sqlite'):
                    session.execute(text(
                        "INSERT INTO daily_stats (date, total_trades, winning_trades, "
                        "losing_trades, daily_pnl) VALUES (:d, 1, :w, :l, :p) "
                        "ON CONFLICT(date) DO UPDATE SET total_trades = total_trades + 1, "
                        "winning_trades = winning_trades + :w, "
                        "losing_trades = losing_trades + :l, "
                        "daily_pnl = daily_pnl + :p"),
                        {'d': today, 'w': wins, 'l': losses, 'p': float(pnl)})
                else:
                    session.execute(text(
                        "INSERT INTO daily_stats (date, total_trades, winning_trades, "
                        "losing_trades, daily_pnl) VALUES (:d, 1, :w, :l, :p) "
                        "ON DUPLICATE KEY UPDATE total_trades = total_trades + 1, "
                        "winning_trades = winning_trades + :w, "
                        "losing_trades = losing_trades + :l, "
                        "daily_pnl = daily_pnl + :p"),
                        {'d': today, 'w': wins, 'l': losses, 'p': float(pnl)})

            session.commit()

            # The alert card needs the original stop (for R), both timestamps
            # (for how long it was held) and the track flags (real vs paper,
            # which strategy) — a close notification without them can only
            # state the money, which is the least comparable figure there is.
            return {
                'id': trade.id, 'user_id': trade.user_id,
                'pair': trade.pair, 'side': trade.side, 'amount': trade.amount,
                'entry_price': trade.entry_price, 'exit_price': trade.exit_price,
                'stop_loss': trade.stop_loss, 'take_profit': trade.take_profit,
                'pnl': trade.pnl, 'status': trade.status,
                'exit_reason': trade.exit_reason,
                'strategy': trade.strategy, 'is_paper': bool(trade.is_paper),
                'entry_time': trade.entry_time.isoformat() if trade.entry_time else None,
                'exit_time': trade.exit_time.isoformat() if trade.exit_time else None,
            }
        except Exception as e: session.rollback(); logger.error(f"Error closing trade: {e}"); return None
        finally: self.Session.remove()

    def strategy_trades(self, user_id: int, strategy: str, paper: bool,
                        limit: int = None):
        """Closed trades for one user's one strategy track, newest first.

        Scoped by both strategy AND paper flag so the lab page can show a
        simulated book without ever mixing it into a real one. `limit=None`
        returns the whole closed book, which the paper API needs for drawdown
        and win rate; the display list is sliced by the caller.
        """
        session = self.get_session()
        try:
            sql = """
                SELECT id, pair, side, amount, entry_price, exit_price,
                       stop_loss, take_profit, pnl, exit_reason,
                       entry_time, exit_time,
                       COALESCE(original_stop_loss, stop_loss) AS initial_stop,
                       COALESCE(initial_entry_price, entry_price),
                       COALESCE(initial_amount, amount), fees
                FROM trades
                WHERE user_id = :uid AND status = 'CLOSED'
                  AND COALESCE(strategy, 'mean_reversion') = :st
                  AND COALESCE(is_paper, 0) = :paper
                ORDER BY id DESC
            """
            args = {'uid': user_id, 'st': strategy,
                    'paper': 1 if paper else 0}
            if limit is not None:
                sql += " LIMIT :lim"
                args['lim'] = int(limit)
            rows = session.execute(text(sql), args).fetchall()
            out = []
            for r in rows:
                entry = float(r[4])
                # R is measured against the risk the trade was SIZED with -
                # the original stop. The mutable stop moves to break-even or
                # trails, which would shrink R and make trailed winners look
                # smaller (or vanish) than they were.
                sl = float(r[12]) if r[12] is not None else (
                    float(r[6]) if r[6] else None)
                risk = abs(float(r[13]) - sl) * float(r[14]) if sl else None
                pnl = float(r[8]) if r[8] is not None else None
                out.append({
                    'id': r[0], 'pair': r[1], 'side': r[2],
                    'entry_price': entry,
                    'exit_price': float(r[5]) if r[5] else None,
                    'pnl': pnl,
                    'fees': float(r[15]) if r[15] is not None else None,
                    'r_multiple': round(pnl / risk, 2)
                    if (risk and pnl is not None and risk > 0) else None,
                    'exit_reason': r[9],
                    'entry_time': _iso(r[10]),
                    'exit_time': _iso(r[11]),
                })
            return out
        except Exception as e:
            logger.error(f"strategy_trades failed for {user_id}/{strategy}: {e}")
            return []
        finally:
            self.Session.remove()

    # ──────────────────────────────────────────────
    # Resting entry orders
    # ──────────────────────────────────────────────
    def create_pending(self, data: dict):
        """Record the INTENT to open a position, before the order is placed.

        Written first on purpose. If the process dies between this row and the
        order — or between the order and its fill — the stop and target this
        trade was meant to have are still on disk, and the recovery path can
        attach them. Holding that only in memory is how a real position ends
        up with no stop and nothing that knows what it should have been.
        """
        session = self.get_session()
        try:
            # V3.1: cap entry_reason at the DB column width
            _reason = data.get('entry_reason')
            if _reason:
                _reason = str(_reason)[:500] or None
            t = Trade(user_id=data.get('user_id'), pair=data['pair'],
                      side=data['side'], amount=data['amount'],
                      entry_price=data['entry_price'],
                      stop_loss=data.get('stop_loss'),
                      take_profit=data.get('take_profit'),
                      entry_atr=data.get('entry_atr'),
                      zone_key=data.get('zone_key'),
                      strategy=data.get('strategy', 'mean_reversion'),
                      is_paper=bool(data.get('is_paper', False)),
                      status='PENDING',
                      # V3.1 intelligence metadata
                      signal_score=data.get('signal_score'),
                      entry_reason=_reason,
                      market_regime=data.get('market_regime'),
                      signal_metadata=data.get('signal_metadata'),
                      original_stop_loss=data.get('stop_loss'),
                      venue_account=data.get('venue_account'),
                      exchange=data.get('exchange'),
                      intent_time=datetime.now(timezone.utc),
                      )
            session.add(t)
            if not t.is_paper and t.user_id is not None:
                owner_pair = t.pair.split(':', 1)[0].upper()
                session.flush()
                # Existing positions predate the reservation table. Block
                # acquisition for them while the unique key arbitrates races
                # between new transactions on both supported dialects.
                legacy = session.query(Trade.id).filter(
                    Trade.user_id == t.user_id, Trade.id != t.id,
                    func.upper(Trade.pair).in_((owner_pair, f'{owner_pair}:USDT')),
                    (Trade.status.in_(('OPEN', 'PENDING')) | Trade.cleanup_pending),
                    (Trade.is_paper.is_(False) | Trade.is_paper.is_(None)),
                ).first()
                if legacy:
                    session.rollback()
                    return None
                session.add(PositionReservation(user_id=t.user_id, pair=owner_pair,
                                                trade_id=t.id, venue_account=t.venue_account))
            session.commit()
            return {'id': t.id, 'pair': t.pair, 'side': t.side,
                    'amount': t.amount, 'entry_price': t.entry_price,
                    'stop_loss': t.stop_loss, 'take_profit': t.take_profit,
                    'user_id': t.user_id, 'strategy': t.strategy,
                    'is_paper': t.is_paper, 'zone_key': t.zone_key}
        except Exception as e:
            session.rollback(); logger.error(f"create_pending failed: {e}")
            return None
        finally:
            self.Session.remove()

    def set_tp_order_id(self, trade_id: int, order_id):
        """Remember the resting take-profit so it can be cancelled when the
        position closes. An orphaned reduceOnly order outlives its position and
        can fire against the NEXT one on that symbol."""
        session = self.get_session()
        try:
            t = session.query(Trade).filter_by(id=trade_id).first()
            if t:
                t.tp_order_id = str(order_id) if order_id is not None else None
                session.commit()
            return True
        except Exception as e:
            session.rollback(); logger.error(f"set_tp_order_id failed: {e}")
            return False
        finally:
            self.Session.remove()

    def set_entry_order_id(self, trade_id: int, order_id):
        if order_id is None:
            return False
        try:
            with self.engine.begin() as conn:
                result = conn.execute(Trade.__table__.update().where(
                    Trade.id == trade_id, Trade.status.in_(('PENDING', 'OPEN')),
                    (Trade.entry_order_id.is_(None) | (Trade.entry_order_id == str(order_id))),
                ).values(entry_order_id=str(order_id)))
            return bool(result.rowcount)
        except Exception as exc:
            logger.error('entry order ID could not be persisted (%s)', type(exc).__name__)
            return False

    def update_open_amount(self, trade_id: int, new_amount: float):
        session = self.get_session()
        try:
            t = session.query(Trade).filter_by(id=trade_id).first()
            if t and t.status == 'OPEN':
                t.amount = float(new_amount)
                session.commit()
        except Exception as e:
            session.rollback(); logger.error(f"update_open_amount failed: {e}")
        finally:
            self.Session.remove()

    def update_entry_fill(self, trade_id, amount, average):
        try:
            amount, average = float(amount), float(average)
        except (TypeError, ValueError):
            return False
        if not all(math.isfinite(x) and x > 0 for x in (amount, average)):
            return False
        with self.engine.begin() as conn:
            result = conn.execute(Trade.__table__.update().where(
                Trade.id == trade_id, Trade.status == 'OPEN', Trade.amount < amount,
            ).values(amount=amount, entry_price=average))
        return result.rowcount == 1

    def clear_bracket_ids(self, trade_id: int, clear_sl: bool, clear_tp: bool,
                          observed_id=None):
        with self.engine.begin() as conn:
            for clear, column, generation in (
                (clear_sl, Trade.stop_order_id, Trade.stop_generation),
                (clear_tp, Trade.tp_order_id, Trade.target_generation),
            ):
                if clear:
                    predicate = column.is_not(None) if observed_id is None else column == str(observed_id)
                    conn.execute(Trade.__table__.update().where(
                        Trade.id == trade_id, Trade.status == 'OPEN', predicate,
                    ).values({column: None, generation: generation + 1}))

    def get_pending_trades(self, user_id=None, strategy=None):
        session = self.get_session()
        try:
            q = session.query(Trade).filter_by(status='PENDING')
            if user_id is not None:
                q = q.filter(Trade.user_id == user_id)
            if strategy is not None:
                q = q.filter(Trade.strategy == strategy)
            rows = q.all()
            session.expunge_all(); return rows
        finally:
            self.Session.remove()

    def promote_pending(self, trade_id: int, entry_price: float, amount: float,
                        entry_time=None):
        """A resting order filled: the row becomes a real open position.

        Entry price and size come from the FILL, not from what was intended —
        a partial fill or a better price would otherwise leave the row
        describing a position the account does not hold.
        """
        session = self.get_session()
        try:
            price, size = float(entry_price), float(amount)
            if not all(math.isfinite(v) and v > 0 for v in (price, size)):
                return None
            promoted = session.query(Trade).filter_by(
                id=trade_id, status='PENDING').update({
                Trade.entry_price: price, Trade.amount: size, Trade.initial_entry_price: price,
                Trade.initial_amount: size, Trade.status: 'OPEN',
                Trade.entry_time: entry_time if entry_time is not None else datetime.now(timezone.utc),
            }, synchronize_session=False)
            if promoted != 1:
                session.rollback()
                t = session.get(Trade, trade_id)
                if t is None or t.status != 'OPEN':
                    return None
                # A second caller (lost response, overlapping reconciliation)
                # gets the already-open row unchanged; it must not resize or
                # re-price the position. Marked so callers can avoid duplicate
                # notifications/bracketing.
                return {'id': t.id, 'pair': t.pair, 'side': t.side,
                        'amount': t.amount, 'entry_price': t.entry_price,
                        'stop_loss': t.stop_loss, 'take_profit': t.take_profit,
                        'user_id': t.user_id, 'strategy': t.strategy,
                        'is_paper': t.is_paper, 'zone_key': t.zone_key,
                        'stop_order_id': t.stop_order_id,
                        'tp_order_id': t.tp_order_id,
                        'already_open': True}
            session.commit()
            t = session.get(Trade, trade_id)
            if t is None or t.status != 'OPEN':
                return None
            return {'id': t.id, 'pair': t.pair, 'side': t.side,
                    'amount': t.amount, 'entry_price': t.entry_price,
                    'stop_loss': t.stop_loss, 'take_profit': t.take_profit,
                    'user_id': t.user_id, 'strategy': t.strategy,
                    'is_paper': t.is_paper, 'zone_key': t.zone_key,
                    'stop_order_id': t.stop_order_id, 'tp_order_id': t.tp_order_id,
                    'stop_generation': t.stop_generation, 'target_generation': t.target_generation}
        except Exception as e:
            session.rollback(); logger.error(f"promote_pending failed: {e}")
            return None
        finally:
            self.Session.remove()

    def cancel_pending(self, trade_id: int, reason: str = None):
        session = self.get_session()
        try:
            cancelled = session.query(Trade).filter_by(id=trade_id, status='PENDING').update({
                Trade.status: 'CANCELLED', Trade.exit_reason: _fit_exit_reason(reason),
                Trade.exit_time: datetime.now(timezone.utc),
            }, synchronize_session=False)
            if cancelled:
                session.query(PositionReservation).filter_by(trade_id=trade_id).delete()
            session.commit()
            return bool(cancelled)
        except Exception as e:
            session.rollback(); logger.error(f"cancel_pending failed: {e}")
            return False
        finally:
            self.Session.remove()

    def claim_protection_intent(self, trade_id, client_id):
        """At most one worker submits a conditional order for this intent."""
        from sqlalchemy.exc import IntegrityError

        try:
            with self.engine.begin() as conn:
                conn.execute(ProtectionIntent.__table__.insert().values(
                    trade_id=trade_id, client_id=client_id,
                ))
            return True
        except IntegrityError:
            return False

    def set_execution_state(self, trade_id, **values):
        with self.engine.begin() as conn:
            conn.execute(Trade.__table__.update().where(
                Trade.id == trade_id, Trade.status.in_(('OPEN', 'PENDING')),
            ).values(**values))

    def record_venue_events(self, trade_id, account, venue, pair, kind, events):
        """Persist exchange events once. Conflicting evidence waits for review."""
        from sqlalchemy.exc import IntegrityError
        session = self.get_session()
        try:
            for eid, payload in events.items():
                # Some venues allocate trade identities per contract.
                scope = (account, venue, pair if kind in ('fill', 'exit_order') else '', kind, eid)
                key = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
                serialized = json.dumps(payload, sort_keys=True, default=str)
                existing = session.get(VenueExecutionEvent, key)
                if existing is None:
                    try:
                        with session.begin_nested():
                            session.add(VenueExecutionEvent(
                                key=key, trade_id=trade_id, kind=kind, payload=serialized,
                            ))
                            session.flush()
                        continue
                    except IntegrityError:
                        existing = session.get(VenueExecutionEvent, key, with_for_update=True)
                if existing is None or existing.trade_id != trade_id or existing.payload != serialized:
                    raise ValueError('conflicting or multiply attributed venue event')
            session.commit()
            return [json.loads(row.payload) for row in session.query(VenueExecutionEvent)
                    .filter_by(trade_id=trade_id, kind=kind)]
        finally:
            self.Session.remove()

    def exit_order_evidence(self, trade_id):
        session = self.get_session()
        try:
            rows = session.query(VenueExecutionEvent.payload).filter_by(
                trade_id=trade_id, kind='exit_order',
            ).all()
            return {json.loads(payload) for payload, in rows}
        finally:
            self.Session.remove()

    def get_pending_cleanup(self, user_id=None, strategy=None):
        session = self.get_session()
        try:
            query = session.query(Trade).filter_by(cleanup_pending=True)
            if user_id is not None:
                query = query.filter_by(user_id=user_id)
            if strategy is not None:
                query = query.filter_by(strategy=strategy)
            rows = query.all()
            session.expunge_all()
            return rows
        finally:
            self.Session.remove()

    def complete_cleanup(self, trade_id):
        with self.engine.begin() as conn:
            updated = conn.execute(Trade.__table__.update().where(
                Trade.id == trade_id, Trade.status == 'CLOSED', Trade.cleanup_pending.is_(True),
            ).values(cleanup_pending=False))
            if updated.rowcount:
                conn.execute(PositionReservation.__table__.delete().where(
                    PositionReservation.trade_id == trade_id,
                ))

    def get_open_trades(self, user_id=None, include_paper=False):
        """Open positions. Paper rows are excluded by default — callers here
        are deciding what to hedge, protect or reconcile against the exchange,
        and a simulated row has nothing behind it. Only the momentum paper run
        opts in."""
        session = self.get_session()
        try:
            q = session.query(Trade).filter_by(status='OPEN')
            if user_id is not None:
                q = q.filter(Trade.user_id == user_id)
            if not include_paper:
                q = q.filter((Trade.is_paper == False) | (Trade.is_paper.is_(None)))  # noqa: E712
            trades = q.all()
            session.expunge_all(); return trades
        finally: self.Session.remove()

    def get_recent_trades(self, limit=50):
        session = self.get_session()
        try:
            trades = session.query(Trade).order_by(Trade.entry_time.desc()).limit(limit).all()
            session.expunge_all(); return trades
        finally: self.Session.remove()

    def get_todays_trades(self, user_id=None, include_paper=False):
        session = self.get_session()
        try:
            # Filter trades from today (UTC). Strip tzinfo because SQLAlchemy
            # retrieves DateTime columns as naive (but UTC-valued) objects.
            start_of_today = datetime.now(timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
            q = session.query(Trade).filter(Trade.entry_time >= start_of_today)
            oq = session.query(Trade).filter_by(status='OPEN')
            if user_id is not None:
                q = q.filter(Trade.user_id == user_id)
                oq = oq.filter(Trade.user_id == user_id)
            if not include_paper:
                q = q.filter((Trade.is_paper == False) | (Trade.is_paper.is_(None)))  # noqa: E712
                oq = oq.filter((Trade.is_paper == False) | (Trade.is_paper.is_(None)))  # noqa: E712
            trades = q.order_by(Trade.entry_time.desc()).all()

            # Also include any OPEN trades regardless of entry date, so user can see them
            open_trades = oq.all()
            
            # Merge and deduplicate
            all_trades = list({t.id: t for t in (trades + open_trades)}.values())
            all_trades.sort(key=lambda x: x.entry_time or datetime.min, reverse=True)
            
            session.expunge_all(); return all_trades
        finally: self.Session.remove()

    def get_daily_loss(self, user_id=None):
        """Today's realized PnL. Computed from trades (not DailyStats) when a
        user is given, because DailyStats is a platform-wide aggregate and
        would otherwise apply one user's losses to everyone's limit."""
        session = self.get_session()
        try:
            today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
            if user_id is None:
                stats = session.query(DailyStats).filter_by(date=today).first()
                return stats.daily_pnl if stats else 0.0
            row = session.execute(text(
                "SELECT COALESCE(SUM(pnl),0) FROM trades "
                "WHERE status='CLOSED' AND pnl IS NOT NULL AND user_id = :uid "
                f"{REAL_ONLY} "
                f"AND {self._date_trunc_sql('exit_time')} = :d"), {'uid': user_id, 'd': today}).fetchone()
            return float(row[0] or 0.0)
        finally: self.Session.remove()

    # -------------------------------------------------------------
    # Paper funding ledger (2026-12-05)
    #
    # The paper runner used to charge no funding at all, so a paper book's
    # equity was optimistic by exactly the funding its positions would have
    # paid. These methods record one row per (position, settlement) and feed
    # funding into equity, daily loss and the drawdown curve, so the brakes
    # see the same money a live account would.
    # -------------------------------------------------------------

    def has_paper_funding(self, user_id, trade_id, settlement_ms):
        session = self.get_session()
        try:
            return session.query(PaperFunding.id).filter_by(
                user_id=user_id, trade_id=trade_id, settlement_ms=settlement_ms,
            ).first() is not None
        finally:
            self.Session.remove()

    def record_paper_funding(self, data: dict):
        """Record one settlement idempotently. Returns (row_dict, applied).

        `settlement_id` is `<trade_id>:<settlement_ms>`; the UNIQUE constraint
        is the duplicate guard, so a restart, a duplicate exchange reply or a
        replayed cycle can apply the same settlement only once. A row that
        already exists is returned with applied=False, never re-charged.
        """
        session = self.get_session()
        try:
            trade = session.get(Trade, int(data['trade_id']))
            sid = f"{data['trade_id']}:{int(data['settlement_ms'])}"
            if (trade is None or not trade.is_paper or trade.user_id != int(data['user_id'])
                    or trade.strategy != data['strategy'] or trade.pair != data['pair']
                    or trade.side != data.get('side', trade.side)
                    or data.get('settlement_id', sid) != sid):
                raise ValueError('paper settlement does not match trade ownership')
            # A01: the evidence a settlement came from must belong to the same
            # instrument on the same venue as the trade. A row charged to a
            # Gate position from Binance evidence is not a rounding problem -
            # it is a different instrument's settlement.
            from core.paper_funding import venue_for_exchange
            expected_venue = venue_for_exchange(getattr(trade, 'exchange', None))
            claimed = data.get('venue')
            if claimed and venue_for_exchange(claimed) != expected_venue:
                raise ValueError(
                    f'paper settlement venue {claimed!r} does not match the '
                    f"trade's venue {expected_venue!r}")
            claimed_account = data.get('venue_account')
            trade_account = getattr(trade, 'venue_account', None)
            if claimed_account and trade_account and claimed_account != trade_account:
                raise ValueError(
                    f'paper settlement account {claimed_account!r} does not '
                    f"match the trade's account {trade_account!r}")
            existing = session.query(PaperFunding).filter_by(settlement_id=sid).first()
            if existing:
                if (existing.user_id != trade.user_id or
                        (float(existing.amount), float(existing.rate), float(existing.notional))
                        != tuple(float(data[k]) for k in ('amount', 'rate', 'notional'))):
                    raise ValueError('conflicting paper settlement evidence')
                return ({'id': existing.id, 'settlement_id': existing.sid
                         if hasattr(existing, 'sid') else existing.settlement_id,
                         'amount': float(existing.amount)}, False)
            amount = float(data['amount'])
            if not math.isfinite(amount):
                raise ValueError(f'paper funding amount not finite: {amount!r}')
            row = PaperFunding(
                user_id=int(data['user_id']), trade_id=int(data['trade_id']),
                strategy=data['strategy'], pair=data['pair'],
                side=trade.side, settlement_ms=int(data['settlement_ms']),
                rate=float(data['rate']), notional=float(data['notional']),
                amount=amount, mark_source=data.get('mark_source'),
                settlement_id=sid,
                venue=(expected_venue if not data.get('venue')
                       else str(data['venue']).lower()),
                venue_account=(data.get('venue_account')
                               or trade.venue_account),
                exchange_event_id=data.get('exchange_event_id'),
                created_at=datetime.now(timezone.utc))
            session.add(row)
            session.commit()
            return ({'id': row.id, 'settlement_id': row.settlement_id,
                     'amount': float(row.amount)}, True)
        except Exception as e:
            session.rollback()
            logger.error(f"record_paper_funding failed: {e}")
            return (None, False)
        finally:
            self.Session.remove()

    # Funding schedules are NOT inferred from this ledger. Authoritative
    # venue settlement history is discovered from the venue's public
    # funding-rate endpoint (`core.funding_schedule.FundingScheduleService`).
    # The instrument type comes from the venue's own market metadata
    # (`core.instrument_metadata`), never from the symbol spelling: staging
    # stores perps as `WIF/USDT` without a settle suffix, and the old
    # `':' not in pair` test classified every one of them as spot, which made
    # funding reconciliation vacuous (V13 audit, defect H1).
    @staticmethod
    def _funding_venue(exchange):
        e = (exchange or '').lower()
        if not e:
            return 'unknown'
        if e in ('gate', 'gateio', 'gate-usdt'):
            return 'gate-usdt'
        if e in ('binance', 'binanceusdm', 'binance-usdm', 'binance_futures'):
            return 'binance-usdm'
        return e

    @staticmethod
    def _align_up(ms, interval_ms):
        if interval_ms <= 0:
            return int(ms)
        return int(((int(ms) + interval_ms - 1) // interval_ms) * interval_ms)

    def paper_funding_reconciliation(self, user_id, strategy, since_ms=None,
                                     funding_intervals=None,
                                     funding_schedules=None,
                                     instrument_lookup=None,
                                     funding_service=None,
                                     settlement_deadline_s=120,
                                     now_ms=None):
        """Full funding-integrity audit for one paper book (read-only).

        Coverage uses authoritative venue settlement evidence only. Recorded
        rows never establish the schedule: a missing settlement is reported as
        missing and can never be reinterpreted as an interval change. Pairs
        without evidence are `unresolved` and cannot pass.

        Checks: ownership/provenance (foreign references and orphans included),
        signed amounts, duplicate/conflicting event ids, venue/account
        provenance, and missing/delayed/unexpected settlements on the pair's
        own schedule, with `since_ms` aligned to the grid.

        V16.3 settlement synchronization: a boundary that passed less than
        `settlement_deadline_s` ago is reported as **pending**, not missing.
        The venue publishes and the booking worker commits a few seconds after
        the nominal boundary (observed 30-31 s); a verifier sampling at +16 s
        was calling that "missing". Pending obligations are explicit and
        bounded: after the deadline they become missing and fail. All reads
        share one transaction snapshot so ledger, trades and equity describe
        the same instant.
        """
        from core.funding_schedule import FundingScheduleStore, get_default_store
        if instrument_lookup is None:
            from core import instrument_metadata
            instrument_lookup = instrument_metadata.lookup
        if funding_service is None:
            from core.funding_schedule import get_default_service
            funding_service = get_default_service()
        now_ms = int(now_ms if now_ms is not None
                     else datetime.now(timezone.utc).timestamp() * 1000)
        snapshot_started_ms = now_ms
        try:
            deadline_s = max(0.0, float(settlement_deadline_s))
        except (TypeError, ValueError):
            deadline_s = 120.0
        if since_ms is None:
            since_ms = now_ms - 7 * 24 * 3600 * 1000
        overrides = funding_intervals or {}
        if isinstance(funding_schedules, FundingScheduleStore):
            store = funding_schedules
        elif isinstance(funding_schedules, dict):
            store = FundingScheduleStore.from_mapping(funding_schedules)
        else:
            store = get_default_store()
        session = self.get_session()
        try:
            # One read transaction = one snapshot. Without it every statement
            # could see a different instant while the booking worker commits,
            # so a settlement could be both "booked" and "missing" in one
            # report. WAL readers keep the snapshot until rollback.
            if session.bind is not None and \
                    session.bind.dialect.name == 'sqlite':
                try:
                    session.execute(text('BEGIN'))
                except Exception:                 # noqa: BLE001 - reported
                    pass
            rows = session.query(PaperFunding).filter_by(
                user_id=int(user_id), strategy=strategy).all()
            trade_ids = {r.trade_id for r in rows}
            # Deliberately NOT user-filtered: foreign references must be seen.
            trades = {t.id: t for t in session.query(Trade).filter(
                Trade.id.in_(trade_ids)).all()} if trade_ids else {}
            foreign = [r.id for r in rows
                       if r.trade_id not in trades
                       or trades[r.trade_id].user_id != r.user_id]
            orphans = [r.id for r in rows if r.trade_id not in trades]
            provenance = [r.id for r in rows
                          if r.trade_id in trades
                          and (trades[r.trade_id].strategy != r.strategy
                               or trades[r.trade_id].pair != r.pair)]
            account_mismatch = [r.id for r in rows
                                if r.trade_id in trades
                                and r.venue_account
                                and trades[r.trade_id].venue_account
                                and r.venue_account != trades[r.trade_id].venue_account]
            sign_mismatch = []
            for r in rows:
                side = 1 if (r.side or '').upper() == 'LONG' else -1
                expected = -side * float(r.rate or 0.0) * float(r.notional or 0.0)
                if abs(expected - float(r.amount or 0.0)) > max(
                        1e-8, abs(expected) * 1e-6):
                    sign_mismatch.append(r.id)
            event_groups = {}
            per_trade_events = {}
            for r in rows:
                if not r.exchange_event_id:
                    continue
                key = (r.venue, r.exchange_event_id)
                event_groups.setdefault(key, []).append(r)
                per_trade_events.setdefault(key + (r.trade_id,), []).append(r)
            # One venue funding event is legitimately shared by every open
            # position at that instant. A duplicate is the same event booked
            # twice for the SAME trade, not the same event applied to two
            # different trades.
            duplicate_keys = {(venue, event_id, trade_id)
                              for (venue, event_id, trade_id), group
                              in per_trade_events.items() if len(group) > 1}
            conflicts = sorted({
                f'{venue}:{event_id}'
                for (venue, event_id), group in event_groups.items()
                if len({(int(r.settlement_ms), round(float(r.rate or 0.0), 12))
                        for r in group}) > 1})
            for (venue, event_id), group in event_groups.items():
                conflicting = len({(int(r.settlement_ms),
                                    round(float(r.rate or 0.0), 12))
                                   for r in group}) > 1
                if conflicting and len({r.trade_id for r in group}) > 1:
                    # A reused event id with contradictory time/rate across
                    # trades is a duplicate signal too (usually an orphan).
                    duplicate_keys.add((venue, event_id, '*'))
            duplicate_event_ids = len(duplicate_keys)
            rows_by_trade = {}
            for r in rows:
                if r.trade_id in trades:
                    rows_by_trade.setdefault(r.trade_id, []).append(r)
            any_trades = session.query(Trade).filter(
                Trade.user_id == int(user_id), Trade.strategy == strategy,
                Trade.is_paper == True).all()  # noqa: E712
            # A01: scope is (venue, pair, venue account). A pair string alone
            # merged two accounts - or two venues - into one settlement grid.
            by_scope = {}
            for t in any_trades:
                t_venue = self._funding_venue(getattr(t, 'exchange', None))
                key = (t_venue, t.pair, str(getattr(t, 'venue_account', '') or ''))
                by_scope.setdefault(key, []).append(t)
            # A01: a row whose recorded venue is not the trade's venue is
            # contaminated evidence, reported rather than averaged in.
            from core.paper_funding import (venue_for_exchange as _canonical,
                                            venue_for_exchange)
            venue_mismatch = [r.id for r in rows
                              if r.trade_id in trades
                              and r.venue
                              and _canonical(r.venue) != venue_for_exchange(
                                  getattr(trades[r.trade_id], 'exchange', None))]
            schedule, missing, delayed, unexpected = [], [], [], []
            pending = []
            unresolved, unjudged = [], []
            for (venue, pair, account), pair_trades in by_scope.items():
                # A row recorded against another venue is contaminated
                # evidence: it must be reported (venue_mismatches) and it must
                # NOT satisfy this venue's obligation.
                pair_rows = [r for t in pair_trades
                             for r in rows_by_trade.get(t.id, [])
                             if not r.venue
                             or venue_for_exchange(r.venue) == venue]
                exchange = next((getattr(t, 'exchange', None)
                                 for t in pair_trades
                                 if getattr(t, 'exchange', None)), None)
                meta = instrument_lookup(exchange, pair)
                if meta.get('error'):
                    # The venue did not answer: the instrument type is
                    # unknown, so nothing about this pair can be judged.
                    unresolved.append({'pair': pair, 'venue': venue,
                                       'venue_account': account or None,
                                       'reason': 'instrument metadata: '
                                                 + str(meta['error'])})
                    schedule.append({'pair': pair, 'instrument': 'unknown',
                                     'interval_h': None,
                                     'source': 'unresolved'})
                    for r in pair_rows:
                        unjudged.append(r.id)
                    continue
                instrument = meta.get('kind')
                if instrument == 'spot':
                    schedule.append({'pair': pair, 'instrument': instrument,
                                     'interval_h': None,
                                     'source': 'venue metadata: spot (no funding)'})
                    for r in pair_rows:
                        unexpected.append({'row_id': r.id, 'pair': pair,
                                           'settlement_ms': int(r.settlement_ms),
                                           'reason': 'spot instrument funds nothing'})
                    continue

                def interval_at(t_ms, _pair=pair, _venue=venue):
                    if _pair in overrides:
                        return (int(overrides[_pair]), 'operator override')
                    # A03: live, timestamped venue evidence WINS over the
                    # shipped static capture. The static file is a snapshot
                    # with no freshness guarantee; letting it override the
                    # venue's own current cadence is how a stale 8h file
                    # hides a 4h instrument (and an interval change).
                    if funding_service is not None:
                        try:
                            ev = funding_service.resolve(_venue, _pair, t_ms)
                        except Exception:           # noqa: BLE001 - reported
                            ev = None
                        if ev:
                            return (ev['interval_ms'],
                                    f"dynamic: {ev['source']}")
                    ev = store.resolve(_venue, _pair, t_ms)
                    if ev:
                        return (ev['interval_ms'],
                                f"static: {ev['source']}")
                    return (None, None)

                first_ev = None
                for t in pair_trades:
                    if getattr(t, 'entry_time', None) is None:
                        continue
                    entry_ms = int(t.entry_time.replace(
                        tzinfo=timezone.utc).timestamp() * 1000)
                    first_ev = first_ev or interval_at(entry_ms)
                if not first_ev or not first_ev[0]:
                    unresolved.append({'pair': pair, 'venue': venue,
                                       'venue_account': account or None,
                                       'reason': 'no authoritative settlement '
                                                 'schedule evidence'})
                    schedule.append({'pair': pair, 'instrument': instrument,
                                     'interval_h': None, 'source': 'unresolved'})
                    for r in pair_rows:
                        unjudged.append(r.id)
                    continue
                next_boundary_ms = self._align_up(now_ms + 1, first_ev[0])
                schedule.append({'pair': pair, 'instrument': instrument,
                                 'venue': venue, 'venue_account': account or None,
                                 'interval_h': round(first_ev[0] / 3600000, 3),
                                 'next_boundary_ms': next_boundary_ms,
                                 'source': first_ev[1]})
                # A venue settles at its own instant: Binance's fundingTime
                # is routinely a few hundred milliseconds after the nominal
                # boundary. Comparing a recorded settlement to the grid with
                # `==` therefore reported every real settlement as both
                # "unexpected" and "missing" at once. Matching within the
                # venue's own clock tolerance is the honest comparison.
                from core.funding_schedule import TOLERANCE_MS
                tolerance = max(int(TOLERANCE_MS), 1000)
                covered = set()
                expected = []
                for t in pair_trades:
                    if getattr(t, 'entry_time', None) is None:
                        continue
                    entry_ms = int(t.entry_time.replace(
                        tzinfo=timezone.utc).timestamp() * 1000)
                    exit_ms = (int(t.exit_time.replace(
                        tzinfo=timezone.utc).timestamp() * 1000)
                        if t.status == 'CLOSED' and getattr(t, 'exit_time', None)
                        else now_ms)
                    step, _src = interval_at(entry_ms)
                    t_ms = self._align_up(max(entry_ms, int(since_ms)), step)
                    if t_ms <= entry_ms:
                        t_ms += step
                    guard = 0
                    while t_ms <= min(exit_ms, now_ms) and guard < 10000:
                        guard += 1
                        expected.append((t.id, t_ms))
                        step, _src = interval_at(t_ms)
                        if not step:
                            break
                        t_ms += step
                expected_by_trade = {}
                exit_by_trade = {}
                for tid, exp_ms in expected:
                    expected_by_trade.setdefault(tid, []).append(exp_ms)
                for t in pair_trades:
                    if getattr(t, 'entry_time', None) is None:
                        continue
                    exit_by_trade[t.id] = (
                        int(t.exit_time.replace(tzinfo=timezone.utc).timestamp()
                            * 1000)
                        if t.status == 'CLOSED' and getattr(t, 'exit_time', None)
                        else now_ms)
                for r in pair_rows:
                    ms = int(r.settlement_ms)
                    match = None
                    for exp_ms in expected_by_trade.get(r.trade_id, ()):
                        if abs(exp_ms - ms) <= tolerance:
                            match = exp_ms
                            break
                    if match is None:
                        unexpected.append({'row_id': r.id, 'pair': pair,
                                           'settlement_ms': ms,
                                           'reason': 'not on the authoritative '
                                                     'settlement grid'
                                                     f' (+/-{tolerance} ms)'})
                        continue
                    covered.add((r.trade_id, match))
                    created = (r.created_at.replace(tzinfo=timezone.utc)
                               if r.created_at is not None else None)
                    step, _src = interval_at(ms)
                    if created is not None and step and (
                            int(created.timestamp() * 1000) - ms) > step:
                        delayed.append({'row_id': r.id, 'pair': pair,
                                        'settlement_ms': ms,
                                        'delay_h': round(
                                            (int(created.timestamp() * 1000) - ms)
                                            / 3600000, 2)})
                for tid, exp_ms in expected:
                    if (tid, exp_ms) in covered:
                        continue
                    exit_ms = exit_by_trade.get(tid)
                    # A settlement exactly at the close IS eligible
                    # (entry < t <= exit). Only a grid point slightly AFTER
                    # the close is ambiguous, because the venue may have
                    # settled a moment after the position was flat.
                    if (exit_ms is not None
                            and 0 < exp_ms - exit_ms <= tolerance):
                        # A settlement within the venue's clock tolerance of
                        # the close is ambiguous: the position may have been
                        # flat before it. Reported as neither charged nor
                        # missing rather than guessing.
                        continue
                    age_s = max(0.0, (now_ms - int(exp_ms)) / 1000.0)
                    if age_s < deadline_s:
                        # The boundary has just passed. The venue has not
                        # published / the worker has not booked yet; this is
                        # pending within an explicit deadline, never healthy
                        # silence and never an immediate failure.
                        pending.append({'trade_id': tid, 'pair': pair,
                                        'settlement_ms': int(exp_ms),
                                        'age_s': round(age_s, 1),
                                        'remaining_s': round(
                                            deadline_s - age_s, 1)})
                        continue
                    missing.append({'trade_id': tid, 'pair': pair,
                                    'settlement_ms': exp_ms})
            ledger = float(sum(r.amount or 0.0 for r in rows))
            with_f = float(self.paper_momentum_equity(
                user_id, 0.0, strategy=strategy, include_funding=True))
            without_f = float(self.paper_momentum_equity(
                user_id, 0.0, strategy=strategy, include_funding=False))
            violations = bool(foreign or orphans or provenance or
                              account_mismatch or venue_mismatch or
                              sign_mismatch or duplicate_event_ids or conflicts
                              or missing or unexpected)
            coverage = 'unresolved' if unresolved else 'complete'
            pending_count = len(pending)
            oldest_pending_age_s = (max((p['age_s'] for p in pending),
                                        default=None))
            ledger_ms = [int(r.settlement_ms) for r in rows]
            next_boundaries = [s['next_boundary_ms'] for s in schedule
                               if s.get('next_boundary_ms')]
            exact_rows = sum(1 for r in rows if r.mark_source in (
                'venue_mark', 'venue_settlement_mark'))
            estimated_rows = sum(1 for r in rows if r.mark_source not in (
                'venue_mark', 'venue_settlement_mark', None, 'entry_price'))
            mark_quality = {
                'quality': ('mixed' if exact_rows and estimated_rows
                            else 'estimated' if estimated_rows
                            else 'exact' if exact_rows else 'unknown'),
                'exact_rows': exact_rows, 'estimated_rows': estimated_rows}
            return {'user_id': int(user_id), 'strategy': strategy,
                    'rows': len(rows), 'signed_total': ledger,
                    'equity_delta_from_funding': with_f - without_f,
                    'mark_quality': mark_quality,
                    'ownership_mismatches': len(foreign),
                    'foreign_rows': foreign, 'orphan_rows': orphans,
                    'provenance_mismatches': len(provenance),
                    'account_mismatches': len(account_mismatch),
                    'venue_mismatches': venue_mismatch,
                    'sign_mismatches': len(sign_mismatch),
                    'duplicate_event_ids': int(duplicate_event_ids),
                    'conflicting_event_ids': conflicts,
                    'schedule': schedule,
                    'coverage': coverage,
                    'unresolved': unresolved,
                    'unjudged_rows': unjudged,
                    'funding_instruments': [s['pair'] for s in schedule
                                            if s['interval_h']],
                    'missing_settlements': missing,
                    'missing_count': len(missing),
                    'pending_settlements': pending,
                    'pending_count': pending_count,
                    'oldest_pending_age_s': oldest_pending_age_s,
                    'settlement_deadline_s': deadline_s,
                    'snapshot_started_ms': snapshot_started_ms,
                    'last_settlement_ms': (max(ledger_ms) if ledger_ms
                                           else None),
                    'next_boundary_ms': (min(next_boundaries)
                                         if next_boundaries else None),
                    'delayed_settlements': delayed,
                    'unexpected_settlements': unexpected,
                    'since_ms': int(since_ms),
                    'isolated': not foreign and not orphans and not provenance
                    and not account_mismatch and not venue_mismatch,
                    'ok': not violations and not unresolved,
                    'reconciled': abs((with_f - without_f) - ledger) < 1e-6
                    and not violations and not unresolved}
        except Exception as e:
            return {'user_id': int(user_id), 'strategy': strategy,
                    'error': f'{type(e).__name__}: {e}', 'ok': False,
                    'coverage': 'unresolved'}
        finally:
            self.Session.remove()

    def paper_funding_total(self, user_id, strategy):
        """Signed sum of funding applied to one paper book (all time)."""
        session = self.get_session()
        try:
            row = session.execute(text(
                "SELECT COALESCE(SUM(amount),0) FROM paper_funding "
                "WHERE user_id = :uid AND strategy = :st"),
                {'uid': user_id, 'st': strategy}).fetchone()
            return float(row[0] or 0.0)
        except Exception as e:
            logger.error(f"paper_funding_total failed: {e}")
            return None
        finally:
            self.Session.remove()

    def paper_funding_mark_quality(self, user_id, strategy):
        """Exact vs estimated settlement marks already in the ledger.

        `settle_book` can report `mark_exact` for the rows it just booked;
        that says nothing about rows booked earlier. This reads the ledger so
        a summary never calls an estimated result exact (F04).
        """
        session = self.get_session()
        try:
            rows = session.execute(text(
                "SELECT mark_source, COUNT(*) FROM paper_funding "
                "WHERE user_id = :uid AND strategy = :st "
                "GROUP BY mark_source"),
                {'uid': int(user_id), 'st': strategy}).fetchall()
            estimated = exact = unknown = 0
            for source, count in rows:
                n = int(count or 0)
                if source in ('venue_mark', 'venue_settlement_mark'):
                    exact += n
                elif source in (None, 'entry_price'):
                    unknown += n
                else:
                    estimated += n
            quality = ('mixed' if exact and estimated
                       else 'estimated' if estimated
                       else 'exact' if exact
                       else 'unknown' if unknown else None)
            return {'quality': quality, 'exact_rows': exact,
                    'estimated_rows': estimated, 'unknown_rows': unknown}
        except Exception as e:                    # noqa: BLE001 - reported
            logger.error(f"paper_funding_mark_quality failed: {e}")
            return {'quality': None, 'error': f'{type(e).__name__}: {e}'}
        finally:
            self.Session.remove()

    def paper_funding_today(self, user_id, strategy):
        """Signed funding applied to one paper book so far today (UTC)."""
        session = self.get_session()
        try:
            # The settlement's own UTC date, not the moment the runner got
            # around to applying it: a settlement paid at 23:59 belongs to that
            # day's loss even if the cycle noticed it at 00:01.
            today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
            rows = session.execute(text(
                "SELECT amount, settlement_ms FROM paper_funding "
                "WHERE user_id = :uid AND strategy = :st"),
                {'uid': user_id, 'st': strategy}).fetchall()
            total = 0.0
            for amount, ms in rows:
                if amount is None or ms is None:
                    continue
                day = datetime.fromtimestamp(int(ms) / 1000.0,
                                             tz=timezone.utc).strftime('%Y-%m-%d')
                if day == today:
                    total += float(amount)
            return total
        except Exception as e:
            logger.error(f"paper_funding_today failed: {e}")
            return None
        finally:
            self.Session.remove()

    def paper_funding_last_ms(self, pair, strategy):
        """Latest settlement ms already recorded for a pair in one book."""
        session = self.get_session()
        try:
            row = session.execute(text(
                "SELECT MAX(settlement_ms) FROM paper_funding "
                "WHERE pair = :p AND strategy = :st"),
                {'p': pair, 'st': strategy}).fetchone()
            return int(row[0]) if row and row[0] is not None else None
        except Exception as e:
            logger.error(f"paper_funding_last_ms failed: {e}")
            return None
        finally:
            self.Session.remove()

    def books_needing_financials(self, user_id):
        """Every paper book of this account that has money or an obligation.

        A12: V13 published financials only for the strategies the running
        engine happened to hold, so a book that had just closed its last
        position (or whose strategy is no longer selected) lost its summary
        even though it still had realised P&L and funding to report.
        """
        from core.funding_summary import books_needing_financials
        return books_needing_financials(self, user_id)

    def paper_books_with_funding_work(self, backfill_days=30):
        """Paper books with an OPEN position or a CLOSED trade still inside
        the backfill window, across every account.

        V15: funding settlement used to be enqueued only from an account's
        runtime loop, so a disabled account, a closed-only book or an account
        that switched exchange/strategy could keep an outstanding obligation
        that nothing ever revisited. This query is deliberately independent of
        the runtime roster and of the currently selected strategy.
        """
        cutoff = (datetime.now(timezone.utc)
                  - timedelta(days=max(1, int(backfill_days)))).replace(
                      tzinfo=None)
        session = self.get_session()
        try:
            rows = session.execute(text("""
                SELECT DISTINCT user_id, strategy
                  FROM trades
                 WHERE is_paper = 1
                   AND strategy IS NOT NULL
                   AND (status = 'OPEN'
                        OR (status = 'CLOSED' AND exit_time IS NOT NULL
                            AND exit_time >= :cutoff))
                 ORDER BY user_id, strategy
            """), {'cutoff': cutoff}).fetchall()
            return [{'user_id': int(r[0]), 'strategy': r[1]}
                    for r in rows if r[0] is not None and r[1]]
        except Exception as e:                    # noqa: BLE001 - reported
            logger.error(f'paper_books_with_funding_work failed: {e}')
            return []
        finally:
            self.Session.remove()

    def paper_funding_count(self, user_id, strategy):
        """How many settlements this book has been charged."""
        session = self.get_session()
        try:
            row = session.execute(text(
                "SELECT COUNT(*) FROM paper_funding "
                "WHERE user_id = :uid AND strategy = :st"),
                {'uid': user_id, 'st': strategy}).fetchone()
            return int(row[0] or 0)
        except Exception as e:
            logger.error(f"paper_funding_count failed: {e}")
            return None
        finally:
            self.Session.remove()

    def upsert_funding_coverage(self, data: dict):
        """Record the latest funding-evidence state for one (book, venue, pair).

        One row per key, updated in place: the observability ledger must not
        grow with every engine cycle. Returns True when the row was written.
        """
        for attempt in range(2):
            session = self.get_session()
            try:
                row = session.query(FundingCoverage).filter_by(
                    user_id=int(data['user_id']), strategy=data['strategy'],
                    venue=data['venue'], pair=data['pair']).first()
                now = datetime.now(timezone.utc)
                values = {
                    'booked_total': data.get('booked_total'),
                    'verified_zero': data.get('verified_zero'),
                    'evidence_complete': data.get('evidence_complete'),
                    'interval_ms': data.get('interval_ms'),
                    'next_boundary_ms': data.get('next_boundary_ms'),
                    'window_since_ms': data.get('window_since_ms'),
                    'window_until_ms': data.get('window_until_ms'),
                    'schedule_source': (data.get('schedule_source') or None)
                    and str(data['schedule_source'])[:64],
                    'listing_ms': data.get('listing_ms'),
                }
                if row is None:
                    row = FundingCoverage(
                        user_id=int(data['user_id']), strategy=data['strategy'],
                        venue=data['venue'], pair=data['pair'],
                        status=data['status'], reason=data.get('reason'),
                        checked_ms=int(data['checked_ms']),
                        expected_settlements=data.get('expected'),
                        booked_settlements=data.get('booked'),
                        created_at=now, updated_at=now, **values)
                    session.add(row)
                else:
                    row.status = data['status']
                    row.reason = data.get('reason')
                    row.checked_ms = int(data['checked_ms'])
                    row.expected_settlements = data.get('expected')
                    row.booked_settlements = data.get('booked')
                    for key, value in values.items():
                        setattr(row, key, value)
                    row.updated_at = now
                session.commit()
                return True
            except Exception as e:
                session.rollback()
                # Two processes can insert the same (book, venue, pair) at the
                # same instant; the UNIQUE key decides and the loser updates.
                if attempt == 0 and 'ntegrity' in type(e).__name__ + str(e):
                    continue
                logger.error(f"upsert_funding_coverage failed: {e}")
                return False
            finally:
                self.Session.remove()
        return False

    def funding_coverage_state(self, user_id, strategy=None):
        """Coverage rows plus an explicit error field (B04).

        `funding_coverage_rows()` returns `[]` both when there is no evidence
        and when the table cannot be read, which let a missing-evidence book
        look clean. Callers that make a financial decision need to tell those
        apart, so the failure mode is a field here, not an empty list.
        """
        try:
            return {'rows': self._funding_coverage_rows(user_id, strategy),
                    'error': None}
        except Exception as exc:                  # noqa: BLE001 - reported
            return {'rows': [], 'error': f'{type(exc).__name__}: {exc}'}

    def _funding_coverage_rows(self, user_id, strategy=None):
        """The strict reader: raises when the ledger cannot be read."""
        session = self.get_session()
        try:
            q = session.query(FundingCoverage).filter_by(
                user_id=int(user_id))
            if strategy:
                q = q.filter_by(strategy=strategy)
            out = []
            for r in q.order_by(FundingCoverage.pair).all():
                out.append({'pair': r.pair, 'venue': r.venue,
                            'strategy': r.strategy, 'status': r.status,
                            'reason': r.reason,
                            'checked_ms': int(r.checked_ms),
                            'checked_at': datetime.fromtimestamp(
                                int(r.checked_ms) / 1000.0,
                                tz=timezone.utc).isoformat(),
                            'expected_settlements': r.expected_settlements,
                            'booked_settlements': r.booked_settlements,
                            'booked_total': r.booked_total,
                            'verified_zero': (None if r.verified_zero is None
                                              else bool(r.verified_zero)),
                            'evidence_complete': (
                                None if r.evidence_complete is None
                                else bool(r.evidence_complete)),
                            'interval_ms': r.interval_ms,
                            'next_boundary_ms': r.next_boundary_ms,
                            'window_since_ms': r.window_since_ms,
                            'window_until_ms': r.window_until_ms,
                            'schedule_source': r.schedule_source,
                            'listing_ms': r.listing_ms})
            return out
        finally:
            self.Session.remove()

    def funding_coverage_rows(self, user_id, strategy=None):
        """Funding-evidence state per pair for one book (M5 observability)."""
        try:
            return self._funding_coverage_rows(user_id, strategy)
        except Exception as e:                    # noqa: BLE001 - reported
            logger.error(f"funding_coverage_rows failed: {e}")
            return []

    def paper_daily_loss(self, user_id, strategy):
        """Today's realized PnL for ONE paper book, in that book's own scope.

        `get_daily_loss` is deliberately real-money only, and each paper book
        has its own equity, so a shared figure would let one book's losing day
        stop another book's entries. Scoped by strategy exactly like
        `realized_pnl_curve` (NULL legacy rows read as 'mean_reversion').

        Returns 0.0 when nothing closed today; raises on an unreadable result
        so the caller can fail closed instead of assuming "no loss".
        """
        session = self.get_session()
        try:
            today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
            args = {'uid': user_id, 'd': today,
                    'st': strategy if strategy else 'mean_reversion'}
            scope = "AND COALESCE(strategy, 'mean_reversion') = :st"
            row = session.execute(text(
                "SELECT COALESCE(SUM(pnl),0) FROM trades "
                "WHERE status='CLOSED' AND pnl IS NOT NULL AND user_id = :uid "
                "AND COALESCE(is_paper, 0) = 1 " + scope +
                f" AND {self._date_trunc_sql('exit_time')} = :d"), args).fetchone()
            # Funding is money the book paid or received today, exactly like a
            # close: a book that paid funding has lost more than its closed
            # trades alone show.
            funding = self.paper_funding_today(user_id, strategy)
            return float(row[0] or 0.0) + (funding or 0.0)
        finally:
            self.Session.remove()

    def realized_pnl_curve(self, user_id: int, strategy: str = None,
                           paper: bool = False):
        """Realised PnLs of this account's closed trades, oldest first.

        Feeds the peak-to-trough drawdown hold. Scoped by strategy for the
        paper books, which each start from their own stake; for real money
        every closed real trade counts (one account, one equity curve).
        """
        session = self.get_session()
        try:
            args = {'uid': user_id, 'paper': 1 if paper else 0}
            scope = "" if paper else REAL_ONLY
            if paper and strategy:
                scope = "AND COALESCE(strategy, 'mean_reversion') = :st"
                args['st'] = strategy
            rows = session.execute(text(
                "SELECT pnl, exit_time FROM trades "
                "WHERE user_id = :uid AND status = 'CLOSED' AND pnl IS NOT NULL "
                "AND COALESCE(is_paper, 0) = :paper " + scope +
                " ORDER BY exit_time ASC, id ASC"), args).fetchall()
            curve = [(r[1], float(r[0])) for r in rows if r[0] is not None]
            if paper:
                # Funding settlements are equity events in their own right: a
                # settlement paid mid-hold must move the drawdown curve at that
                # moment, not only when the position eventually closes.
                fund_rows = session.execute(text(
                    "SELECT amount, settlement_ms FROM paper_funding "
                    "WHERE user_id = :uid AND strategy = :st "
                    "ORDER BY settlement_ms ASC, id ASC"),
                    {'uid': user_id, 'st': strategy}).fetchall()
                curve += [(datetime.fromtimestamp(int(r[1]) / 1000.0, tz=timezone.utc),
                           float(r[0])) for r in fund_rows
                          if r[0] is not None and r[1] is not None]

                def _when(value):
                    if value is None:
                        return (1, 0.0)
                    if isinstance(value, datetime):
                        if value.tzinfo is not None:
                            value = value.astimezone(timezone.utc).replace(
                                tzinfo=None)
                        return (0, value.timestamp())
                    try:
                        parsed = datetime.fromisoformat(str(value))
                        if parsed.tzinfo is not None:
                            parsed = parsed.astimezone(
                                timezone.utc).replace(tzinfo=None)
                        return (0, parsed.timestamp())
                    except ValueError:
                        return (1, 0.0)

                # SQLite returns DATETIME as text while the funding rows above
                # are datetime objects; comparing them directly raised
                # TypeError and made the whole curve unreadable (F06).
                curve.sort(key=lambda x: _when(x[0]))
            return [v for _t, v in curve]
        except Exception as e:
            logger.error(f"realized_pnl_curve failed for {user_id}/{strategy}: {e}")
            return None
        finally:
            self.Session.remove()

    def get_recent_real_close_pnls(self, user_id: int, limit: int = 5):
        """The `limit` most recent realized real-money PnLs, newest first.

        Feeds the losing-streak entry hold. REAL_ONLY keeps simulated rows
        out; rows with no pnl recorded are skipped rather than counted as
        wins; exit_time ordering desc needs the index on status that
        production already carries (small slice regardless).
        """
        session = self.get_session()
        try:
            rows = session.execute(text(
                "SELECT pnl FROM trades "
                "WHERE status='CLOSED' AND pnl IS NOT NULL AND user_id = :uid "
                f"{REAL_ONLY} "
                "ORDER BY exit_time DESC LIMIT :lim"), {'uid': user_id, 'lim': int(limit)}).fetchall()
            return [float(r[0]) for r in rows]
        finally: self.Session.remove()

    def track_day(self, user_id: int, strategy: str, paper: bool, day: str = None):
        """One track's realised record for one UTC day.

        Scoped by strategy AND paper flag for the same reason `strategy_trades`
        is: an account can hold a simulated book and a real one, and a report
        that mixes them is worse than no report. `day` is bound as a parameter
        rather than interpolated — comparing against CAST(CURRENT_DATE AS CHAR)
        raises a collation error on utf8mb4 columns.
        """
        session = self.get_session()
        day = day or datetime.now(timezone.utc).strftime('%Y-%m-%d')
        try:
            rows = session.execute(text(f"""
                SELECT pair, amount, entry_price, exit_price, stop_loss, pnl
                FROM trades
                WHERE user_id = :uid AND status = 'CLOSED' AND pnl IS NOT NULL
                  AND COALESCE(strategy, 'mean_reversion') = :st
                  AND COALESCE(is_paper, 0) = :paper
                  AND {self._date_trunc_sql('exit_time')} = :d
            """), {'uid': user_id, 'st': strategy, 'paper': 1 if paper else 0,
                   'd': day}).fetchall()

            out = {'day': day, 'strategy': strategy, 'paper': bool(paper),
                   'user_id': user_id, 'trades': len(rows), 'wins': 0,
                   'losses': 0, 'pnl': 0.0, 'best': None, 'worst': None,
                   'avg_r': None}
            rs = []
            for pair, amount, entry, exit_price, stop, pnl in rows:
                pnl = float(pnl)
                out['pnl'] += pnl
                if pnl > 0:
                    out['wins'] += 1
                elif pnl < 0:
                    out['losses'] += 1
                if out['best'] is None or pnl > out['best'][1]:
                    out['best'] = (pair, pnl)
                if out['worst'] is None or pnl < out['worst'][1]:
                    out['worst'] = (pair, pnl)
                if stop and amount and entry:
                    risk = abs(float(entry) - float(stop)) * float(amount)
                    # A trailed stop is written back over stop_loss, so the row
                    # no longer records the risk originally taken; an implied
                    # R outside a sane band is dropped rather than reported.
                    if risk > 0 and abs(pnl / risk) < 10:
                        rs.append(pnl / risk)
            if rs:
                out['avg_r'] = sum(rs) / len(rs)
            # With one trade, "best" and "worst" are both just that trade
            # restated — and a lone loss listed as the day's best reads as a
            # bug. The net PnL line already says it.
            if out['trades'] < 2:
                out['best'] = out['worst'] = None
            return out
        except Exception as e:
            logger.error(f"track_day failed for {user_id}/{strategy}: {e}")
            return {'day': day, 'strategy': strategy, 'paper': bool(paper),
                    'user_id': user_id, 'trades': 0, 'wins': 0, 'losses': 0,
                    'pnl': 0.0, 'best': None, 'worst': None, 'avg_r': None}
        finally:
            self.Session.remove()

    def track_summary(self, user_id: int, strategy: str, paper: bool,
                      start_equity: float = None):
        """All-time realised figures for one track, plus the equity-curve
        numbers that decide whether a person could actually have sat through
        it — a total return hides both the depth of the hole and the length
        of the losing run.

        Drawdown needs `start_equity`, and is None without it. Measured
        against the running PnL alone it is meaningless: a track whose first
        trade wins $1.87 and whose second gives back $1.80 shows a 96%
        "drawdown" on a $100 stake that barely moved. A real-money account
        has no start we can trust either — deposits and withdrawals are not
        in the trades table — so it gets no drawdown figure rather than a
        wrong one.
        """
        session = self.get_session()
        try:
            rows = session.execute(text("""
                SELECT pnl FROM trades
                WHERE user_id = :uid AND status = 'CLOSED' AND pnl IS NOT NULL
                  AND COALESCE(strategy, 'mean_reversion') = :st
                  AND COALESCE(is_paper, 0) = :paper
                ORDER BY exit_time ASC, id ASC
            """), {'uid': user_id, 'st': strategy,
                   'paper': 1 if paper else 0}).fetchall()

            pnls = [float(r[0]) for r in rows]
            out = {'trades': len(pnls), 'wins': sum(1 for p in pnls if p > 0),
                   'losses': sum(1 for p in pnls if p < 0),
                   'pnl': sum(pnls),
                   'max_drawdown': 0.0 if start_equity else None,
                   'worst_streak': 0, 'best_streak': 0}

            equity = peak = float(start_equity) if start_equity else 0.0
            streak = best = worst = 0
            for p in pnls:
                equity += p
                peak = max(peak, equity)
                if start_equity and peak > 0:
                    out['max_drawdown'] = max(out['max_drawdown'],
                                              (peak - equity) / peak * 100.0)
                if p < 0:
                    streak = streak - 1 if streak < 0 else -1
                    worst = min(worst, streak)
                elif p > 0:
                    streak = streak + 1 if streak > 0 else 1
                    best = max(best, streak)
            out['worst_streak'] = abs(worst)
            out['best_streak'] = best
            return out
        except Exception as e:
            logger.error(f"track_summary failed for {user_id}/{strategy}: {e}")
            return {'trades': 0, 'wins': 0, 'losses': 0, 'pnl': 0.0,
                    'max_drawdown': None, 'worst_streak': 0, 'best_streak': 0}
        finally:
            self.Session.remove()

    def open_positions_for(self, user_id: int, strategy: str, paper: bool):
        """Open rows for one track — what a status or open-book alert needs."""
        session = self.get_session()
        try:
            rows = session.execute(text("""
                SELECT id, pair, side, amount, entry_price, stop_loss,
                       take_profit, entry_time
                FROM trades
                WHERE user_id = :uid AND status = 'OPEN'
                  AND COALESCE(strategy, 'mean_reversion') = :st
                  AND COALESCE(is_paper, 0) = :paper
                ORDER BY id ASC
            """), {'uid': user_id, 'st': strategy,
                   'paper': 1 if paper else 0}).fetchall()
            return [{'id': r[0], 'pair': r[1], 'side': r[2],
                     'amount': float(r[3]) if r[3] else None,
                     'entry_price': float(r[4]) if r[4] else None,
                     'stop_loss': float(r[5]) if r[5] else None,
                     'take_profit': float(r[6]) if r[6] else None,
                     # a raw SELECT gives a datetime on MariaDB, text on SQLite
                     'entry_time': _iso(r[7])}
                    for r in rows]
        except Exception as e:
            logger.error(f"open_positions_for failed for {user_id}/{strategy}: {e}")
            return []
        finally:
            self.Session.remove()

    def update_stop_loss(self, trade_id: int, new_stop_loss: float,
                         new_stop_order_id: str = None, be_trigger_ms: int = None):
        session = self.get_session()
        try:
            trade = session.query(Trade).filter_by(id=trade_id).first()
            if trade:
                trade.stop_loss = new_stop_loss
                if new_stop_order_id is not None:
                    trade.stop_order_id = new_stop_order_id
                if be_trigger_ms is not None:
                    # When the stop moved to break-even, record WHEN it
                    # became effective (the trigger bar's close, as epoch ms
                    # UTC). A restart re-derives the paper lifecycle from
                    # candles; without this stamp it cannot tell the bar that
                    # created the break-even stop from the bars it protects,
                    # and re-judges the trigger bar against the level it
                    # created - a loss the live account never took.
                    try:
                        meta = (json.loads(trade.signal_metadata)
                                if isinstance(trade.signal_metadata, str)
                                else (trade.signal_metadata or {}))
                    except (ValueError, TypeError):
                        meta = {}
                    meta['be_trigger_close_ms'] = int(be_trigger_ms)
                    trade.signal_metadata = json.dumps(meta)
                session.commit()
        except Exception as e: session.rollback(); logger.error(f"Error updating stop loss: {e}")
        finally: self.Session.remove()

    def set_be_stop_order_id(self, trade_id: int, order_id):
        """Record the NEW stop of a break-even move before anything else is
        touched. Written the moment the order exists, so a crash during the
        swap leaves a row that says which stop is live at the entry price."""
        session = self.get_session()
        try:
            t = session.query(Trade).filter_by(id=trade_id).first()
            if t:
                t.be_stop_order_id = str(order_id) if order_id is not None else None
                session.commit()
            return True
        except Exception as e:
            session.rollback(); logger.error(f"set_be_stop_order_id failed: {e}")
            return False
        finally: self.Session.remove()

    def finalize_break_even(self, trade_id: int, stop_loss: float, stop_order_id):
        """The break-even swap is complete: the new stop is the position's
        stop and the old one is confirmed gone. One transaction, so a restart
        never sees the price moved but the ids half-swapped."""
        session = self.get_session()
        try:
            t = session.query(Trade).filter_by(id=trade_id).first()
            if t:
                t.stop_loss = float(stop_loss)
                t.stop_order_id = str(stop_order_id) if stop_order_id is not None else None
                t.be_stop_order_id = None
                session.commit()
            return True
        except Exception as e:
            session.rollback(); logger.error(f"finalize_break_even failed: {e}")
            return False
        finally: self.Session.remove()

    def get_daily_reports(self, user_id=None):
        session = self.get_session()
        try:
            scope = ("AND user_id = :uid " if user_id is not None else "") + REAL_ONLY
            params = {'uid': user_id} if user_id is not None else {}
            query = text(f'''
                SELECT
                    {self._date_trunc_sql('exit_time')} as date,
                    COUNT(*) as total_trades,
                    SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) as wins,
                    SUM(CASE WHEN pnl <= 0 THEN 1 ELSE 0 END) as losses,
                    SUM(pnl) as daily_pnl,
                    MAX(pnl) as best_trade,
                    MIN(pnl) as worst_trade
                FROM trades
                WHERE status = 'CLOSED' AND pnl IS NOT NULL AND exit_time IS NOT NULL {scope}
                GROUP BY date
                ORDER BY date DESC
            ''')
            result = session.execute(query, params).fetchall()
            
            daily_reports = []
            for row in result:
                date = row[0]
                # MySQL hands back Decimal for SUM(); without these casts the
                # dashboard receives JSON strings and its arithmetic silently
                # misbehaves (string concatenation instead of addition).
                total = int(row[1] or 0)
                wins = int(row[2] or 0)
                losses = int(row[3] or 0)
                pnl = float(row[4] or 0.0)
                best = float(row[5] or 0.0)
                worst = float(row[6] or 0.0)
                win_rate = (wins / total * 100) if total > 0 else 0.0
                daily_reports.append({
                    'date': date,
                    'total_trades': total,
                    'wins': wins,
                    'losses': losses,
                    'win_rate': round(win_rate, 2),
                    'daily_pnl': round(pnl, 2),
                    'best_trade': round(best, 2),
                    'worst_trade': round(worst, 2)
                })
            return daily_reports
        finally:
            self.Session.remove()

    def _date_trunc_sql(self, column):
        """Truncate a DATETIME column to YYYY-MM-DD in the current dialect."""
        if self.engine.url.drivername.startswith('sqlite'):
            return f"substr({column}, 1, 10)"
        return f"DATE_FORMAT({column}, '%Y-%m-%d')"

    def _duration_minutes_sql(self):
        """Average trade duration, in the dialect actually in use.

        `julianday()` is SQLite-only — it silently worked until the move to
        MySQL, where it raises 1305 and takes the whole report down with it.
        """
        if self.engine.url.drivername.startswith('sqlite'):
            return "AVG(julianday(exit_time) - julianday(entry_time)) * 24 * 60"
        return "AVG(TIMESTAMPDIFF(SECOND, entry_time, exit_time)) / 60.0"

    def get_full_report(self, user_id=None):
        session = self.get_session()
        try:
            scope = ("AND user_id = :uid " if user_id is not None else "") + REAL_ONLY
            params = {'uid': user_id} if user_id is not None else {}
            duration_expr = self._duration_minutes_sql()
            query = text(f'''
                SELECT
                    COUNT(*) as total_trades,
                    SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) as wins,
                    SUM(pnl) as total_pnl,
                    MAX(pnl) as largest_win,
                    MIN(pnl) as largest_loss,
                    AVG(CASE WHEN pnl > 0 THEN pnl ELSE NULL END) as avg_win,
                    AVG(CASE WHEN pnl <= 0 THEN pnl ELSE NULL END) as avg_loss,
                    {duration_expr} as avg_duration_minutes
                FROM trades
                WHERE status = 'CLOSED' AND pnl IS NOT NULL {scope}
            ''')
            row = session.execute(query, params).fetchone()
            
            # MySQL returns SUM/AVG as Decimal, which serialises to a JSON
            # string and breaks arithmetic in the dashboard. Coerce here.
            total = int(row[0] or 0)
            wins = int(row[1] or 0)
            total_pnl = float(row[2] or 0.0)
            largest_win = float(row[3] or 0.0)
            largest_loss = float(row[4] or 0.0)
            avg_win = float(row[5] or 0.0)
            avg_loss = float(row[6] or 0.0)
            avg_dur = float(row[7] or 0.0)
            
            win_rate = (wins / total * 100) if total > 0 else 0.0
            
            daily_query = text(f'''
                SELECT SUM(pnl) as daily_pnl
                FROM trades
                WHERE status = 'CLOSED' AND pnl IS NOT NULL AND exit_time IS NOT NULL {scope}
                GROUP BY {self._date_trunc_sql('exit_time')}
            ''')
            daily_pnls = [r[0] for r in session.execute(daily_query, params).fetchall() if r[0] is not None]
            
            consistency_metric = "insufficient data yet"
            if len(daily_pnls) >= 7:
                mean_pnl = sum(daily_pnls) / len(daily_pnls)
                try:
                    std_dev = statistics.stdev(daily_pnls)
                    if std_dev > 0:
                        consistency_metric = round(mean_pnl / std_dev, 2)
                    else:
                        consistency_metric = "N/A"
                except Exception:
                    pass

            return {
                'total_trades': total,
                'win_rate': round(win_rate, 2),
                'total_pnl': round(total_pnl, 2),
                'avg_win': round(avg_win, 2),
                'avg_loss': round(avg_loss, 2),
                'largest_win': round(largest_win, 2),
                'largest_loss': round(largest_loss, 2),
                'avg_duration_minutes': round(avg_dur, 1),
                'consistency_metric': consistency_metric
            }
        finally:
            self.Session.remove()

    def measured_risk_reward(self, user_id=None, limit=30):
        """Average |target-entry| / |stop-entry| over recent real trades.

        Reported instead of the configured multipliers whenever the target is
        placed dynamically, so the dashboard shows the ratio actually being
        traded rather than one from a strategy no longer in use.
        """
        session = self.get_session()
        try:
            scope = ('AND user_id = :uid ' if user_id is not None else '') + REAL_ONLY
            params = {'uid': user_id} if user_id is not None else {}
            rows = session.execute(text(f"""
                SELECT entry_price, stop_loss, take_profit
                FROM trades
                WHERE stop_loss IS NOT NULL AND take_profit IS NOT NULL {scope}
                ORDER BY id DESC LIMIT {int(limit)}
            """), params).fetchall()
            # Nothing moves a stop any more, but older trailing-era rows hold a
            # trailed stop and a nonsense ratio. Today's strategies set targets
            # up to about 3R (structure targets further), so only ratios
            # outside 0.3-6 are treated as such artefacts and dropped.
            ratios = []
            for entry, sl, tp in rows:
                risk = abs(float(entry) - float(sl))
                if risk <= 0:
                    continue
                r = abs(float(tp) - float(entry)) / risk
                if 0.3 <= r <= 6.0:
                    ratios.append(r)
            return round(sum(ratios) / len(ratios), 2) if ratios else None
        finally:
            self.Session.remove()

    def get_pair_breakdown(self, user_id=None):
        session = self.get_session()
        try:
            scope = ("AND user_id = :uid " if user_id is not None else "") + REAL_ONLY
            params = {'uid': user_id} if user_id is not None else {}
            query = text(f'''
                SELECT pair, SUM(pnl) as total_pnl, COUNT(*) as trades
                FROM trades
                WHERE status = 'CLOSED' AND pnl IS NOT NULL {scope}
                GROUP BY pair
                ORDER BY total_pnl DESC
            ''')
            result = session.execute(query, params).fetchall()
            return [{'pair': r[0], 'total_pnl': round(r[1], 2), 'trades': r[2]} for r in result]
        finally:
            self.Session.remove()

    def create_shadow_signal(self, data: dict):
        """
        Creates a new ShadowSignal if the signal_key doesn't already exist.
        Returns the ShadowSignal object or None on error/duplicate.
        """
        session = self.get_session()
        try:
            from sqlalchemy.exc import IntegrityError
            shadow = ShadowSignal(**data)
            session.add(shadow)
            session.commit()
            session.refresh(shadow)
            session.expunge(shadow)
            return shadow
        except IntegrityError:
            session.rollback()
            # Already exists for this cycle, perfectly fine to ignore
            return None
        except Exception as e:
            session.rollback()
            logger.error(f"Failed to create shadow signal: {e}")
            return None
        finally:
            self.Session.remove()

    def get_observing_shadows(self):
        """Returns all shadow signals that are actively observing an outcome."""
        session = self.get_session()
        try:
            shadows = session.query(ShadowSignal).filter(
                ShadowSignal.status.in_(['OBSERVING_ENTRY', 'OBSERVING_EXIT'])
            ).all()
            session.expunge_all()
            return shadows
        finally:
            self.Session.remove()

    def update_shadow_signal(self, shadow_id: int, update_data: dict):
        """Updates a shadow signal with counterfactual observations."""
        session = self.get_session()
        try:
            shadow = session.query(ShadowSignal).filter(ShadowSignal.id == shadow_id).first()
            if not shadow:
                return False
            
            for key, value in update_data.items():
                setattr(shadow, key, value)
                
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Failed to update shadow signal {shadow_id}: {e}")
            return False
        finally:
            self.Session.remove()

    @staticmethod
    def _candle_dt(value):
        """A candle time as a datetime, whatever form it arrives in (pandas
        Timestamp, datetime, or the str() of either, as the paper path passes
        it). MariaDB accepted the string; SQLite rejects it, so the signal log
        and the duplicate-signal check both failed there."""
        if value is None or value == '':
            return None
        if hasattr(value, 'to_pydatetime'):
            return value.to_pydatetime()
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value).strip())
        except ValueError:
            return None

    def has_signal_for_candle(self, user_id: int, symbol: str, strategy: str, side: str, candle_time) -> bool:
        """Check if we already processed a signal for this precise hourly candle."""
        session = self.get_session()
        try:
            from database.models import SignalEvent
            candle_time = self._candle_dt(candle_time)
            exists = session.query(SignalEvent).filter_by(
                user_id=user_id, symbol=symbol, strategy=strategy, 
                side=side, source_candle_time=candle_time
            ).first()
            return exists is not None
        except Exception as e:
            logger.error(f"Failed deduplication check: {e}")
            return False
        finally:
            session.close()

    def log_signal_event(self, data: dict) -> dict:
        """Persist a signal event record. Called as early as possible after
        check_entry() returns a signal, BEFORE trade creation."""
        session = self.get_session()
        try:
            from database.models import SignalEvent
            
            candle_time = self._candle_dt(data.get('source_candle_time'))

            evt = SignalEvent(
                user_id=data['user_id'],
                symbol=data['symbol'],
                side=data['side'],
                strategy=data.get('strategy', 'supply_demand'),
                timeframe=data.get('timeframe', '1h'),
                entry_price=data['entry_price'],
                stop_loss=data['stop_loss'],
                take_profit=data['take_profit'],
                rvol=data.get('rvol'),
                volume_24h=data.get('volume_24h'),
                volume_rank=data.get('volume_rank'),
                pair_universe_size=data.get('pair_universe_size'),
                zone_low=data.get('zone_low'),
                zone_high=data.get('zone_high'),
                zone_info=data.get('zone_info'),
                signal_score=data.get('signal_score'),
                market_regime=data.get('market_regime'),
                signal_status=data.get('signal_status', 'DETECTED'),
                rejection_reason=data.get('rejection_reason'),
                trade_id=data.get('trade_id'),
                source_candle_time=candle_time,
                shadow_quality_score=data.get('shadow_quality_score'),
                shadow_quality_status=data.get('shadow_quality_status'),
                shadow_reject_reason=data.get('shadow_reject_reason'),
                exchange=data.get('exchange'),
            )
            session.add(evt)
            session.commit()
            return {'id': evt.id, 'symbol': evt.symbol, 'signal_status': evt.signal_status}
        except Exception as e:
            session.rollback()
            logger.error(f"Failed to log signal event: {e}")
            return None
        finally:
            session.close()

    def update_signal_event(self, signal_id: int, status: str, trade_id: int = None, rejection_reason: str = None):
        """Update a signal event after trade creation or rejection."""
        session = self.get_session()
        try:
            from database.models import SignalEvent
            evt = session.query(SignalEvent).filter_by(id=signal_id).first()
            if evt:
                evt.signal_status = status
                if trade_id:
                    evt.trade_id = trade_id
                if rejection_reason:
                    evt.rejection_reason = rejection_reason
                session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Failed to update signal event {signal_id}: {e}")
        finally:
            session.close()

    def get_recent_signals(self, limit: int = 50, user_id=None) -> list:
        """Return the most recent signal events.

        `user_id` scopes the list to one account. Pass None only for a
        platform-wide view (admin monitoring); every per-user caller must
        pass it, or one subscriber reads everyone else's signals.
        """
        session = self.get_session()
        try:
            from database.models import SignalEvent
            q = session.query(SignalEvent)
            if user_id is not None:
                q = q.filter(SignalEvent.user_id == user_id)
            rows = q.order_by(SignalEvent.timestamp.desc()).limit(limit).all()
            result = []
            for r in rows:
                result.append({
                    'id': r.id,
                    'timestamp': r.timestamp.isoformat() if r.timestamp else None,
                    'user_id': r.user_id,
                    'symbol': r.symbol,
                    'timeframe': r.timeframe,
                    'side': r.side,
                    'strategy': r.strategy,
                    'entry_price': r.entry_price,
                    'stop_loss': r.stop_loss,
                    'take_profit': r.take_profit,
                    'rvol': r.rvol,
                    'volume_24h': r.volume_24h,
                    'volume_rank': r.volume_rank,
                    'pair_universe_size': r.pair_universe_size,
                    'zone_low': r.zone_low,
                    'zone_high': r.zone_high,
                    'zone_info': r.zone_info,
                    'signal_score': r.signal_score,
                    'market_regime': r.market_regime,
                    'signal_status': r.signal_status,
                    'rejection_reason': r.rejection_reason,
                    'trade_id': r.trade_id,
                    'shadow_quality_score': r.shadow_quality_score,
                    'shadow_quality_status': r.shadow_quality_status,
                    'shadow_reject_reason': r.shadow_reject_reason,
                    'shadow_would_reject': 'YES' if r.shadow_reject_reason else 'NO',
                })
            return result
        except Exception as e:
            logger.error(f"Failed to get recent signals: {e}")
            return []
        finally:
            session.close()


    def rate_limit_hit(self, key, limit, window_seconds, now=None):
        from datetime import datetime, timedelta, timezone
        from sqlalchemy import text
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is not None:
            now = now.astimezone(timezone.utc).replace(tzinfo=None)
        bucket = int(now.timestamp()) // max(1, int(window_seconds))
        bucket_start = datetime.fromtimestamp(bucket * int(window_seconds), timezone.utc).replace(tzinfo=None)
        expires = bucket_start + timedelta(seconds=int(window_seconds) * 2)
        full_key = f'{str(key)[:150]}:{bucket}'
        session = self.get_session()
        try:
            dialect = session.bind.dialect.name if session.bind is not None else ''
            if dialect in ('mysql', 'mariadb'):
                session.execute(text(
                    'INSERT INTO rate_limit_counters (`key`, `count`, bucket_start, expires_at) '
                    'VALUES (:k, 1, :b, :e) ON DUPLICATE KEY UPDATE count = count + 1'
                ), {'k': full_key, 'b': bucket_start, 'e': expires})
            else:
                session.execute(text(
                    'INSERT INTO rate_limit_counters (`key`, `count`, bucket_start, expires_at) '
                    'VALUES (:k, 1, :b, :e) ON CONFLICT(key) DO UPDATE SET count = count + 1'
                ), {'k': full_key, 'b': bucket_start, 'e': expires})
            session.commit()
            row = session.execute(text(
                'SELECT `count` FROM rate_limit_counters WHERE `key` = :k'
            ), {'k': full_key}).scalar()
            session.execute(text(
                'DELETE FROM rate_limit_counters WHERE expires_at < :n'
            ), {'n': now - timedelta(seconds=int(window_seconds) * 4)})
            session.commit()
            n = int(row or 0)
            return n <= int(limit), n
        except Exception as e:
            session.rollback()
            logger.error(f'rate_limit_hit failed: {type(e).__name__}: {str(e)[:120]}')
            return None, None
        finally:
            try:
                self.Session.remove()
            except Exception:
                pass

    def _rate_key(self, key, window_seconds, now):
        from datetime import datetime, timezone
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is not None:
            now = now.astimezone(timezone.utc).replace(tzinfo=None)
        bucket = int(now.timestamp()) // max(1, int(window_seconds))
        return f'{str(key)[:150]}:{bucket}', bucket

    def rate_limit_count(self, key, window_seconds, now=None):
        from sqlalchemy import text
        full_key, bucket = self._rate_key(key, window_seconds, now)
        # The window is a sliding period, but the counters are bucketed. Sum
        # the current and previous bucket so a lockout tripped at the end of a
        # bucket does not expire one second later (F12).
        prev_key = f'{str(key)[:150]}:{bucket - 1}'
        session = self.get_session()
        try:
            row = session.execute(text(
                'SELECT COALESCE(SUM(`count`),0) FROM rate_limit_counters '
                'WHERE `key` IN (:k0, :k1)'
            ), {'k0': full_key, 'k1': prev_key}).scalar()
            return int(row or 0)
        except Exception:
            session.rollback()
            return None
        finally:
            try:
                self.Session.remove()
            except Exception:
                pass

    def rate_limit_clear(self, key, window_seconds, now=None):
        from sqlalchemy import text
        full_key, bucket = self._rate_key(key, window_seconds, now)
        session = self.get_session()
        try:
            session.execute(text(
                'DELETE FROM rate_limit_counters WHERE `key` IN (:k0, :k1)'),
                {'k0': full_key, 'k1': f'{str(key)[:150]}:{bucket - 1}'})
            session.commit()
        except Exception:
            session.rollback()
        finally:
            try:
                self.Session.remove()
            except Exception:
                pass

    def mark_settlement_unsettled(self, trade_id: int, status: str = 'UNSETTLED') -> bool:
        from database.models import Trade as _Trade
        session = self.get_session()
        try:
            changed = session.query(_Trade).filter(
                _Trade.id == trade_id, _Trade.status == 'OPEN',
            ).update({_Trade.settlement_status: status}, synchronize_session=False)
            session.commit()
            return bool(changed)
        except Exception:
            session.rollback()
            return False
        finally:
            self.Session.remove()
