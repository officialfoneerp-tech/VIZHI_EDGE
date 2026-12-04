"""Versioned risk profiles shared by research, paper-forward and deployment.

A profile is an explicit, named risk budget. Research tools must not silently
invent 2 % defaults while production runs 3 %, and paper-forward must label the
budget it actually used. This module is the single mapping from a profile name
to the portfolio arguments used by ``portfolio_sim`` and the paper engine.

Profiles are immutable data: changing a shipped profile requires a new name
(``*_v2``). ``production`` is derived from the live ``config.yaml`` so a
production change is visible instead of being shadowed by a hard-coded default.

This module never writes config and never places an order.
"""
from __future__ import annotations

import math
from copy import deepcopy

PROFILE_SCHEMA_VERSION = 1


class RiskConfigError(ValueError):
    """The live risk configuration is missing or unusable.

    Raised instead of substituting a research default. A caller that asked for
    the production budget must get the production budget or an error: silently
    running 2 % while reporting "production" is how an earlier reporting bug
    hid a real 3 % result.
    """

# Research baselines are frozen at the values used when the evidence was
# produced. They are deliberately separate from the production config.
PROFILES = {
    'adaptive_baseline_v1': {
        'version': 1,
        'strategy': 'adaptive',
        'label': 'Adaptive research baseline (2026-12 study)',
        'risk_percent': 2.0,
        'max_open': 5,
        'max_total_stop_risk_pct': 10.0,
        'max_drawdown_percent': 15.0,
        'daily_loss_limit_percent': 10.0,
        'same_side': None,
        'source': 'docs/recovery/ADAPTIVE_EXTENDED_VALIDATION.md',
    },
    'adaptive_conservative_v1': {
        'version': 1,
        'strategy': 'adaptive',
        'label': 'Adaptive conservative candidate (paper only)',
        'risk_percent': 0.5,
        'max_open': 3,
        'max_total_stop_risk_pct': 10.0,
        'max_drawdown_percent': 15.0,
        'daily_loss_limit_percent': 10.0,
        'same_side': None,
        'source': 'docs/recovery/ADAPTIVE_ROOT_CAUSE.md (post-observation, not promoted)',
    },
    'supply_demand_baseline_v1': {
        'version': 1,
        'strategy': 'supply_demand',
        'label': 'S&D V1 production-shaped research baseline',
        'risk_percent': 2.0,
        'max_open': 5,
        'max_total_stop_risk_pct': 10.0,
        'max_drawdown_percent': 15.0,
        'daily_loss_limit_percent': 10.0,
        'same_side': None,
        'source': 'docs/recovery/BACKTEST_RESULTS.md',
    },
}


# Keys the live engine cannot run without. There is deliberately no default:
# a missing budget is an operator error, not something to guess.
# The three portfolio limits are required too: substituting 10 %%/15 %% here is
# exactly the silent fallback this module exists to prevent.
REQUIRED_RISK_KEYS = ('risk_per_trade_percent', 'max_open_trades',
                      'max_total_stop_risk_pct', 'max_drawdown_percent',
                      'daily_loss_limit_percent')

# Keys that, when present, must be usable.
OPTIONAL_RISK_KEYS = ('max_same_side_positions',)
MISSING = object()


def _number(r, key, default):
    """Read a numeric risk key, refusing junk instead of coercing it."""
    raw = r.get(key, MISSING)
    if raw is MISSING:
        return default
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise RiskConfigError(f'risk.{key} must be a number, got {raw!r}')
    if not math.isfinite(float(raw)):
        raise RiskConfigError(f'risk.{key} is not finite ({raw!r})')
    return float(raw)


def production_profile(config):
    """The live risk budget, read from the loaded ``config.yaml``.

    Fails closed: a missing/invalid config or risk section raises
    ``RiskConfigError``. Nothing falls back to a research default, so a caller
    can never label a 2 % run as production.
    """
    if not isinstance(config, dict) or not config:
        raise RiskConfigError('production risk profile needs the loaded config')
    r = config.get('risk')
    if not isinstance(r, dict) or not r:
        raise RiskConfigError('config has no usable risk section')
    missing = [k for k in REQUIRED_RISK_KEYS if r.get(k) is None]
    if missing:
        raise RiskConfigError('missing required risk keys: ' + ', '.join(missing))
    same_side = r.get('max_same_side_positions')
    if same_side is not None:
        if isinstance(same_side, bool) or not isinstance(same_side, (int, float)):
            raise RiskConfigError(
                f'risk.max_same_side_positions must be a number or null, got {same_side!r}')
        same_side = int(same_side)
    profile = {
        'version': PROFILE_SCHEMA_VERSION,
        'strategy': 'production',
        'label': 'Production config risk budget',
        'risk_percent': _number(r, 'risk_per_trade_percent', None),
        'max_open': int(_number(r, 'max_open_trades', None)),
        'max_total_stop_risk_pct': _number(r, 'max_total_stop_risk_pct', None),
        'max_drawdown_percent': _number(r, 'max_drawdown_percent', None),
        'daily_loss_limit_percent': _number(r, 'daily_loss_limit_percent', None),
        'same_side': same_side,
        'source': 'config.yaml risk section',
    }
    validate_profile(profile)
    return profile


def get_profile(name, config=None):
    """Return a defensive copy of a named profile.

    ``production`` is special-cased to the current config. Unknown names fail
    closed instead of falling back to a guessed budget.
    """
    if name == 'production':
        p = production_profile(config)
        p['name'] = 'production'
        return p
    try:
        p = deepcopy(PROFILES[name])
    except KeyError as exc:
        raise KeyError(f'unknown risk profile {name!r}') from exc
    p['name'] = name
    return p


def portfolio_kwargs(name, config=None, **overrides):
    """Keyword arguments accepted by ``tools.portfolio_sim.simulate``.

    ``production`` requires ``config``: it resolves through
    ``production_profile`` and therefore fails closed rather than using a
    research default.
    """
    p = get_profile(name, config)
    out = {
        'risk_pct': p['risk_percent'],
        'max_open': p['max_open'],
        'max_total_stop_risk_pct': p['max_total_stop_risk_pct'],
        'max_drawdown_percent': p['max_drawdown_percent'],
        'daily_loss_limit_percent': p['daily_loss_limit_percent'],
        'same_side': p['same_side'],
    }
    out.update(overrides)
    return out


def validate_profile(p):
    """Raise ``ValueError`` for internally impossible budgets.

    The two guard limits follow the live engine's own convention: ``0`` means
    "this brake is off", so it is allowed, but a negative or non-finite value
    is not. ``risk_percent`` and ``max_open`` must be genuinely usable - a book
    cannot risk nothing.
    """
    for key in ('risk_percent',):
        v = float(p[key])
        if not math.isfinite(v) or v <= 0:
            raise ValueError(f'{key} must be positive and finite')
    for key in ('max_total_stop_risk_pct', 'max_drawdown_percent',
                'daily_loss_limit_percent'):
        v = float(p[key])
        if not math.isfinite(v) or v < 0:
            raise ValueError(f'{key} must be >= 0 (0 = brake off)')
    if int(p['max_open']) < 1:
        raise ValueError('max_open must be at least 1')
    return True


def risk_limits(profile):
    """The two entry brakes as plain numbers, for the paper/runtime guards."""
    return {
        'max_drawdown_percent': float(profile['max_drawdown_percent']),
        'daily_loss_limit_percent': float(profile['daily_loss_limit_percent']),
    }
