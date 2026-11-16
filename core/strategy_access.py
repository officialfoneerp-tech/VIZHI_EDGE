"""Which strategies an account may open positions with.

Most strategies are open to every account that may trade at all. A strategy
named in PRO_STRATEGIES needs Pro:

    admin                                     always
    active subscription + confirmed payment   while the payment covers now

A trial, a gift, a free-days coupon, a payment still waiting for
confirmation, an expired plan and a revoked plan are all NOT Pro.

The rule is the one dashboard/accounts.py applies in has_paid(): the
`paid:<uid>` key in bot_state holds the time confirmed paid access runs to,
and it only counts while the subscription itself is live. It is written out
here as well because the engine needs it and core cannot import the dashboard
(the dashboard imports core, not the other way round); a test pins the two
equal so they cannot drift apart.

Everything here fails closed: state that cannot be read, or does not parse,
is not Pro. And it only ever answers "may this account OPEN a position with
this strategy" - managing a position or a resting entry that already exists
must never depend on it.
"""
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Strategies that need Pro. Every other strategy is untouched by this module.
PRO_STRATEGIES = frozenset({'adaptive'})

# Whether a confirmed payment makes an account Pro. OFF: in this release Pro is
# the admin accounts and nobody else, whatever the account store says. Nothing
# in production records a confirmed payment yet, and until something does - and
# has been reviewed - a `paid:<uid>` value must not be able to open the strategy
# to anyone. Turning this on is a code change with its own release, not a
# setting.
PAID_PRO_ENABLED = False


def paid_key(user_id):
    """bot_state key holding the time this account's confirmed paid access
    runs to (ISO format; empty once cleared)."""
    return f'paid:{int(user_id)}'


def _as_time(value):
    """An aware datetime from a datetime or the stored ISO string, else None.
    A naive value is UTC, as everywhere else in the account store."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value) if value else None
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def is_pro(role, sub_active, paid_until, now=None):
    """True when the account is Pro at `now` (default: this moment, UTC).

    `sub_active` is whether the account has a live subscription row - it must
    be the boolean True; `paid_until` is the `paid:<uid>` value, as stored or
    already parsed. Never raises: anything unusable is not Pro.
    """
    try:
        if role == 'admin':
            return True
        if not PAID_PRO_ENABLED:
            return False                 # admin-only release: see PAID_PRO_ENABLED
        if sub_active is not True:
            return False
        until = _as_time(paid_until)
        if until is None:
            return False
        now = _as_time(now) if now is not None else datetime.now(timezone.utc)
        if now is None:
            return False
        return until > now
    except Exception:
        return False


def pro_map(db, users, now=None):
    """{user_id: is Pro} for every row in `users`, with ONE read of the
    account store however many users there are.

    `users` are roster rows - dicts carrying 'id', 'role' and 'sub_active'
    (db.list_trading_roster()). A row that cannot be used is left out, so
    callers read the result with .get(uid, False). If the store cannot be
    read, nobody's payment is known and only admins are Pro. Never raises -
    this runs inside the engine cycle.
    """
    try:
        rows = [u for u in (users or []) if isinstance(u, dict) and u.get('id') is not None]
    except Exception:
        return {}

    if not PAID_PRO_ENABLED:
        # Only the role decides; the account store is not even read.
        out = {}
        for u in rows:
            try:
                out[u['id']] = is_pro(u.get('role'), u.get('sub_active'), None, now)
            except Exception:
                continue
        return out

    paid = None
    try:
        keys = []
        for u in rows:
            try:
                keys.append(paid_key(u['id']))
            except (TypeError, ValueError):
                pass
        paid = db.get_meta_many(keys) if keys else {}
        if not isinstance(paid, dict):
            raise TypeError(f'unexpected reply {type(paid).__name__}')
    except Exception as e:
        paid = None
        logger.warning(f"Pro entitlement could not be read ({type(e).__name__}) "
                       f"- treated as not Pro this cycle")

    out = {}
    for u in rows:
        try:
            uid = u['id']
            until = paid.get(paid_key(uid)) if paid is not None else None
            out[uid] = is_pro(u.get('role'), u.get('sub_active'), until, now)
        except Exception:
            continue
    return out


def strategy_allowed(strategy, pro):
    """May an account open positions with `strategy`? `pro` is the account's
    entry from pro_map() and must be the boolean True to pass a Pro-only
    strategy. A strategy that is not Pro-only is always allowed here: whether
    it exists at all is the strategy registry's question, not this one's."""
    if not isinstance(strategy, str):
        return False                 # not a strategy name at all
    if strategy not in PRO_STRATEGIES:
        return True
    return pro is True


# ── Live (real-money) access ────────────────────────────────────────
# The engine's copy of dashboard/accounts.py live_state(): an account may
# OPEN real-money positions only if it is an admin, has confirmed paid access
# that covers now while its subscription is live, or holds an admin-approved
# Live request. Written out here for the same reason as Pro (core cannot
# import the dashboard); a test pins the two equal.
#
# Only ever about OPENING. Revoking Live or a lapsed plan must never strand a
# position: the runtime keeps managing what is open, it just takes nothing new.
LIVE_APPROVED = 'APPROVED'


def live_key(user_id):
    return f'live:{int(user_id)}'


def is_live_allowed(role, sub_active, paid_until, live_status, now=None):
    if role == 'admin':
        return True
    until = _as_time(paid_until)
    now = now or datetime.now(timezone.utc)
    if until is not None and until > now and bool(sub_active):
        return True
    return live_status == LIVE_APPROVED


def live_map(db, users, now=None):
    """{user_id: may open real-money positions} with one read of the account
    store. Fails closed: if the store cannot be read only admins may.
    Never raises - this runs inside the engine cycle."""
    import json
    try:
        rows = [u for u in (users or []) if isinstance(u, dict) and u.get('id') is not None]
    except Exception:
        return {}
    store = None
    try:
        keys = []
        for u in rows:
            try:
                keys += [paid_key(u['id']), live_key(u['id'])]
            except (TypeError, ValueError):
                pass
        store = db.get_meta_many(keys) if keys else {}
        if not isinstance(store, dict):
            raise TypeError(f'unexpected reply {type(store).__name__}')
    except Exception as e:
        store = None
        logger.warning(f"Live access could not be read ({type(e).__name__}) "
                       f"- only admins may open real-money positions this cycle")
    out = {}
    for u in rows:
        try:
            uid = u['id']
            if store is None:
                out[uid] = u.get('role') == 'admin'
                continue
            status = None
            raw = store.get(live_key(uid))
            if raw:
                try:
                    status = (json.loads(raw) or {}).get('s')
                except (TypeError, ValueError, AttributeError):
                    status = None
            out[uid] = is_live_allowed(u.get('role'), u.get('sub_active'),
                                       store.get(paid_key(uid)), status, now)
        except Exception:
            continue
    return out
