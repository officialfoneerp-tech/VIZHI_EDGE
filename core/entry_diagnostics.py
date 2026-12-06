"""No-trade diagnostics: which stage stopped a trade, and how often.

The owner observed roughly five days with no trades on Adaptive. There are two
very different explanations, and they need different fixes:

  SIGNAL STARVATION    the strategy found no setup at all, so nothing was ever
                       sent. The market offered none; no gate to open.

  EXECUTION REJECTION  setups WERE found and something refused them: an entry
                       gate, sizing, margin, the cooldown, the lifecycle, or
                       the exchange itself.

Guessing between the two is how a healthy strategy gets "fixed" by weakening a
safety gate it was not fighting. This module records the stage that held new
entries — the only stage the engine knows about and that is not already on
disk — and reads the rest back from `signal_events` and `trades`, which the
strategies already write.

It never opens a trade and never relaxes a gate. It says why one held.
"""
import json
import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

# Gate → the sentence an owner needs. Codes are stable; the text is not.
STAGES = {
    'strategy_inactive': 'the account is not running this strategy',
    'paused': 'the bot is paused',
    'account_cannot_enter': 'the account is not permitted to enter (plan, '
                            'connection or bot state)',
    'preflight_incomplete': 'startup reconciliation has not completed',
    'safe_mode': 'SAFE mode (an unexplained position or order)',
    'pro_required': 'the strategy is Pro-only and this account is not Pro',
    'live_opt_in': 'real-money trading is not switched on for this strategy',
    'strategy_unsaved': 'a real-money account has no saved strategy',
    'lifecycle': 'the strategy lifecycle does not approve real-money entries',
    'foreign_owner': 'another strategy already holds this pair',
    'no_market_data': 'no usable candles for the pairs this cycle',
    'market_filter': 'the Adaptive market filter blocked new entries',
    'risk_drawdown': 'the peak-drawdown hold is active',
    'risk_daily_loss': 'the daily loss limit is reached',
}

# What the verdict can say.
TRADING = 'TRADING'
BLOCKED = 'BLOCKED_BY_GATE'
STARVATION = 'SIGNAL_STARVATION'
REJECTION = 'EXECUTION_REJECTION'
UNKNOWN = 'UNVERIFIED'

MAX_DAYS = 7          # per-day buckets kept in the counter
MAX_REASONS = 40      # distinct reason strings kept per day


def _key(user_id, strategy):
    return f'entry_diag:{int(user_id)}:{strategy}'[:64]


def _now(now=None):
    return now or datetime.now(timezone.utc)


def _day(now):
    return _now(now).date().isoformat()


def record_block(db, user_id, strategy, reason, now=None):
    """Count one cycle in which this account's strategy could not enter, and
    why. Never raises: diagnostics must not be able to stop a cycle."""
    reason = str(reason or 'unknown')[:64]
    try:
        key = _key(user_id, strategy)
        raw = db.get_meta(key)
        data = {}
        if raw:
            try:
                data = json.loads(raw) or {}
            except (ValueError, TypeError):
                data = {}
        days = data.get('days') if isinstance(data.get('days'), dict) else {}
        day = _day(now)
        bucket = days.get(day) if isinstance(days.get(day), dict) else {}
        bucket[reason] = int(bucket.get(reason, 0)) + 1
        if len(bucket) > MAX_REASONS:
            bucket = dict(sorted(bucket.items(), key=lambda kv: -kv[1])[:MAX_REASONS])
        days[day] = bucket
        for old in sorted(days)[:-MAX_DAYS]:
            days.pop(old, None)
        data = {'days': days,
                'last': {'reason': reason,
                         'at': _now(now).isoformat(timespec='seconds')},
                'total': int(data.get('total', 0)) + 1}
        db.set_meta(key, json.dumps(data, sort_keys=True))
    except Exception as e:                     # pragma: no cover - defensive
        logger.debug(f'[user {user_id}] entry diagnostics write failed ({type(e).__name__})')


def _read_blocks(db, user_id, strategy, hours=48, now=None):
    """({reason: count}, error). A failed metadata read is not "no blocks"."""
    try:
        raw = db.get_meta(_key(user_id, strategy))
        data = json.loads(raw) if raw else {}
    except Exception as e:
        return {}, f'entry_blocks: {type(e).__name__}'
    days = (data or {}).get('days')
    if not isinstance(days, dict):
        return {}, None
    cutoff = (_now(now) - timedelta(hours=hours)).date().isoformat()
    out = {}
    for day, bucket in days.items():
        if not day or day < cutoff or not isinstance(bucket, dict):
            continue
        for reason, n in bucket.items():
            out[reason] = out.get(reason, 0) + int(n)
    return out, None


def read_blocks(db, user_id, strategy, hours=48, now=None):
    """{reason: count} for the window, newest buckets first. Never raises."""
    return _read_blocks(db, user_id, strategy, hours=hours, now=now)[0]


def _signals(db, user_id, strategy, hours, now=None):
    """(detected, accepted, rejected, {reason: n}, error) from signal_events.

    `error` is not None when the read failed. A failed read is NOT zero
    signals: reporting it as zero is what turns a database fault into a false
    SIGNAL_STARVATION verdict.
    """
    from sqlalchemy import func
    from database.models import SignalEvent

    since = _now(now) - timedelta(hours=hours)
    try:
        session = db.get_session()
        q = session.query(SignalEvent).filter(
            SignalEvent.user_id == int(user_id),
            SignalEvent.strategy == strategy,
            SignalEvent.timestamp >= since)
        rows = q.all()
        # A signal was SEEN whatever became of it: an accepted or refused
        # setup is evidence the strategy was not starved.
        detected = len(rows)
        accepted = sum(1 for r in rows if r.signal_status == 'ACCEPTED')
        rejected = sum(1 for r in rows if r.signal_status == 'REJECTED')
        reasons = {}
        for r in rows:
            if r.signal_status == 'REJECTED' and r.rejection_reason:
                reasons[r.rejection_reason] = reasons.get(r.rejection_reason, 0) + 1
        return detected, accepted, rejected, reasons, None
    except Exception as e:
        logger.debug(f'[user {user_id}] signal read failed ({type(e).__name__})')
        return None, None, None, None, f'signal_events: {type(e).__name__}'
    finally:
        try:
            db.Session.remove()
        except Exception:
            pass


def _entries(db, user_id, strategy, hours, now=None):
    """(count, error). A failed read returns (None, reason), never 0."""
    from database.models import Trade

    since = _now(now) - timedelta(hours=hours)
    try:
        session = db.get_session()
        return ((session.query(Trade)
                 .filter(Trade.user_id == int(user_id),
                         Trade.strategy == strategy,
                         Trade.entry_time >= since)
                 .count()), None)
    except Exception as e:
        return None, f'trades: {type(e).__name__}'
    finally:
        try:
            db.Session.remove()
        except Exception:
            pass


def classify(blocks, detected, accepted, rejected, opened, read_errors=None):
    """The honest one-word answer.

    A failed database read is UNVERIFIED, not starvation. Order matters: a gate
    that held every cycle explains the silence before starvation does, and a
    signal that was seen and refused is never called starvation.
    """
    if read_errors:
        return UNKNOWN
    if detected is None or accepted is None or rejected is None or opened is None:
        return UNKNOWN
    gate_cycles = sum(blocks.values()) if blocks else 0
    if gate_cycles and not detected and not opened:
        return BLOCKED
    if not detected and not opened and not gate_cycles:
        return STARVATION
    if detected and not accepted and not opened:
        return REJECTION
    if accepted and not opened:
        return REJECTION
    if opened:
        return TRADING
    return UNKNOWN


def _stage_counts(db, user_id, strategy):
    """(counts, error) for the strategy's own per-stage counters."""
    if strategy != 'adaptive' and not str(strategy).startswith('adaptive_'):
        return {}, None
    try:
        raw = (db.get_meta(f'adaptive_stages:{int(user_id)}:{strategy}')
               or db.get_meta(f'adaptive_stages:{int(user_id)}'))
        return (json.loads(raw) if raw else {}), None
    except Exception as e:
        return {}, f'adaptive_stages: {type(e).__name__}'


def diagnose(db, user_id, strategy, hours=48, now=None):
    """Everything known about why this account's strategy did or did not
    trade in the window. Paper and live rows are counted together here and
    separated in the report: the question is about the pipeline, and both
    books run through it."""
    blocks, block_error = _read_blocks(db, user_id, strategy, hours=hours, now=now)
    detected, accepted, rejected, reasons, sig_error = _signals(
        db, user_id, strategy, hours=hours, now=now)
    opened, entry_error = _entries(db, user_id, strategy, hours=hours, now=now)
    stage_counts, stage_error = _stage_counts(db, user_id, strategy)
    read_errors = [e for e in (block_error, sig_error, entry_error, stage_error) if e]
    verdict = classify(blocks, detected, accepted, rejected, opened,
                       read_errors=read_errors)
    return {
        'user_id': int(user_id),
        'strategy': strategy,
        'hours': hours,
        'verdict': verdict,
        'verdict_text': {
            TRADING: 'trades were opened in this window',
            BLOCKED: 'a gate held new entries every time; this is not signal starvation',
            STARVATION: 'no setup was detected at all - the market offered none',
            REJECTION: 'setups were detected and refused downstream; read the reasons',
            UNKNOWN: ('not enough evidence either way yet' if not read_errors
                      else 'a database read failed, so no verdict is possible'),
        }[verdict],
        'gate_cycles': sum(blocks.values()) if blocks else 0,
        'gate_reasons': dict(sorted(blocks.items(), key=lambda kv: -kv[1])),
        'signals': {'detected': detected, 'accepted': accepted, 'rejected': rejected,
                    'rejection_reasons': dict(sorted(reasons.items(), key=lambda kv: -kv[1])) if reasons else {}},
        'entries_opened': opened,
        'data_complete': not read_errors,
        'read_errors': read_errors,
        'stage_counts': stage_counts,
    }
