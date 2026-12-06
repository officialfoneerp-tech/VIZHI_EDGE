from sqlalchemy import (BigInteger, Boolean, Column, DateTime, Float,
                        Integer, String, Text)
from sqlalchemy.orm import declarative_base
from datetime import datetime, timezone

Base = declarative_base()


def _utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True)
    email = Column(String(255), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    name = Column(String(120), nullable=True)
    role = Column(String(16), default='user')          # 'user' | 'admin'
    status = Column(String(16), default='active')      # 'active' | 'suspended'
    created_at = Column(DateTime, default=_utcnow)
    last_login = Column(DateTime, nullable=True)
    telegram_chat_id = Column(String(32), nullable=True)   # set once they link
    telegram_code = Column(String(16), nullable=True)      # one-time linking code
    telegram_username = Column(String(64), nullable=True)
    reset_token = Column(String(64), nullable=True, index=True)
    reset_token_expires = Column(DateTime, nullable=True)


class Subscription(Base):
    __tablename__ = 'subscriptions'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)
    plan = Column(String(32), default='monthly')       # 'trial' | 'monthly' | 'yearly'
    status = Column(String(16), default='active')      # 'active' | 'expired' | 'cancelled'
    started_at = Column(DateTime, default=_utcnow)
    expires_at = Column(DateTime, nullable=False)
    amount = Column(Float, default=0.0)
    currency = Column(String(8), default='INR')
    notes = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=_utcnow)


class UserSettings(Base):
    """Per-user bot configuration. API credentials are Fernet-encrypted at rest."""
    __tablename__ = 'user_settings'
    user_id = Column(Integer, primary_key=True)
    api_key_enc = Column(Text, nullable=True)
    api_secret_enc = Column(Text, nullable=True)
    api_verified = Column(Boolean, default=False)
    bot_enabled = Column(Boolean, default=False)
    risk_per_trade_percent = Column(Float, default=2.0)
    max_open_trades = Column(Integer, default=3)
    daily_loss_limit_percent = Column(Float, default=10.0)
    pairs_json = Column(Text, nullable=True)       # null = use the platform default list
    # 'supply_demand' or 'smc'.
    strategy_mode = Column(String(32), nullable=True)
    # Simulate fills instead of sending orders. An unproven strategy runs here
    # first; nothing reaches Binance while this is on.
    paper_mode = Column(Boolean, default=True)
    # V3.2.6 Operational Health State
    health_status = Column(String(16), default='READY') # 'READY' | 'SAFE'
    safe_mode_reason = Column(String(128), nullable=True)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)


class Trade(Base):
    __tablename__ = 'trades'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=True, index=True)   # null = legacy single-user rows
    pair = Column(String(32), nullable=False, index=True)
    side = Column(String(8), nullable=False)
    amount = Column(Float, nullable=False)
    entry_price = Column(Float, nullable=False)
    exit_price = Column(Float, nullable=True)
    stop_loss = Column(Float, nullable=True)
    take_profit = Column(Float, nullable=True)
    stop_order_id = Column(String(64), nullable=True)   # exchange-side resting stop order id
    tp_order_id = Column(String(64), nullable=True)     # exchange-side resting take-profit order id
    # Break-even move in progress (2026-11-26): the NEW stop placed at the
    # entry price while the OLD stop is still resting. Set the moment the new
    # order exists and cleared only once the old one is confirmed cancelled
    # and stop_order_id points at the new one. A restart can therefore finish
    # a half-done move without placing a second stop or leaving the position
    # unprotected.
    be_stop_order_id = Column(String(64), nullable=True)
    # Resting ENTRY order, for strategies that wait at a price instead of
    # taking one. The row is written with status='PENDING' BEFORE the order is
    # placed, so if the bot dies between placing and filling, the intended
    # stop and target are still on disk — otherwise a fill during a restart
    # leaves a real position with no stop and nothing that knows what it
    # should have been.
    entry_order_id = Column(String(64), nullable=True)
    zone_key = Column(String(255), nullable=True)  # Links back to the zone that spawned this trade
    entry_atr = Column(Float, nullable=True)        # ATR at entry time — trailing/breakeven use this fixed scale
    exit_reason = Column(String(64), nullable=True)     # Stop Loss / Take Profit / Trailing / Manual etc.
    # Which strategy opened this row. Momentum positions are held to a
    # rebalance clock and carry no stop, so the mean-reversion stop/target
    # manager has to leave them alone.
    strategy = Column(String(32), default='supply_demand', index=True)
    # Paper rows are simulated fills — recorded so the strategy can be
    # measured, never sent to the exchange. Anything that reconciles against
    # real positions, or reports real money, must exclude them.
    is_paper = Column(Boolean, default=False, index=True)
    pnl = Column(Float, nullable=True)
    status = Column(String(16), default='OPEN', index=True)
    entry_time = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    exit_time = Column(DateTime, nullable=True)
    # ── V3.1 intelligence metadata ──
    # Normalized 0-100 signal quality score. Interpretation depends on
    # `strategy`: V2 stores trade_score (already 0-100); SMC stores
    # confluence_score normalised to 0-100; V1 has no scoring (NULL).
    signal_score = Column(Float, nullable=True)
    # Human-readable explanation of why the signal was generated.
    # Capped at 500 chars at the DB-handler boundary.
    entry_reason = Column(String(500), nullable=True)
    # Market regime at entry time: UP / DOWN / RANGING / NEUTRAL / BULLISH / BEARISH.
    market_regime = Column(String(32), nullable=True)
    # Complete, non-destructive persistence of the strategy's internal evaluation state.
    # Used purely for analytics. Does not influence execution or risk logic.
    signal_metadata = Column(Text, nullable=True)
    # The stop-loss as set at entry, before trailing / breakeven moves it.
    # Enables accurate original-risk and R-multiple calculation.
    original_stop_loss = Column(Float, nullable=True)
    # Trading fees for this position (entry + exit). Paper trades store the
    # calculated fee; live trades store the actual exchange-reported fee when
    # available, otherwise NULL. Never fabricated.
    fees = Column(Float, nullable=True)
    # Which venue this row was opened on. NULL only for rows written before
    # this column existed. A trade's prices, stops and notional rules are
    # venue-native, so the venue travels with the row: reconciling a Gate
    # position against Binance data is reconciling two different markets.
    # Deliberately not indexed: a migrated database gets the COLUMN only
    # (database/db_handler.py._migrate), and the two schemas must not differ.
    exchange = Column(String(16), nullable=True)

class BotState(Base):
    __tablename__ = 'bot_state'
    key = Column(String(64), primary_key=True)
    # TEXT, not VARCHAR(255): the lifecycle registry and the full risk
    # snapshot are JSON documents. SQLite never enforced the length, so the
    # same writes MariaDB rejected had been "passing" on the dev database -
    # a divergence that only surfaced on the real engine.
    value = Column(Text, nullable=False)


class Coupon(Base):
    """Redeemable code. `kind` is what it grants:
       free_days   — value = number of subscription days
       percent_off — value = % discount (stored for when payments are wired up)
    """
    __tablename__ = 'coupons'
    id = Column(Integer, primary_key=True)
    code = Column(String(32), nullable=False, unique=True, index=True)
    kind = Column(String(16), default='free_days')
    value = Column(Float, nullable=False)
    plan = Column(String(32), default='monthly')
    max_uses = Column(Integer, default=1)          # 0 = unlimited
    used_count = Column(Integer, default=0)
    per_user_limit = Column(Integer, default=1)
    expires_at = Column(DateTime, nullable=True)   # null = never
    active = Column(Boolean, default=True)
    notes = Column(String(255), nullable=True)
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=_utcnow)


class CouponRedemption(Base):
    __tablename__ = 'coupon_redemptions'
    id = Column(Integer, primary_key=True)
    coupon_id = Column(Integer, nullable=False, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    granted_days = Column(Integer, default=0)
    redeemed_at = Column(DateTime, default=_utcnow)


class AuditLog(Base):
    """Who did what — needed the moment more than one person can log in."""
    __tablename__ = 'audit_log'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=True, index=True)
    action = Column(String(64), nullable=False)
    detail = Column(String(500), nullable=True)
    ip = Column(String(45), nullable=True)
    created_at = Column(DateTime, default=_utcnow)

class DailyStats(Base):
    __tablename__ = 'daily_stats'
    date = Column(String(10), primary_key=True)
    total_trades = Column(Integer, default=0)
    winning_trades = Column(Integer, default=0)
    losing_trades = Column(Integer, default=0)
    daily_pnl = Column(Float, default=0.0)

class ShadowSignal(Base):
    """
    V3.3.4 Execution-Unselected Signal Population.
    Captures counterfactual outcomes of signals that were generated by the strategy
    but discarded by execution gates (e.g., RR_RANKING, MAX_OPEN).
    """
    __tablename__ = 'shadow_signals'
    id = Column(Integer, primary_key=True)
    
    # ── Identity & Deduplication ──
    signal_key = Column(String(128), nullable=False, unique=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    pair = Column(String(32), nullable=False, index=True)
    strategy = Column(String(32), nullable=False, index=True)
    side = Column(String(8), nullable=False)
    signal_timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    generation_candle_timestamp = Column(DateTime, nullable=False) # Strictly enforces look-ahead bias prevention
    
    # ── Signal Snapshot (Immutable) ──
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit = Column(Float, nullable=False)
    entry_atr = Column(Float, nullable=True)
    signal_score = Column(Float, nullable=True)
    market_regime = Column(String(32), nullable=True)
    signal_metadata = Column(Text, nullable=True)
    
    # ── Selection Context ──
    discard_reason = Column(String(64), nullable=False, index=True) # e.g. RR_RANKING, MAX_OPEN
    candidate_rank = Column(Integer, nullable=True)
    candidate_count = Column(Integer, nullable=True)
    room = Column(Integer, nullable=True)
    open_count = Column(Integer, nullable=True)
    busy_state = Column(Boolean, nullable=True)
    selected_rr_floor = Column(Float, nullable=True)
    observation_expiry_bars = Column(Integer, nullable=True)
    
    # ── Counterfactual Outcome ──
    status = Column(String(32), default='OBSERVING_ENTRY', index=True) # OBSERVING_ENTRY, OBSERVING_EXIT, EXPIRED, INVALIDATED, STOP_LOSS, TAKE_PROFIT, AMBIGUOUS
    entry_time = Column(DateTime, nullable=True)
    exit_time = Column(DateTime, nullable=True)
    evaluation_end_time = Column(DateTime, nullable=True)
    last_evaluated_candle = Column(DateTime, nullable=True) # Idempotency tracking
    
    gross_pnl = Column(Float, nullable=True)
    hypothetical_fees = Column(Float, nullable=True)
    net_pnl = Column(Float, nullable=True)
    gross_r = Column(Float, nullable=True)
    net_r = Column(Float, nullable=True)
    outcome_confidence = Column(String(32), nullable=True) # DETERMINISTIC, CONSERVATIVE, AMBIGUOUS


class EquitySnapshot(Base):
    """One observed (wallet, floating P&L, realized total) point per account.

    Exists for ONE question the trade table cannot answer: did the account's
    equity move because it TRADED, or because money entered or left it?

    `wallet - realized_total` is the account's own baseline. Trading moves
    `wallet` only when a position closes, and moves `realized_total` by the
    same amount, so the baseline is untouched by trading. A deposit or a
    withdrawal moves `wallet` alone, which shows up here as an `external_flow`
    and rebases the equity curve from that moment on.

    Without this, the peak-to-trough drawdown brake charges a withdrawal as a
    trading LOSS (a 300 withdrawal on a 1,000 account read as a 30 % drawdown)
    and lets a deposit MASK a real breach. The detection is deliberately
    conservative: anything below `MIN_FLOW_FRACTION` of the wallet is treated
    as trading (funding, fees, rounding) and never as a flow.
    """
    __tablename__ = 'equity_snapshots'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)
    at = Column(DateTime, nullable=False, index=True)
    wallet = Column(Float, nullable=False)
    floating_pnl = Column(Float, nullable=True)
    realized_total = Column(Float, nullable=False)
    # Signed money that entered (+) or left (-) the account between this
    # snapshot and the previous one. NULL when nothing was detected.
    external_flow = Column(Float, nullable=True)


class SignalEvent(Base):
    """Every S&D signal detected by the strategy, whether accepted or rejected.
    Persisted BEFORE paper/live trade creation so that metadata or execution
    failures cannot silently lose a valid signal."""
    __tablename__ = 'signal_events'
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    user_id = Column(Integer, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    timeframe = Column(String(8), default='1h')
    side = Column(String(8), nullable=False)            # LONG / SHORT
    strategy = Column(String(32), nullable=False, index=True)
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit = Column(Float, nullable=False)
    rvol = Column(Float, nullable=True)
    volume_24h = Column(Float, nullable=True)
    volume_rank = Column(Integer, nullable=True)
    pair_universe_size = Column(Integer, nullable=True)
    zone_low = Column(Float, nullable=True)
    zone_high = Column(Float, nullable=True)
    zone_info = Column(String(255), nullable=True)
    signal_score = Column(Float, nullable=True)
    market_regime = Column(String(32), nullable=True)
    signal_status = Column(String(16), default='DETECTED', index=True)  # DETECTED / ACCEPTED / REJECTED
    rejection_reason = Column(String(128), nullable=True)
    trade_id = Column(Integer, nullable=True)           # FK to trades.id if accepted
    source_candle_time = Column(DateTime, nullable=True, index=True)
    shadow_quality_score = Column(Float, nullable=True)
    shadow_quality_status = Column(String(16), nullable=True)
    shadow_reject_reason = Column(String(255), nullable=True)
    # The venue whose candles produced this signal (see Trade.exchange).
    exchange = Column(String(16), nullable=True)


class PaperFunding(Base):
    """One funding settlement applied to one paper position.

    Written by the paper-forward runner when a position was OPEN at an actual
    exchange settlement instant. `amount` is in account currency and SIGNED:
    negative = the position paid, positive = it received (a long pays a
    positive rate, a short receives it).

    `settlement_id` is `<trade_id>:<settlement_ms>` and carries a UNIQUE
    constraint, so a restart, a duplicate exchange reply or a replayed cycle
    can never charge the same settlement twice. The ledger - not the trade row
    - carries funding, which is also what prevents double-counting at close:
    the close books gross-minus-fees only, and the funding is already here.
    """
    __tablename__ = 'paper_funding'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)
    trade_id = Column(Integer, nullable=False, index=True)
    strategy = Column(String(32), nullable=False, index=True)
    pair = Column(String(32), nullable=False)
    side = Column(String(8), nullable=False)
    settlement_ms = Column(BigInteger, nullable=False, index=True)
    rate = Column(Float, nullable=False)
    notional = Column(Float, nullable=False)
    amount = Column(Float, nullable=False)
    mark_source = Column(String(16), nullable=True)   # candle_close / entry_price
    settlement_id = Column(String(64), nullable=False, unique=True)
    created_at = Column(DateTime, nullable=True)


class RateLimitCounter(Base):
    """Fixed-window atomic counter shared by all web workers.

    The key already contains the window bucket; the unique key is the
    primary key. An UPSERT increments it atomically in MariaDB/SQLite, so two
    workers cannot both believe a login attempt is the first one.
    """
    __tablename__ = 'rate_limit_counters'
    key = Column(String(191), primary_key=True)
    count = Column(Integer, nullable=False, default=0)
    bucket_start = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
