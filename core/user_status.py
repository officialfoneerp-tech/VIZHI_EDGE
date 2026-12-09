"""Per-customer runtime status (V7).

The engine has one heartbeat for the whole process. Operators also need, per
customer: freshness, how many markets were actually evaluated, which strategy
ran, why entries were refused and whether a Start/Stop actually takes effect.

`publish()` writes one JSON document to `bot_state` (`user_status:<uid>`) at the
end of every cycle, plus `user_heartbeat:<uid>`. It is deliberately cheap and
must never raise into the trading loop.

`verify_start_stop()` is the independent check: if the account is disabled, no
new position may exist with an entry time after the settings were last updated.
It reads, it never writes.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

STATUS_KEY = 'user_status:{}'
HEARTBEAT_KEY = 'user_heartbeat:{}'


def _iso(dt):
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace('Z', '+00:00'))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def status_for(settings, *, open_trades=0, can_enter=True, evaluated=None,
               downloaded=None, available=None, rejections=None,
               stage_counts=None, instruments=None, financials=None):
    """Pure status document; no DB and no clock beyond the caller's."""
    s = settings or {}
    strategy = s.get('strategy_mode') or None
    paper = bool(s.get('paper_mode'))
    if not s.get('bot_enabled'):
        state = 'STOPPED'
    elif s.get('health_status') == 'SAFE':
        state = 'BLOCKED_SAFE'
    elif not can_enter:
        state = 'BLOCKED_RISK'
    elif open_trades:
        state = 'PAPER_RUNNING' if paper else 'RUNNING'
    else:
        state = 'WAITING_SIGNAL'
    return {
        'state': state,
        'strategy': strategy,
        'paper': paper,
        'entries_allowed': bool(s.get('bot_enabled') and can_enter
                                and s.get('health_status') != 'SAFE'),
        'open_trades': int(open_trades or 0),
        'evaluated_markets': None if evaluated is None else int(evaluated),
        'downloaded_markets': None if downloaded is None else int(downloaded),
        'available_markets': None if available is None else int(available),
        'rejections': rejections or {},
        'stage_counts': stage_counts or {},
        # V14 (audit M3/M4): what the venue actually lists for this strategy
        # and what the book is worth. Both are reports, never behaviour.
        'instruments': instruments or [],
        'financials': financials,
        'heartbeat': datetime.now(timezone.utc).isoformat(),
    }


def publish(db, user_id, settings, *, open_trades=0, can_enter=True,
            evaluated=None, downloaded=None, available=None, rejections=None,
            stage_counts=None, instruments=None, financials=None):
    """Persist the per-user status. Returns the document (or {} on failure)."""
    try:
        doc = status_for(settings, open_trades=open_trades, can_enter=can_enter,
                         evaluated=evaluated, downloaded=downloaded,
                         available=available, rejections=rejections,
                         stage_counts=stage_counts, instruments=instruments,
                         financials=financials)
        db.set_meta(STATUS_KEY.format(user_id), json.dumps(doc, default=str))
        db.set_meta(HEARTBEAT_KEY.format(user_id), doc['heartbeat'])
        return doc
    except Exception as e:                       # never break the trading loop
        logger.warning(f'[user {user_id}] status publication failed: '
                       f'{type(e).__name__}: {e}')
        return {}


def read(db, user_id):
    try:
        raw = db.get_meta(STATUS_KEY.format(user_id))
        return json.loads(raw) if raw else None
    except Exception:
        return None


def age_seconds(doc, now=None):
    if not doc or not doc.get('heartbeat'):
        return None
    try:
        hb = datetime.fromisoformat(str(doc['heartbeat']).replace('Z', '+00:00'))
        now = now or datetime.now(timezone.utc)
        return max(0.0, (now - hb).total_seconds())
    except Exception:
        return None


def verify_start_stop(db, user_id, stale_after_s=180):
    """Independent read-only audit of one account's start/stop state.

    A disabled account must have no position opened after its settings were
    last changed; an enabled account must have a heartbeat no older than
    `stale_after_s`. Returns a dict with `ok`/`problems`, never raises.
    """
    out = {'user_id': user_id, 'ok': True, 'problems': [], 'evidence': {}}
    try:
        s = db.get_user_settings(user_id) or {}
        doc = read(db, user_id)
        out['evidence']['bot_enabled'] = bool(s.get('bot_enabled'))
        out['evidence']['settings_updated_at'] = _iso(s.get('updated_at'))
        out['evidence']['status'] = (doc or {}).get('state')
        age = age_seconds(doc)
        out['evidence']['heartbeat_age_s'] = None if age is None else round(age, 1)
        if s.get('bot_enabled'):
            if doc is None:
                out['problems'].append('enabled account has no published status')
            elif age is not None and age > stale_after_s:
                out['problems'].append(
                    f'status is stale ({age:.0f}s > {stale_after_s}s)')
        else:
            cutoff = s.get('updated_at')
            session = db.get_session()
            try:
                from database.models import Trade
                q = session.query(Trade).filter(Trade.user_id == user_id,
                                                Trade.status == 'OPEN')
                if cutoff is not None:
                    q = q.filter(Trade.entry_time >= cutoff)
                rows = q.all()
                out['evidence']['open_after_disable'] = len(rows)
                if rows:
                    out['problems'].append(
                        f'{len(rows)} position(s) opened after the account was disabled')
            finally:
                db.Session.remove()
    except Exception as e:
        out['problems'].append(f'{type(e).__name__}: {e}')
    out['ok'] = not out['problems']
    return out
