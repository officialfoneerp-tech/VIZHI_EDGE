"""One honest runtime-status sentence for UI/API.

A live process is not the same as a healthy, eligible trading account. This
module turns the stored flags into one explicit state and a list of blockers,
so the dashboard never shows RUNNING merely because a heartbeat exists.
"""
from datetime import datetime, timezone

from core import strategy_lifecycle as lifecycle

RUNNING = 'RUNNING'
PAPER_RUNNING = 'PAPER_RUNNING'
WAITING_SIGNAL = 'WAITING_SIGNAL'
WAITING_MARKET_FILTER = 'WAITING_MARKET_FILTER'
BLOCKED_LIFECYCLE = 'BLOCKED_LIFECYCLE'
BLOCKED_SAFE = 'BLOCKED_SAFE'
STOPPED = 'STOPPED'
STALE = 'STALE'
NO_STRATEGY = 'NO_STRATEGY'
NO_CONNECTION = 'NO_CONNECTION'

LABELS = {
    RUNNING: 'Running — managing open positions',
    PAPER_RUNNING: 'Paper running — waiting for a valid signal',
    WAITING_SIGNAL: 'Running — waiting for a valid signal',
    WAITING_MARKET_FILTER: 'Running — market filter blocks new entries',
    BLOCKED_LIFECYCLE: 'Blocked by strategy lifecycle',
    BLOCKED_SAFE: 'Blocked — SAFE mode',
    STOPPED: 'Stopped',
    STALE: 'Degraded — engine heartbeat stale',
    NO_STRATEGY: 'No strategy selected',
    NO_CONNECTION: 'No exchange connection',
}


def describe(settings, registry, now=None, heartbeat=None, open_count=0,
             pending_count=0, connected=True, market_filter=None):
    """(dict) status, label, entries_allowed, blockers, action.

    `market_filter` is an optional dict like
    {'leader': 'BTC/USDT', 'adx': 32.9, 'min_adx': 35, 'direction': 'SHORT'}.
    """
    s = settings or {}
    now = now or datetime.now(timezone.utc)
    blockers = []
    strategy = s.get('strategy_mode') or None
    paper = bool(s.get('paper_mode'))
    state = lifecycle.state_of(registry, strategy) if strategy else None
    approved = bool(strategy) and lifecycle.live_entries_allowed(registry, strategy)
    if heartbeat:
        try:
            age = (now - heartbeat).total_seconds() if isinstance(heartbeat, datetime) else None
        except Exception:
            age = None
        if age is not None and age > 180:
            return _out(STALE, False, [f'heartbeat {int(age)}s old'], 'Check the engine')
    if not connected:
        return _out(NO_CONNECTION, False, ['no exchange connection'], 'Connect an exchange')
    if s.get('health_status') == 'SAFE':
        return _out(BLOCKED_SAFE, False,
                    [s.get('safe_mode_reason') or 'SAFE latched'], 'Resolve and /resume')
    if not s.get('bot_enabled'):
        return _out(STOPPED, False, ['bot is not enabled'], 'Press Start')
    if not strategy:
        return _out(NO_STRATEGY, False, ['no saved strategy'], 'Choose a strategy')
    if not paper and not approved:
        blockers.append(f'lifecycle {state} does not permit new real-money entries')
        return _out(BLOCKED_LIFECYCLE, False, blockers, 'Owner must approve the strategy')
    if market_filter and market_filter.get('adx') is not None:
        try:
            if float(market_filter['adx']) < float(market_filter.get('min_adx', 35)):
                blockers.append(
                    f"{market_filter.get('leader','leader')} ADX "
                    f"{float(market_filter['adx']):.1f} < "
                    f"{float(market_filter.get('min_adx',35)):g}")
                return _out(WAITING_MARKET_FILTER, False, blockers,
                            'Wait for trend strength; no trade is correct')
        except (TypeError, ValueError):
            pass
    if paper:
        if open_count or pending_count:
            return _out(PAPER_RUNNING, True, [], 'Manage the paper book')
        return _out(PAPER_RUNNING, True, [], 'Wait for a valid setup')
    if open_count:
        return _out(RUNNING, True, [], 'Manage open positions')
    return _out(WAITING_SIGNAL, True, [], 'Wait for a valid setup')


def _out(state, entries_allowed, blockers, action):
    return {'state': state, 'label': LABELS.get(state, state),
            'entries_allowed': bool(entries_allowed),
            'blockers': list(blockers), 'action': action}
