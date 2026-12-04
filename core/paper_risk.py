"""Per-profile entry brakes for isolated paper books.

Each paper-forward book runs on its own equity curve and its own strategy
scope. The live engine already has the two brakes every account needs:

  * ``UserRuntime.daily_loss_limit_reached`` — today's realised loss against a
    percentage of the balance the day started with;
  * ``UserRuntime.peak_drawdown_limit_reached`` — marked-to-market peak-to-
    trough drawdown against ``risk.max_drawdown_percent``.

Both are safety gates that fail closed. Neither was applied to the paper
books, and both read their limits from one shared config, so three books with
different budgets could not have been guarded independently even if they had
been called.

This module is the thin adapter: it keeps one brake pair per book, feeds them
that book's *profile* limits (not the live config) and that book's own equity,
and delegates the arithmetic to the runtime methods above so the formula
cannot drift between live and paper.

It never opens, closes or resizes anything.
"""
from __future__ import annotations

import math

from core.risk_profiles import risk_limits, validate_profile
from core.user_runtime import UserRuntime


class PaperRiskBook:
    """The two entry brakes for one paper book.

    Attributes are the ones ``UserRuntime``'s guard methods read
    (``user_id``, ``paper``, ``credentialless``, ``config['risk']``,
    ``wallet_balance``); the methods themselves are reused rather than copied.
    """

    def __init__(self, profile, strategy, user_id, start_equity):
        validate_profile(profile)
        start = float(start_equity)
        if not math.isfinite(start) or start <= 0:
            raise ValueError(f'unusable paper start equity {start_equity!r}')
        self.profile_name = profile.get('name') or profile.get('strategy')
        self.strategy = strategy
        self.user_id = int(user_id)
        self.start_equity = start
        self.limits = risk_limits(profile)
        self.config = {'risk': dict(self.limits)}
        self.paper = True
        self.credentialless = False
        self.wallet_balance = start
        self.state = {
            'profile': self.profile_name,
            'strategy': strategy,
            'daily_loss_limit_percent': self.limits['daily_loss_limit_percent'],
            'max_drawdown_percent': self.limits['max_drawdown_percent'],
            'daily_loss_reached': False,
            'peak_drawdown_reached': False,
            'last_equity': start,
        }

    def daily_loss_reached(self, db, current_equity):
        return bool(UserRuntime.daily_loss_limit_reached(
            self, db, current_equity=float(current_equity),
            strategy=self.strategy, paper=True))

    def peak_drawdown_reached(self, db, current_equity):
        return bool(UserRuntime.peak_drawdown_limit_reached(
            self, db, start_equity=self.start_equity,
            current_equity=float(current_equity),
            strategy=self.strategy, paper=True))

    def entry_blocked(self, db, current_equity):
        """``(blocked, reasons)`` for this book at this equity.

        Both brakes are evaluated every cycle, even after the first one fires,
        so the reported state names every limit that is actually breached.
        """
        equity = float(current_equity)
        if not math.isfinite(equity):
            # Unusable equity cannot prove the book is inside its limits.
            self.state.update({
                'daily_loss_reached': True, 'peak_drawdown_reached': True,
                'last_equity': None,
                'blocked_reasons': ['unusable_equity'],
            })
            return True, ['unusable_equity']
        daily = self.daily_loss_reached(db, equity)
        drawdown = self.peak_drawdown_reached(db, equity)
        reasons = []
        if daily:
            reasons.append('daily_loss_limit')
        if drawdown:
            reasons.append('peak_drawdown_limit')
        self.state.update({
            'daily_loss_reached': daily,
            'peak_drawdown_reached': drawdown,
            'last_equity': round(equity, 4),
            'blocked_reasons': reasons,
        })
        return bool(reasons), reasons
