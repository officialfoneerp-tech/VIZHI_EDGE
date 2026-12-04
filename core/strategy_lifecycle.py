"""Persistent strategy lifecycle and real-money entry eligibility.

The registry lives in the database's `meta` table under one key so it
survives restarts and is shared by every worker on that database. It is the
authority for whether a strategy may OPEN a new real-money position. It never
affects managing a position or resting order that already exists.

Fail-closed rules:
  * unreadable/invalid registry -> built-in conservative defaults;
  * a strategy missing from the registry -> PAPER_TEST, never live;
  * only APPROVED_FOR_LIVE allows new real-money entries;
  * every transition needs a reason and an explicit admin actor;
  * promoting to APPROVED_FOR_LIVE additionally needs `confirm` equal to the
    strategy name, so a stray click cannot promote it.
"""
import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

KEY = 'strategy_lifecycle_v1'

RESEARCH = 'RESEARCH'
VALIDATION = 'VALIDATION'
PAPER_TEST = 'PAPER_TEST'
REVIEW_REQUIRED = 'REVIEW_REQUIRED'
APPROVED_FOR_LIVE = 'APPROVED_FOR_LIVE'
SUSPENDED = 'SUSPENDED'
REJECTED = 'REJECTED'
LEGACY = 'LEGACY'

STATES = frozenset({RESEARCH, VALIDATION, PAPER_TEST, REVIEW_REQUIRED,
                   APPROVED_FOR_LIVE, SUSPENDED, REJECTED, LEGACY})

TRANSITIONS = {
    RESEARCH: {VALIDATION, REJECTED, SUSPENDED},
    VALIDATION: {PAPER_TEST, REVIEW_REQUIRED, REJECTED, SUSPENDED},
    PAPER_TEST: {REVIEW_REQUIRED, APPROVED_FOR_LIVE, REJECTED, SUSPENDED},
    REVIEW_REQUIRED: {PAPER_TEST, APPROVED_FOR_LIVE, REJECTED, SUSPENDED},
    APPROVED_FOR_LIVE: {REVIEW_REQUIRED, SUSPENDED, REJECTED},
    SUSPENDED: {REVIEW_REQUIRED, REJECTED, PAPER_TEST},
    REJECTED: {VALIDATION, RESEARCH},
    LEGACY: {REJECTED, SUSPENDED},
}

# Conservative release defaults. S&D V1/V2 are rejected on the evidence; the
# owner's existing runtime switches are left alone, but the engine will not
# OPEN real-money positions in these states. Existing positions still manage.
DEFAULTS = {
    'supply_demand': {
        'state': REJECTED,
        'version': 'v1-recovery-2026-12',
        'evidence': 'docs/recovery/STRATEGY_MATRIX.md',
        'reason': '20-pair and 5,000-bar replay negative after fees+funding',
    },
    'supply_demand_v2': {
        'state': REJECTED,
        'version': 'v2-recovery-2026-12',
        'evidence': 'docs/recovery/STRATEGY_MATRIX.md',
        'reason': 'negative overall; unstable across chronological halves',
    },
    'adaptive': {
        'state': PAPER_TEST,
        'version': 'adaptive-2026-12',
        'evidence': 'docs/recovery/STRATEGY_VALIDATION_MATRIX.md',
        'reason': 'positive replay, no completed forward record',
    },
    'gold_oil': {
        'state': PAPER_TEST,
        'version': 'gold-oil-2026-12',
        'evidence': 'docs/recovery/STRATEGY_MATRIX.md',
        'reason': 'short perp sample; paper_only in config',
    },
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def defaults():
    out = {}
    for name, row in DEFAULTS.items():
        out[name] = {**row, 'updated_at': None, 'updated_by': None,
                     'history': []}
    return out


def load(db):
    """(registry, error). Never raises; falls back to defaults on bad data."""
    try:
        raw = db.get_meta(KEY)
    except Exception as e:
        logger.warning(f'strategy lifecycle could not be read - defaults used: {e}')
        return defaults(), f'unreadable: {type(e).__name__}'
    if not raw:
        return defaults(), None
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError('not an object')
        # A partial registry is completed with conservative defaults rather
        # than leaving a strategy ungoverned.
        base = defaults()
        for name, row in data.items():
            if not isinstance(name, str) or not isinstance(row, dict):
                continue
            state = str(row.get('state') or '').upper()
            base[name] = {
                'state': state if state in STATES else PAPER_TEST,
                'version': row.get('version'),
                'evidence': row.get('evidence'),
                'reason': row.get('reason'),
                'updated_at': row.get('updated_at'),
                'updated_by': row.get('updated_by'),
                'history': list(row.get('history') or [])[-20:],
            }
        return base, None
    except Exception as e:
        logger.warning(f'strategy lifecycle invalid - defaults used: {e}')
        return defaults(), f'invalid: {type(e).__name__}'


def save(db, registry):
    try:
        db.set_meta(KEY, json.dumps(registry, sort_keys=True))
        return True
    except Exception as e:
        logger.error(f'strategy lifecycle could not be saved: {e}')
        return False


def state_of(registry, strategy):
    try:
        return (registry.get(strategy) or {}).get('state') or PAPER_TEST
    except Exception:
        return PAPER_TEST


def live_entries_allowed(registry, strategy):
    """Only APPROVED_FOR_LIVE. Missing/unknown -> False."""
    return state_of(registry, strategy) == APPROVED_FOR_LIVE


def transition(db, strategy, new_state, actor, reason, evidence=None,
               confirm=None):
    """Move one strategy to `new_state`; returns (ok, registry, message).

    Promotion to APPROVED_FOR_LIVE requires actor role admin, a non-empty
    reason, and confirm == strategy. No other transition can promote.
    """
    new_state = str(new_state or '').upper()
    if new_state not in STATES:
        return False, None, f'unknown state {new_state!r}'
    if not actor or actor.get('role') != 'admin':
        return False, None, 'admin role required'
    reason = str(reason or '').strip()
    if not reason:
        return False, None, 'a reason is required'
    if new_state == APPROVED_FOR_LIVE and str(confirm or '') != strategy:
        return False, None, 'promotion requires confirm == strategy name'
    registry, err = load(db)
    if err:
        return False, registry, f'registry unavailable ({err})'
    old = state_of(registry, strategy)
    if strategy not in registry:
        registry[strategy] = {**DEFAULTS.get(strategy, {}), 'state': PAPER_TEST,
                              'updated_at': None, 'updated_by': None,
                              'history': []}
        old = PAPER_TEST
    allowed = TRANSITIONS.get(old, set())
    if new_state not in allowed:
        return False, registry, f'illegal transition {old} -> {new_state}'
    entry = {'at': _now(), 'from': old, 'to': new_state,
             'by': actor.get('email') or actor.get('id'),
             'reason': reason, 'evidence': evidence}
    row = registry[strategy]
    row.update({'state': new_state, 'reason': reason,
                'evidence': evidence or row.get('evidence'),
                'updated_at': entry['at'],
                'updated_by': entry['by']})
    row['history'] = (list(row.get('history') or []) + [entry])[-20:]
    if not save(db, registry):
        return False, registry, 'registry could not be saved'
    logger.warning(f"[lifecycle] {strategy} {old} -> {new_state} by "
                   f"{entry['by']}: {reason}")
    return True, registry, f'{old} -> {new_state}'
