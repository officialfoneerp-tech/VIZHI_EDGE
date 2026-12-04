import pytest
import yaml

from core.risk_profiles import (PROFILES, get_profile, portfolio_kwargs,
                                production_profile, validate_profile)


def _cfg():
    return yaml.safe_load(open('config.yaml'))


def test_production_profile_reads_config_and_can_differ_from_research():
    cfg = _cfg()
    p = production_profile(cfg)
    assert p['risk_percent'] == float(cfg['risk']['risk_per_trade_percent'])
    assert p['max_open'] == int(cfg['risk']['max_open_trades'])
    # The historical research baseline is intentionally 2 %, not whatever
    # production happens to be. The name prevents the two being conflated.
    assert PROFILES['adaptive_baseline_v1']['risk_percent'] == 2.0
    assert 'adaptive_baseline_v1' != 'production'


def test_conservative_profile_is_the_researched_budget():
    p = get_profile('adaptive_conservative_v1')
    assert p['risk_percent'] == 0.5
    assert p['max_open'] == 3
    assert p['max_total_stop_risk_pct'] == 10.0
    assert validate_profile(p)


def test_portfolio_kwargs_are_explicit_and_overridable():
    kw = portfolio_kwargs('adaptive_conservative_v1')
    assert kw['risk_pct'] == 0.5 and kw['max_open'] == 3
    kw2 = portfolio_kwargs('adaptive_conservative_v1', max_open=2)
    assert kw2['max_open'] == 2 and kw2['risk_pct'] == 0.5


def test_unknown_profile_fails_closed():
    with pytest.raises(KeyError):
        get_profile('adaptive_baseline')


def test_get_profile_returns_a_copy():
    a = get_profile('adaptive_baseline_v1')
    a['risk_percent'] = 99
    assert get_profile('adaptive_baseline_v1')['risk_percent'] == 2.0


def test_invalid_profile_rejected():
    p = get_profile('adaptive_baseline_v1')
    p['max_open'] = 0
    with pytest.raises(ValueError):
        validate_profile(p)


def test_root_cause_tool_passes_config_to_production_scenario(monkeypatch):
    """tools/adaptive_root_cause must not label a 2 % run as production.

    It previously called portfolio_kwargs('production') with no config, so the
    "production" scenario silently used the research default. The tool now has
    to forward the loaded config; without it the live 3 % budget is invisible.
    """
    import os
    import pathlib
    import sys

    sys.path.insert(0, os.path.join(
        str(pathlib.Path(__file__).resolve().parents[1]), 'tools'))
    import portfolio_sim as ps  # the module the tool imports by name

    captured = {}

    def _fake_simulate(trades, **kw):
        captured.update(kw)
        return {'return_pct': 0.0, 'max_drawdown_pct': 0.0, 'trades': [],
                'validation_ok': True, 'equity_curve': []}

    monkeypatch.setattr(ps, 'simulate', _fake_simulate)
    from tools import adaptive_root_cause as arc

    cfg = _cfg()
    arc._scenario([], {}, 'production', cfg)
    assert captured['risk_pct'] == float(cfg['risk']['risk_per_trade_percent'])

    # The conservative candidate is fixed data, not config-derived.
    captured.clear()
    arc._scenario([], {}, 'adaptive_conservative_v1', cfg)
    assert captured['risk_pct'] == 0.5 and captured['max_open'] == 3


def test_production_profile_fails_closed_without_config():
    """No config means no production budget - never a substituted default."""
    from core.risk_profiles import RiskConfigError

    for bad in (None, {}, {'risk': None}, {'risk': {}}, 'config.yaml'):
        with pytest.raises(RiskConfigError):
            production_profile(bad)
    # The old silent fallback would have returned 2 % here.
    with pytest.raises(RiskConfigError):
        portfolio_kwargs('production')


def test_production_profile_rejects_missing_required_key():
    from core.risk_profiles import RiskConfigError

    cfg = _cfg()
    del cfg['risk']['max_open_trades']
    with pytest.raises(RiskConfigError, match='max_open_trades'):
        production_profile(cfg)
    cfg = _cfg()
    cfg['risk']['risk_per_trade_percent'] = None
    with pytest.raises(RiskConfigError):
        production_profile(cfg)


def test_production_profile_rejects_invalid_numbers():
    from core.risk_profiles import RiskConfigError

    for bad in ('3', float('nan'), float('inf'), True, -1, 0):
        cfg = _cfg()
        cfg['risk']['risk_per_trade_percent'] = bad
        with pytest.raises((RiskConfigError, ValueError)):
            production_profile(cfg)
    cfg = _cfg()
    cfg['risk']['max_drawdown_percent'] = 'lots'
    with pytest.raises(RiskConfigError):
        production_profile(cfg)


def test_zero_guard_limit_is_off_not_invalid():
    """The live engine treats 0 as 'brake off'; the profile must agree."""
    cfg = _cfg()
    cfg['risk']['max_drawdown_percent'] = 0
    cfg['risk']['daily_loss_limit_percent'] = 0
    p = production_profile(cfg)
    assert p['max_drawdown_percent'] == 0.0
    assert p['daily_loss_limit_percent'] == 0.0
