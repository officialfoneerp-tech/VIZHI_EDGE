"""Monte Carlo robustness engine: block-length estimator and path simulation.

The estimator follows Politis & White (2004) + Patton et al. (2009); the
expected values below were cross-checked against `arch.bootstrap` 9.0.0 and
matched bit-for-bit (see research/external_tech/verify_mc.py).
"""
import numpy as np
import pytest

from tools.mc_robustness import (max_drawdown, optimal_block_length,
                                 simulate, stationary_bootstrap_indices)


def test_optimal_block_length_iid_is_short():
    rng = np.random.default_rng(3)
    b = optimal_block_length(rng.normal(0, 1, 400))
    assert 1.0 <= b['stationary'] <= 3.0


def test_optimal_block_length_scales_with_dependence():
    rng = np.random.default_rng(7)
    n = 400
    e = rng.normal(0, 1, n)
    weak = np.zeros(n)
    strong = np.zeros(n)
    for i in range(1, n):
        weak[i] = 0.2 * weak[i - 1] + e[i]
        strong[i] = 0.9 * strong[i - 1] + e[i]
    b_weak = optimal_block_length(weak)['stationary']
    b_strong = optimal_block_length(strong)['stationary']
    assert b_strong > b_weak, (b_weak, b_strong)


def test_optimal_block_length_known_values():
    # Values produced by arch.bootstrap.optimal_block_length 9.0.0 on these
    # exact series; they are pinned so a refactor cannot silently change the
    # estimator.
    x = np.array([0.4, 0.2, 0.1, 0.4, 0.3, 0.1, 0.3, 0.4, 0.2, 0.5, 0.1, 0.2])
    b = optimal_block_length(x)
    assert b['stationary'] == pytest.approx(4.0, abs=1e-6)
    assert b['circular'] == pytest.approx(4.0, abs=1e-6)


def test_stationary_bootstrap_shape_and_bounds():
    idx = stationary_bootstrap_indices(50, 4.0, 20, np.random.default_rng(1))
    assert idx.shape == (20, 50)
    assert idx.min() >= 0 and idx.max() < 50


def test_simulate_is_deterministic():
    r = np.array([0.5, -1.0, 2.0, -1.0, 0.3] * 40)
    a = simulate(r, runs=200, block=4.0, seed=11)
    b = simulate(r, runs=200, block=4.0, seed=11)
    assert a.as_dict() == b.as_dict()


def test_drawdown_probability_rises_with_risk():
    rng = np.random.default_rng(5)
    r = rng.normal(0.2, 1.0, 300)
    low = simulate(r, runs=600, block=5.0, risk_frac=0.005, seed=9)
    high = simulate(r, runs=600, block=5.0, risk_frac=0.05, seed=9)
    assert high.dd_p95 > low.dd_p95
    assert high.prob_dd_ge_limit >= low.prob_dd_ge_limit


def test_max_drawdown_matches_definition():
    eq = np.array([[1.0, 1.2, 0.6, 0.9]])
    assert max_drawdown(eq)[0] == pytest.approx((1.2 - 0.6) / 1.2)


# ---- independent audit regressions (2026-12-06) ---------------------------

def test_degenerate_series_gets_a_valid_block_length():
    # arch returns NaN for a constant series and 0.008 for near-constant;
    # a block below one observation is meaningless, so the engine clamps.
    for x in (np.full(200, 3.0), np.zeros(500),
              np.array([1.0] * 199 + [1.0001])):
        b = optimal_block_length(x)
        assert 1.0 <= b['stationary'] <= 200
        assert 1.0 <= b['circular'] <= 200


def test_zero_risk_has_no_drawdown_and_no_false_ruin():
    r = np.array([1.0, -1.0, 2.0, -1.0, 0.5, -1.0, 1.0, -1.0, 1.0, -1.0, 0.5])
    res = simulate(r, runs=100, block=2, risk_frac=0.0)
    assert res.dd_p50 == 0.0 and res.dd_p95 == 0.0
    assert res.prob_ruin == 0.0
    # equity stays exactly at 1.0, so it is never BELOW the starting value
    assert res.prob_terminal_below_start == 0.0


def test_total_loss_is_a_full_drawdown_not_nan():
    r = np.array([-2.0, -2.0, -2.0, 0.5] * 10)
    res = simulate(r, runs=100, block=2, risk_frac=0.5)
    assert np.isfinite(res.dd_p95) and res.dd_p95 == 1.0
    assert res.prob_ruin == 1.0


def test_large_run_count_is_chunked_and_deterministic():
    rng = np.random.default_rng(4)
    r = rng.normal(0.05, 1.0, 2000)
    a = simulate(r, runs=6000, block=10, seed=2)
    b = simulate(r, runs=6000, block=10, seed=2)
    assert a.as_dict() == b.as_dict()
    assert 0.0 <= a.prob_ruin <= 1.0


def test_simulate_rejects_unusable_input():
    with pytest.raises(ValueError):
        simulate(np.array([1.0]))
    with pytest.raises(ValueError):
        simulate(np.array([1.0, 2.0]), runs=0)
    with pytest.raises(ValueError):
        simulate(np.array([1.0, 2.0]), risk_frac=-0.1)
