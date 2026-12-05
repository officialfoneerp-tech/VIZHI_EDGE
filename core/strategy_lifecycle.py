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
import hashlib
import json
import logging
import os
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

KEY = 'strategy_lifecycle_v1'

# A promotion to real money is not a click: it needs a version-bound evidence
# pack and every mandatory gate explicitly completed. The gates are about the
# strategy, not the software release.
MANDATORY_GATES = ('backtest_positive', 'costs_and_funding', 'doubled_costs',
                   'walk_forward', 'holdout', 'forward_record', 'risk_limits',
                   'security')
OWNER_META_KEY = 'owner_user_id'
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARTIFACT_ROOT = REPO_ROOT
_SHARED_EXECUTION = (
    'main.py', 'core/supply_demand.py', 'core/order_constraints.py',
    'core/execution_settlement.py', 'core/exchange_handler.py', 'core/gateio_handler.py',
    'core/user_runtime.py', 'database/db_handler.py', 'database/models.py',
    'core/strategy_lifecycle.py', 'core/strategy_access.py', 'core/indicators.py',
    'core/exchange_rules.py', 'core/pair_manager.py',
)
SOURCE_FILES = {
    'supply_demand': _SHARED_EXECUTION,
    'supply_demand_v2': (*_SHARED_EXECUTION, 'core/supply_demand_v2.py'),
    'adaptive': (*_SHARED_EXECUTION, 'core/adaptive_strategy.py'),
    'gold_oil': (*_SHARED_EXECUTION, 'core/gold_oil.py'),
}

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


def _parse(raw):
    """(registry, error) from stored text. Shared by load() and transition()."""
    if not raw:
        return defaults(), None
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError('not an object')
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
                'code_sha256': row.get('code_sha256'),
                'config_sha256': row.get('config_sha256'),
                'history': list(row.get('history') or [])[-20:],
            }
        return base, None
    except Exception as e:
        logger.warning(f'strategy lifecycle invalid - defaults used: {e}')
        return defaults(), f'invalid: {type(e).__name__}'


def load(db):
    """(registry, error). Never raises; falls back to defaults on bad data."""
    try:
        raw = db.get_meta(KEY)
    except Exception as e:
        logger.warning(f'strategy lifecycle could not be read - defaults used: {e}')
        return defaults(), f'unreadable: {type(e).__name__}'
    # A partial registry is completed with conservative defaults rather than
    # leaving a strategy ungoverned.
    return _parse(raw)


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


def live_entries_allowed(registry, strategy, verify_code=False, active_fingerprints=None,
                         profile_fingerprint=None):
    """Only APPROVED_FOR_LIVE. Missing/unknown -> False.

    `verify_code=True` additionally invalidates an approval whose stored code
    or config fingerprint differs from what is running now. The engine and
    status use this form, so editing a strategy or its configuration after
    approval immediately holds new real-money entries until the owner re-approves.
    """
    if state_of(registry, strategy) != APPROVED_FOR_LIVE:
        return False
    if not verify_code:
        return True
    row = (registry.get(strategy) or {}) if isinstance(registry, dict) else {}
    saved_code, saved_config = row.get('code_sha256'), row.get('config_sha256')
    if not saved_code or not saved_config:
        return False
    if active_fingerprints is not None:
        profiles = (row.get('evidence') or {}).get('runtime_profiles_sha256') or []
        return ((saved_code, saved_config) == active_fingerprints and
                bool(profile_fingerprint) and profile_fingerprint in profiles)
    return (saved_code, saved_config) == (code_fingerprint(strategy), config_fingerprint())


def _normalise_evidence(evidence):
    """(dict|None, error). API may send a JSON object or a JSON string."""
    if evidence is None:
        return None, 'version-bound validation evidence is required'
    if isinstance(evidence, str):
        try:
            evidence = json.loads(evidence)
        except Exception:
            return None, 'evidence must be a JSON object or JSON string'
    if not isinstance(evidence, dict):
        return None, 'evidence must be an object'
    return evidence, None


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def code_fingerprint(strategy):
    """SHA-256 over the live source files that implement one strategy."""
    h = hashlib.sha256()
    files = SOURCE_FILES.get(strategy)
    if not files:
        return None
    for rel in files:
        path = os.path.join(REPO_ROOT, rel)
        h.update(rel.encode())
        h.update(_sha256_file(path).encode())
    return h.hexdigest()


def config_fingerprint(config=None):
    """SHA-256 of the effective strategy configuration, comments excluded."""
    try:
        from core.config_writer import ConfigWriter
        cfg = (ConfigWriter().load_config() or {}) if config is None else config
        blob = json.dumps(cfg, sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()
    except Exception as e:
        logger.warning(f'config fingerprint unavailable: {e}')
        return None


def runtime_profile_fingerprint(config, settings, strategy):
    """Fingerprint effective execution controls without credential material."""
    profile = {
        'strategy': strategy,
        'exchange': config.get('exchange'),
        'dry_run': config.get('dry_run'),
        'market_type': config.get('market_type'),
        'risk': config.get('risk') or {},
        'timeframe': config.get('timeframe'),
        'htf_timeframe': config.get('htf_timeframe'),
        'pairs': settings.get('pairs'),
        'pairs_json': settings.get('pairs_json'),
    }
    return hashlib.sha256(json.dumps(profile, sort_keys=True, default=str).encode()).hexdigest()


def _artifact_hashes(artifacts):
    """(mapping|None, error). Every artifact must exist and match its hash."""
    if not isinstance(artifacts, list) or not artifacts:
        return None, 'evidence.artifacts must be a non-empty list'
    out = {}
    root = os.path.abspath(ARTIFACT_ROOT)
    for item in artifacts:
        if not isinstance(item, dict):
            return None, 'each artifact must be an object'
        rel, digest = item.get('path'), item.get('sha256')
        if not rel or not digest:
            return None, 'each artifact needs path and sha256'
        rel = str(rel).replace('\\', '/')
        if rel.startswith('/') or '..' in rel.split('/'):
            return None, f'artifact path must be relative: {rel}'
        path = os.path.abspath(os.path.join(root, rel))
        if not path.startswith(root + os.sep):
            return None, f'artifact escapes the repository: {rel}'
        if not os.path.isfile(path):
            return None, f'artifact missing: {rel}'
        actual = _sha256_file(path)
        if actual != str(digest):
            return None, f'artifact hash mismatch: {rel}'
        out[rel] = actual
    return out, None


def _check_promotion_evidence(strategy, row, evidence):
    """(dict|None, error). Version-bound, artifact-backed, all gates PASS."""
    evidence, err = _normalise_evidence(evidence)
    if err:
        return None, err
    if str(evidence.get('strategy') or '') != strategy:
        return None, 'evidence.strategy must name this strategy'
    row_version = row.get('version')
    if not row_version:
        return None, 'registry has no version to bind evidence to'
    if str(evidence.get('version') or '') != str(row_version):
        return None, f"evidence.version must equal registry version {row_version}"
    actual_code = code_fingerprint(strategy)
    if not actual_code or str(evidence.get('code_sha256') or '') != actual_code:
        return None, 'evidence.code_sha256 does not match the live strategy source'
    actual_config = config_fingerprint()
    if not actual_config or str(evidence.get('config_sha256') or '') != actual_config:
        return None, 'evidence.config_sha256 does not match the live configuration'
    profiles = evidence.get('runtime_profiles_sha256', [])
    if not isinstance(profiles, list) or any(
            not isinstance(digest, str) or len(digest) != 64
            or any(c not in '0123456789abcdef' for c in digest) for digest in profiles):
        return None, 'evidence runtime profiles must be SHA-256 digests'
    artifacts, err = _artifact_hashes(evidence.get('artifacts'))
    if err:
        return None, err
    gates = evidence.get('gates')
    if not isinstance(gates, dict):
        return None, 'evidence.gates must be an object'
    missing = [g for g in MANDATORY_GATES if g not in gates]
    if missing:
        return None, 'mandatory gates not completed: ' + ', '.join(missing)
    for gate in MANDATORY_GATES:
        value = gates.get(gate)
        if isinstance(value, str):
            value = {'status': value}
        if not isinstance(value, dict) or value.get('status') != 'PASS':
            return None, f'mandatory gate {gate} did not pass'
        art = str(value.get('artifact') or '')
        if art not in artifacts:
            return None, f'mandatory gate {gate} has no verified artifact'
    return evidence, None


def _owner_id(db):
    try:
        raw = db.get_meta(OWNER_META_KEY)
        return int(raw) if raw not in (None, '') else None
    except Exception:
        return None


def _persist_transition(db, strategy, new_state, actor, reason, evidence):
    """CAS loop: reload the raw registry, build the transition, write only if
    nobody else changed it first. Five attempts, then fail closed."""
    for _attempt in range(5):
        raw = db.get_meta(KEY)
        registry, err = _parse(raw)
        if err:
            return False, registry, f'registry unavailable ({err})'
        old = state_of(registry, strategy)
        if strategy not in registry:
            registry[strategy] = {**DEFAULTS.get(strategy, {}),
                                  'state': PAPER_TEST, 'updated_at': None,
                                  'updated_by': None, 'history': []}
            old = PAPER_TEST
        if new_state not in TRANSITIONS.get(old, set()):
            return False, registry, f'illegal transition {old} -> {new_state}'
        if new_state == APPROVED_FOR_LIVE:
            check, err = _check_promotion_evidence(strategy, registry[strategy],
                                                   evidence)
            if err:
                return False, registry, err
            evidence = check
        entry = {'at': _now(), 'from': old, 'to': new_state,
                 'by': actor.get('email') or actor.get('id'),
                 'reason': reason, 'evidence': evidence}
        row = registry[strategy]
        row.update({'state': new_state, 'reason': reason,
                    'evidence': evidence or row.get('evidence'),
                    'updated_at': entry['at'],
                    'updated_by': entry['by']})
        if new_state == APPROVED_FOR_LIVE and isinstance(evidence, dict):
            row['code_sha256'] = evidence.get('code_sha256')
            row['config_sha256'] = evidence.get('config_sha256')
        row['history'] = (list(row.get('history') or []) + [entry])[-20:]
        new_raw = json.dumps(registry, sort_keys=True)
        try:
            written = db.compare_and_set_meta(KEY, raw, new_raw)
        except Exception as exc:
            logger.error('strategy lifecycle write failed: %s', type(exc).__name__)
            return False, load(db)[0], 'strategy lifecycle storage write failed'
        if written:
            logger.warning(f"[lifecycle] {strategy} {old} -> {new_state} by "
                           f"{entry['by']}: {reason}")
            return True, registry, f'{old} -> {new_state}'
        # Another writer won. Re-read and retry; never blindly overwrite.
    return False, registry, 'concurrent update detected; retry the transition'


def transition(db, strategy, new_state, actor, reason, evidence=None,
               confirm=None, owner_id=None):
    """Move one strategy to `new_state`; returns (ok, registry, message).

    Promotion to APPROVED_FOR_LIVE requires:
      * admin actor whose id is the platform owner;
      * a non-empty reason and confirm == strategy name;
      * version-bound evidence with every mandatory gate true.
    Writes use compare-and-set, so concurrent transitions cannot overwrite
    each other. Missing/invalid registry fails closed.
    """
    new_state = str(new_state or '').upper()
    if new_state not in STATES:
        return False, None, f'unknown state {new_state!r}'
    if not actor or actor.get('role') != 'admin':
        return False, None, 'admin role required'
    reason = str(reason or '').strip()
    if not reason:
        return False, None, 'a reason is required'
    if new_state == APPROVED_FOR_LIVE:
        owner = owner_id if owner_id is not None else _owner_id(db)
        if owner is None:
            return False, None, 'owner authorization unavailable'
        try:
            if int(actor.get('id')) != int(owner):
                return False, None, 'explicit owner authorization required'
        except (TypeError, ValueError):
            return False, None, 'owner authorization unavailable'
        if str(confirm or '') != strategy:
            return False, None, 'promotion requires confirm == strategy name'
        registry, err = _parse(db.get_meta(KEY))
        if err:
            return False, registry, f'registry unavailable ({err})'
        row = registry.get(strategy) or {}
        _evidence, err = _check_promotion_evidence(strategy, row, evidence)
        if err:
            return False, registry, err
        evidence = _evidence
    return _persist_transition(db, strategy, new_state, actor, reason, evidence)
