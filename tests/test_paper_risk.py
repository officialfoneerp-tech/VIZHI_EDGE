"""Per-book paper brakes: independent limits, independent equity curves.

The defect these cover: paper-forward ran three books at three different risk
budgets but enforced neither the daily-loss nor the peak-drawdown brake, and
both guards read one shared config. These tests fix the contract:

  * each book uses ITS OWN profile limits (not the live config);
  * each book's loss is computed on ITS OWN curve, so one book's bad day
    cannot stop another book's entries;
  * unreadable input fails closed.
"""
import uuid

import pytest

from core.paper_risk import PaperRiskBook
from core.risk_profiles import get_profile


def _closed_trade(db, uid, strategy, pnl, paper=True, exit_time=None):
    from datetime import datetime, timezone
    from database.models import Trade

    session = db.get_session()
    try:
        t = Trade(user_id=uid, pair='BTC/USDT', side='LONG', strategy=strategy,
                  entry_price=100.0, amount=1.0, stop_loss=99.0,
                  take_profit=102.0, status='CLOSED', pnl=float(pnl),
                  is_paper=bool(paper),
                  entry_time=datetime.now(timezone.utc),
                  exit_time=exit_time or datetime.now(timezone.utc))
        session.add(t)
        session.commit()
        return t.id
    finally:
        db.Session.remove()


@pytest.fixture
def uid(env):
    r = env.db.create_user(f'paper-risk-{uuid.uuid4().hex[:8]}@test.local',
                           'password-a1', 'PaperRisk', trial_days=30)
    assert r['ok'], r
    return r['user_id']


def _book(env, uid, profile_name='adaptive_conservative_v1', strategy=None):
    return PaperRiskBook(get_profile(profile_name), strategy or profile_name,
                         uid, 100.0)


def test_book_uses_its_own_profile_limits_not_the_live_config(env, uid):
    cons = _book(env, uid, 'adaptive_conservative_v1')
    base = _book(env, uid, 'adaptive_baseline_v1')
    # Both shipped profiles carry 15/10 today, but the wiring must read the
    # profile, not config.yaml (which is 3 %/5 slots and may change).
    assert cons.limits == {'max_drawdown_percent': 15.0,
                           'daily_loss_limit_percent': 10.0}
    assert base.limits == cons.limits
    assert cons.start_equity == 100.0


def test_daily_loss_in_one_book_does_not_block_another(env, uid):
    """Each book has its own curve: this is the isolation guarantee."""
    loser = _book(env, uid, 'adaptive_conservative_v1', strategy='book_a')
    other = _book(env, uid, 'adaptive_conservative_v1', strategy='book_b')
    # 12 % of a 100 start is past the 10 % daily limit for book_a only.
    _closed_trade(env.db, uid, 'book_a', -12.0)
    blocked, reasons = loser.entry_blocked(env.db, 88.0)
    assert blocked and reasons == ['daily_loss_limit']
    blocked_b, reasons_b = other.entry_blocked(env.db, 100.0)
    assert not blocked_b and reasons_b == []


def test_daily_loss_below_the_limit_does_not_block(env, uid):
    book = _book(env, uid, strategy='book_a')
    _closed_trade(env.db, uid, 'book_a', -3.0)
    blocked, reasons = book.entry_blocked(env.db, 97.0)
    assert not blocked and reasons == []


def test_real_money_losses_never_count_against_a_paper_book(env, uid):
    book = _book(env, uid, strategy='book_a')
    _closed_trade(env.db, uid, 'book_a', -40.0, paper=False)
    blocked, reasons = book.entry_blocked(env.db, 100.0)
    assert not blocked and reasons == []


def test_peak_drawdown_blocks_on_the_books_own_curve(env, uid):
    book = _book(env, uid, strategy='book_a')
    # +20 then -40: peak 120, equity 80 -> 33 % drawdown, past the 15 % limit.
    _closed_trade(env.db, uid, 'book_a', 20.0)
    _closed_trade(env.db, uid, 'book_a', -40.0)
    blocked, reasons = book.entry_blocked(env.db, 80.0)
    assert blocked
    assert 'peak_drawdown_limit' in reasons


def test_zero_limit_is_off(env, uid):
    from core.risk_profiles import PROFILES

    p = dict(PROFILES['adaptive_conservative_v1'])
    p['max_drawdown_percent'] = 0.0
    p['daily_loss_limit_percent'] = 0.0
    book = PaperRiskBook(p, 'book_a', uid, 100.0)
    _closed_trade(env.db, uid, 'book_a', -60.0)
    blocked, reasons = book.entry_blocked(env.db, 40.0)
    assert not blocked and reasons == []


def test_unusable_equity_fails_closed(env, uid):
    book = _book(env, uid, strategy='book_a')
    blocked, reasons = book.entry_blocked(env.db, float('nan'))
    assert blocked and reasons == ['unusable_equity']
    assert book.state['last_equity'] is None


def test_invalid_start_equity_is_refused(env, uid):
    for bad in (0, -1, float('nan'), float('inf')):
        with pytest.raises(ValueError):
            PaperRiskBook(get_profile('adaptive_conservative_v1'), 'x', uid, bad)


def test_state_reports_both_brakes_and_the_equity(env, uid):
    book = _book(env, uid, strategy='book_a')
    book.entry_blocked(env.db, 100.0)
    st = book.state
    assert st['profile'] == ('adaptive_conservative_v1')
    assert st['strategy'] == 'book_a'
    assert st['last_equity'] == 100.0
    assert st['blocked_reasons'] == []
    assert st['daily_loss_limit_percent'] == 10.0
