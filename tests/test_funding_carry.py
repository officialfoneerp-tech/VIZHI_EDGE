"""Funding-carry: no lookahead in the signal, and a mechanical verdict.

The strategy's whole claim is that a *settled* funding history decides
direction. Two things can silently break that:

  * reading a funding event that had not settled by the signal bar (lookahead);
  * a verdict that softens a failed screen.

Both are tested here without touching the network or the replay engine.
"""
import pytest

from tools.funding_carry_lab import _mean_funding_trailing, _verdict

HOUR_MS = 3600 * 1000
EIGHT_H = 8 * HOUR_MS
BASE = 1_750_000_000_000


def _events(rates, start=BASE):
    return [(start + i * EIGHT_H, r) for i, r in enumerate(rates)]


def test_needs_a_full_window_of_settled_events():
    ev = _events([0.0001] * 5)
    assert _mean_funding_trailing(ev, BASE + 100 * HOUR_MS, 9) is None
    assert _mean_funding_trailing(ev, BASE + 100 * HOUR_MS, 5) == pytest.approx(0.0001)


def test_future_settlements_are_never_read():
    """At a bar before the last settlement, that settlement must be invisible."""
    ev = _events([0.0001, 0.0001, 0.0001, 0.5])
    ts = ev[2][0]                     # exactly the third settlement
    assert _mean_funding_trailing(ev, ts, 3) == pytest.approx(0.0001)
    ts_before = ev[2][0] - 1
    assert _mean_funding_trailing(ev, ts_before, 3) is None


def test_uses_the_most_recent_k_events_only():
    ev = _events([9.0] * 10 + [0.0002] * 3)
    got = _mean_funding_trailing(ev, ev[-1][0], 3)
    assert got == pytest.approx(0.0002)


def test_negative_and_positive_extremes_are_symmetric():
    pos = _mean_funding_trailing(_events([0.001] * 9), _events([0.001] * 9)[-1][0], 9)
    neg = _mean_funding_trailing(_events([-0.001] * 9), _events([-0.001] * 9)[-1][0], 9)
    assert pos == pytest.approx(-neg)


def _result(exp=0.1, pf=1.8, n=50, h1=0.1, h2=0.1, doubled=0.05):
    return {
        'base': {'raw': {'exp': exp, 'pf': pf, 'n': n},
                 'first_half': {'exp': h1}, 'second_half': {'exp': h2},
                 'trades': []},
        'doubled_cost': {'raw': {'exp': doubled}},
    }


def test_verdict_rejects_any_failed_gate():
    assert _verdict(_result()).startswith('PAPER_CANDIDATE')
    assert 'negative expectancy' in _verdict(_result(exp=-0.01))
    assert 'PF < 1.5' in _verdict(_result(pf=1.2))
    assert 'not positive in both halves' in _verdict(_result(h2=-0.01))
    assert 'too few trades' in _verdict(_result(n=10))
    assert 'doubled cost' in _verdict(_result(doubled=-0.01))


def test_verdict_cannot_be_softened_by_a_missing_half():
    r = _result()
    r['base']['first_half'] = None
    assert _verdict(r).startswith('REJECT')


def test_no_trades_is_a_rejection_not_a_candidate():
    r = _result()
    r['base']['raw'] = {'n': 0}
    assert _verdict(r).startswith('REJECT')
