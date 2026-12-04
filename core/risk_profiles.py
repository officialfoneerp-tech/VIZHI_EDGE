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

from copy import deepcopy

PROFILE_SCHEMA_VERSION = 1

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


def production_profile(config):
    """The live risk budget, read from the loaded ``config.yaml``."""
    r = (config or {}).get('risk') or {}
    return {
        'version': PROFILE_SCHEMA_VERSION,
        'strategy': 'production',
        'label': 'Production config risk budget',
        'risk_percent': float(r.get('risk_per_trade_percent', 2.0)),
        'max_open': int(r.get('max_open_trades', 5)),
        'max_total_stop_risk_pct': float(r.get('max_total_stop_risk_pct', 10.0)),
        'max_drawdown_percent': float(r.get('max_drawdown_percent', 15.0)),
        'daily_loss_limit_percent': float(r.get('daily_loss_limit_percent', 10.0)),
        'same_side': r.get('max_same_side_positions'),
        'source': 'config.yaml risk section',
    }


def get_profile(name, config=None):
    """Return a defensive copy of a named profile.

    ``production`` is special-cased to the current config. Unknown names fail
    closed instead of falling back to a guessed budget.
    """
    if name == 'production':
        return production_profile(config)
    try:
        return deepcopy(PROFILES[name])
    except KeyError as exc:
        raise KeyError(f'unknown risk profile {name!r}') from exc


def portfolio_kwargs(name, config=None, **overrides):
    """Keyword arguments accepted by ``tools.portfolio_sim.simulate``."""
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
    """Raise ``ValueError`` for internally impossible budgets."""
    for key in ('risk_percent', 'max_total_stop_risk_pct'):
        if float(p[key]) <= 0:
            raise ValueError(f'{key} must be positive')
    if int(p['max_open']) < 1:
        raise ValueError('max_open must be at least 1')
    if float(p['max_drawdown_percent']) <= 0:
        raise ValueError('max_drawdown_percent must be positive')
    if float(p['daily_loss_limit_percent']) <= 0:
        raise ValueError('daily_loss_limit_percent must be positive')
    return True
