"""Validation of PSR / DSR / MinTRL implementation.

PSR is calibrated by Monte Carlo under normality: its distribution across
replications must be ~Uniform(0,1) (it is the one-sided p-value of the
Sharpe test). DSR must be monotone in the number of trials and in the
cross-trial Sharpe variance, and MinTRL must return the sample size at which
PSR equals 1 - alpha by construction.
"""
import numpy as np
import pytest

from tools.trial_statistics import (deflated_sharpe, expected_max_sharpe,
                                    min_track_record_length, moments, psr)


def test_moments_basic():
    m = moments(np.array([1.0, -1.0, 1.0, -1.0]))
    assert m['n'] == 4 and m['mean'] == 0.0
    assert m['skew'] == pytest.approx(0.0)


def test_psr_at_zero_sharpe_is_half():
    assert psr(0.0, 100, 0.0, 3.0, 0.0) == pytest.approx(0.5)


def test_psr_monotone_in_sharpe_and_sample_size():
    assert psr(0.3, 200, 0.0, 3.0) > psr(0.1, 200, 0.0, 3.0)
    assert psr(0.2, 500, 0.0, 3.0) > psr(0.2, 50, 0.0, 3.0)
    # negative skew and fat tails reduce confidence at the same Sharpe
    assert psr(0.2, 500, -1.0, 6.0) < psr(0.2, 500, 0.0, 3.0)


def test_mintrl_returns_the_sample_size_that_hits_alpha():
    sr, skew, kurt = 0.25, -0.5, 4.0
    n = min_track_record_length(sr, skew, kurt, 0.0, 0.05)
    assert psr(sr, int(round(n)), skew, kurt, 0.0) == pytest.approx(0.95, abs=0.01)
    assert min_track_record_length(-0.1, 0.0, 3.0) == float('inf')


def test_psr_is_calibrated_under_normality():
    rng = np.random.default_rng(17)
    n, reps = 400, 800
    vals = np.empty(reps)
    for i in range(reps):
        r = rng.normal(0.0, 1.0, n)       # true per-trade SR = 0
        m = moments(r)
        vals[i] = psr(m['sr'], m['n'], m['skew'], m['kurt'], 0.0)
    # uniform: P(p < 0.5) ~ 0.5 and P(p < 0.05) ~ 0.05 (Monte Carlo tolerance)
    assert vals.mean() == pytest.approx(0.5, abs=0.04)
    assert (vals < 0.5).mean() == pytest.approx(0.5, abs=0.05)
    assert (vals < 0.05).mean() == pytest.approx(0.05, abs=0.02)


def test_expected_max_sharpe_grows_with_trials():
    assert expected_max_sharpe(1, 0.1) == 0.0
    a = expected_max_sharpe(10, 0.1)
    b = expected_max_sharpe(100, 0.1)
    assert 0 < a < b


def test_dsr_falls_with_more_trials_and_variance():
    rng = np.random.default_rng(3)
    # a genuinely strong stream: SR/trade ~0.5
    r = rng.normal(0.5, 1.0, 300)
    few = deflated_sharpe(r, 5, 0.05)
    many = deflated_sharpe(r, 200, 0.05)
    assert few['dsr_vs_selection'] > many['dsr_vs_selection']
    wider = deflated_sharpe(r, 200, 0.5)
    assert wider['dsr_vs_selection'] < many['dsr_vs_selection']
    assert 0.0 <= many['dsr_vs_selection'] <= 1.0
