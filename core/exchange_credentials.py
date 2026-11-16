"""The ONE active exchange connection per account: where it is recorded, and
when it may be changed.

ONE implementation, three callers:

    dashboard/app.py                  the connect / disconnect routes
    tools/gateio_admin_connect.py     the admin CLI
    core/exchange_factory.py          the engine's reader (`user_exchange_id`)

The engine decides which adapter a user's orders go through by reading
`excred:<uid>` out of bot_state. Anything that connects or removes a key has
to write that row the same way, or the engine trades the wrong venue - so the
guards and the writes live here rather than in each caller.

bot_state rows (keys <= 64 chars, values <= 255), identical to the ones
dashboard/accounts.py defines for the account system that is not deployed yet,
so the two cannot disagree when it ships:

    excred:<uid>          the ONE active connection   {"x": exchange, "fp": ..., "at": ...}
    exkey:<fingerprint>   the user id holding that API key
    exsel:<uid>           the exchange the user selected

NO SECRETS. Nothing here stores, returns or logs an API key or secret. The
registry keeps a SHA-256 fingerprint of the key, which cannot be reversed;
the key and secret themselves are encrypted by the caller's ConfigWriter and
live only in `user_settings`.
"""
import hashlib
import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Exchanges a user may choose in this release. MEXC has no execution adapter,
# so it is deliberately absent: offering it would let an account connect a key
# the engine can never trade.
SELECTABLE = ('binance', 'gateio')
LABELS = {'binance': 'Binance', 'gateio': 'Gate.io'}

# The exchange an account belongs to when it has no registry row at all: a key
# stored by the dashboard before the registry existed is the platform's own
# exchange. core.exchange_factory.user_exchange_id uses the same default.
LEGACY_EXCHANGE = 'binance'


def label(exchange):
    return LABELS.get(str(exchange or '').lower()) or str(exchange or '').title()


# ── keys ────────────────────────────────────────────────────────────
def key_fingerprint(exchange, api_key):
    """Irreversible fingerprint of an API key, for the registry and the audit
    log. Never the key or any part of it."""
    return hashlib.sha256(f'vizhi-exchange-key:{exchange}:{api_key}'.encode()).hexdigest()


def key_slot(fingerprint):
    return f'exkey:{fingerprint[:56]}'


def cred_slot(user_id):
    return f'excred:{int(user_id)}'


def sel_slot(user_id):
    return f'exsel:{int(user_id)}'


def _utcnow():
    return datetime.now(timezone.utc)


def _get_json(db, key):
    raw = db.get_meta(key)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _put(db, key, value):
    """Write and read back: db.set_meta logs a failure instead of raising, so
    a caller that does not re-read it cannot tell whether it landed."""
    db.set_meta(key, value)
    return db.get_meta(key) == value


def _put_json(db, key, obj):
    return _put(db, key, json.dumps(obj, separators=(',', ':')))


def claim_key(db, user_id, fingerprint):
    """Take the unique slot for this API key. The slot is the table's primary
    key, so two accounts can never both hold it. Returns the user id holding
    it after the call: `user_id` on success, someone else's when taken."""
    from database.models import BotState
    key = key_slot(fingerprint)
    uid = int(user_id)
    session = db.get_session()
    try:
        row = session.query(BotState).filter_by(key=key).first()
        if row is None:
            session.add(BotState(key=key, value=str(uid)))
        elif row.value in ('', str(uid)):
            row.value = str(uid)
        else:
            return int(row.value)
        session.commit()
        return uid
    except Exception:
        session.rollback()              # lost a race on the primary key
        row = session.query(BotState).filter_by(key=key).first()
        try:
            return int(row.value) if row and row.value else uid
        except ValueError:
            return uid
    finally:
        db.Session.remove()


def release_key(db, fingerprint):
    if fingerprint:
        db.set_meta(key_slot(fingerprint), '')


def credential_holder(db, fingerprint, exclude_uid=None):
    """User id that already has this API key connected, if another does."""
    raw = db.get_meta(key_slot(fingerprint))
    if not raw:
        return None
    try:
        holder = int(raw)
    except ValueError:
        return None
    if exclude_uid is not None and holder == int(exclude_uid):
        return None
    return holder


# ── reading the connection ──────────────────────────────────────────
def active_connection(db, user_id, default=LEGACY_EXCHANGE):
    """The account's ONE active exchange connection as the ENGINE reads it, or
    None.

    A key stored before the registry existed has no `excred` row; the engine
    then treats the account as the platform exchange, so that IS its live
    connection and a second exchange must not be added beside it.
    """
    stored = bool((db.get_user_settings(user_id) or {}).get('api_key_enc'))
    d = _get_json(db, cred_slot(user_id)) or {}
    if d.get('fp'):
        return {'exchange': str(d.get('x') or default), 'fingerprint': d['fp'],
                'connected_at': d.get('at'), 'key_stored': stored, 'source': 'registry'}
    if stored:
        return {'exchange': default, 'fingerprint': None, 'connected_at': None,
                'key_stored': True, 'source': 'legacy'}
    return None


def selected_exchange(db, user_id):
    value = db.get_meta(sel_slot(user_id))
    return value if value in SELECTABLE else None


def select_exchange(db, user_id, exchange):
    exchange = str(exchange or '').lower()
    return exchange in SELECTABLE and _put(db, sel_slot(user_id), exchange)


def open_real_money_trades(db, user_id):
    """OPEN or PENDING real-money rows. Paper rows are not counted: a
    simulated book has no exchange to lose. Raises when it cannot be read -
    the caller must then change nothing."""
    from sqlalchemy import or_
    from database.models import Trade
    session = db.get_session()
    try:
        return session.query(Trade).filter(
            Trade.user_id == user_id,
            Trade.status.in_(('OPEN', 'PENDING')),
            or_(Trade.is_paper == False, Trade.is_paper.is_(None))).count()     # noqa: E712
    finally:
        db.Session.remove()


# ── may this credential be changed? ─────────────────────────────────
# (code, message) - the message is safe to show the account holder: no
# exchange error text, no credentials, no other account's email.
def position_blocker(db, user_id, verb='changing'):
    """None when no real money is at stake, else (code, message).

    Removing or replacing the key while a real position or resting order is
    live leaves it to its exchange-side stop alone: nothing reconciles it,
    nothing replaces a bracket that fires, and the engine drops the runtime
    that was managing it. A count that cannot be READ blocks too - when we do
    not know whether money is at risk, the safe answer is to change nothing.
    """
    try:
        open_rows = open_real_money_trades(db, user_id)
    except Exception as e:
        logger.error(f"[user {user_id}] open-position check failed: {type(e).__name__}")
        return ('position_check_failed',
                'Your open positions could not be checked just now, so the exchange '
                'connection was left untouched. Try again in a moment.')
    if open_rows:
        return ('open_positions',
                f'You have {open_rows} open real-money position(s) or resting order(s). '
                f'Close them first - the bot manages them with this API key, and {verb} '
                f'it would leave them with nothing but their exchange-side stop.')
    return None


def registry_blocker(db, user_id, exchange, fingerprint, *, replace=False):
    """None when this key may become the account's connection, else
    (code, message). The registry rules only - no position check, so a caller
    that already has its own open-position guard keeps exactly one:

      * the exchange must have an execution adapter in this release;
      * ONE active connection per account: another exchange is refused rather
        than replaced silently, and a new key for the SAME exchange needs an
        explicit `replace`;
      * an API key already connected to another account is refused.
    """
    exchange = str(exchange or '').lower()
    if exchange not in SELECTABLE:
        return ('exchange_not_supported',
                'Choose Binance or Gate.io: those are the exchanges this platform trades.')
    current = active_connection(db, user_id)
    if current and current['exchange'] != exchange:
        return ('exchange_active',
                f"{label(current['exchange'])} is your active exchange. Remove that "
                f"connection before connecting {label(exchange)}: only one exchange can "
                f"be connected at a time.")
    if current and not replace:
        return ('credential_exists',
                'An API key is already connected. Use "Replace key" to change it.')
    if credential_holder(db, fingerprint, exclude_uid=user_id):
        return ('credential_in_use',
                'This API key is already connected to another account. Create a separate '
                'key, or contact support.')
    return None


def connect_blocker(db, user_id, exchange, fingerprint, *, replace=False):
    """Every guard, for a caller that has no open-position guard of its own
    (the admin CLI). None when the key may be stored, else (code, message).
    Runs BEFORE the exchange is contacted and before anything is written, so a
    refusal costs nothing and changes nothing."""
    exchange = str(exchange or '').lower()
    if exchange not in SELECTABLE:
        return ('exchange_not_supported',
                'Choose Binance or Gate.io: those are the exchanges this platform trades.')
    return (position_blocker(db, user_id, 'changing')
            or registry_blocker(db, user_id, exchange, fingerprint, replace=replace))


def disconnect_blocker(db, user_id):
    """None when the credential may be removed, else (code, message)."""
    return position_blocker(db, user_id, 'removing')


# ── writing the connection ──────────────────────────────────────────
def store(db, user_id, exchange, fingerprint, key_enc, secret_enc, *, stop_bot=False):
    """Record a VERIFIED key as this account's one active connection.

    Returns (None, previous_fingerprint) on success, else (code, message) with
    nothing changed. The registry is written FIRST, because a failure there
    must leave no credential behind; and if the credential write then fails the
    registry is rolled back, so the account is never left pointing at an
    exchange with nothing behind it.

    `stop_bot` stops the account's bot as part of the write, for a caller that
    wants a new key started deliberately. The dashboard does NOT pass it: its
    connect route has never stopped the bot on a key change, and this module
    is not the place to change that behaviour.
    """
    uid = int(user_id)
    exchange = str(exchange).lower()
    if claim_key(db, uid, fingerprint) != uid:
        return ('credential_in_use',
                'This API key was claimed by another account just now - nothing was stored.')
    current = active_connection(db, uid) or {}
    previous_fp = current.get('fingerprint')
    previous_row = db.get_meta(cred_slot(uid)) or ''      # restored as-is on failure
    if not _put_json(db, cred_slot(uid),
                     {'x': exchange, 'fp': fingerprint, 'at': _utcnow().isoformat()}):
        release_key(db, fingerprint)
        return ('registry_write_failed',
                'Could not save the connection. Nothing was changed - try again.')

    updates = {'api_key_enc': key_enc, 'api_secret_enc': secret_enc, 'api_verified': True}
    if stop_bot:
        updates['bot_enabled'] = False      # a new key is started deliberately
    if not db.update_user_settings(uid, **updates):
        release_key(db, fingerprint)
        if previous_fp:
            claim_key(db, uid, previous_fp)
        # The OLD row, not a blank one: the old key is still in user_settings,
        # and a blank row made the account read as Binance while it held a
        # Gate key - a Binance runtime built with a Gate credential.
        db.set_meta(cred_slot(uid), previous_row)
        return ('storage_failed',
                'Could not save the connection. Nothing was changed - try again.')
    if previous_fp and previous_fp != fingerprint:
        release_key(db, previous_fp)
    _put(db, sel_slot(uid), exchange)
    return (None, previous_fp)


def clear(db, user_id):
    """Remove the account's credential and its registry row. Returns the
    connection that was removed, or None. The bot is stopped first: never a
    runtime left without the credentials it was trading on."""
    uid = int(user_id)
    previous = active_connection(db, uid)
    if not db.update_user_settings(uid, bot_enabled=False, api_key_enc=None,
                                   api_secret_enc=None, api_verified=False):
        return False
    if previous and previous.get('fingerprint'):
        release_key(db, previous['fingerprint'])
    db.set_meta(cred_slot(uid), '')
    return previous
