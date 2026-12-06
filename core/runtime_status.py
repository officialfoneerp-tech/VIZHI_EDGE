"""One honest runtime-status sentence for UI/API.

A live process is not the same as a healthy, eligible trading account. This
module turns the stored flags into one explicit state and a list of blockers,
so the dashboard never shows RUNNING merely because a heartbeat exists.

A heartbeat is mandatory for a healthy state: missing, malformed, from the
future or older than `HEARTBEAT_MAX_AGE_S` all block new entries. Risk guards
reported by the engine (daily loss, losing streak, peak drawdown, SAFE) are
also first-class blockers, not footnotes.
"""
from datetime import datetime, timezone

from core import strategy_lifecycle as lifecycle

RUNNING = 'RUNNING'
PAPER_RUNNING = 'PAPER_RUNNING'
WAITING_SIGNAL = 'WAITING_SIGNAL'
WAITING_MARKET_FILTER = 'WAITING_MARKET_FILTER'
BLOCKED_LIFECYCLE = 'BLOCKED_LIFECYCLE'
BLOCKED_SAFE = 'BLOCKED_SAFE'
BLOCKED_RISK = 'BLOCKED_RISK'
STOPPED = 'STOPPED'
STALE = 'STALE'
HEARTBEAT_MISSING = 'HEARTBEAT_MISSING'
HEARTBEAT_INVALID = 'HEARTBEAT_INVALID'
NO_STRATEGY = 'NO_STRATEGY'
NO_CONNECTION = 'NO_CONNECTION'

HEARTBEAT_MAX_AGE_S = 180
HEARTBEAT_FUTURE_TOLERANCE_S = 300
RISK_MAX_AGE_S = 180
RISK_FUTURE_TOLERANCE_S = 300

LABELS = {
    RUNNING: 'Running — managing open positions',
    PAPER_RUNNING: 'Paper running — waiting for a valid signal',
    WAITING_SIGNAL: 'Running — waiting for a valid signal',
    WAITING_MARKET_FILTER: 'Running — market filter blocks new entries',
    BLOCKED_LIFECYCLE: 'Blocked by strategy lifecycle',
    BLOCKED_SAFE: 'Blocked — SAFE mode',
    BLOCKED_RISK: 'Blocked by risk limits',
    STOPPED: 'Stopped',
    STALE: 'Degraded — engine heartbeat stale',
    HEARTBEAT_MISSING: 'Unverified — no engine heartbeat',
    HEARTBEAT_INVALID: 'Unverified — heartbeat unreadable',
    NO_STRATEGY: 'No strategy selected',
    NO_CONNECTION: 'No exchange connection',
}


def _parse_heartbeat(value):
    """(datetime|None, error). Accepts datetime, epoch seconds/ms, ISO text."""
    if value is None or value == '':
        return None, 'no heartbeat has been recorded'
    try:
        if isinstance(value, datetime):
            hb = value
        elif isinstance(value, (int, float)):
            secs = float(value)
            if secs > 1e11:
                secs /= 1000.0
            hb = datetime.fromtimestamp(secs, tz=timezone.utc)
        elif isinstance(value, str):
            text = value.strip()
            if not text:
                return None, 'heartbeat is empty'
            hb = datetime.fromisoformat(text.replace('Z', '+00:00'))
        else:
            return None, f'heartbeat has unusable type {type(value).__name__}'
        if hb.tzinfo is None:
            hb = hb.replace(tzinfo=timezone.utc)
        return hb.astimezone(timezone.utc), None
    except (TypeError, ValueError, OverflowError, OSError) as e:
        return None, f'heartbeat unreadable ({type(e).__name__})'


def describe(settings, registry, now=None, heartbeat=None, open_count=0,
             pending_count=0, connected=True, market_filter=None, risk=None):
    """(dict) state, label, entries_allowed, blockers, action, restrictions.

    `risk` is the engine-published restriction map, for example
    {'daily_loss_limit_reached': False, 'losing_streak_reached': False,
     'peak_drawdown_limit_reached': True, 'daily_loss_pct': 4.2,
     'max_drawdown_pct': 15.0, 'drawdown_pct': 17.3}.
    """
    s = settings or {}
    now = now or datetime.now(timezone.utc)
    risk_given = risk is not None
    risk = risk or {}
    blockers = []
    strategy = s.get('strategy_mode') or None
    paper = bool(s.get('paper_mode'))
    state = lifecycle.state_of(registry, strategy) if strategy else None
    approved = bool(strategy) and lifecycle.live_entries_allowed(registry, strategy, verify_code=True)
    if 'live_approval_active' in risk:
        approved = approved and risk['live_approval_active'] is True
    restrictions = _restrictions(s, risk)

    hb, hb_err = _parse_heartbeat(heartbeat)
    if hb_err:
        state_out = HEARTBEAT_MISSING if hb is None and 'no heartbeat' in hb_err \
            else HEARTBEAT_INVALID
        return _out(state_out, False, [hb_err], 'Start or restart the engine; '
                    'no new entries are allowed until a heartbeat is read',
                    restrictions)
    age = (now - hb).total_seconds()
    if age < -HEARTBEAT_FUTURE_TOLERANCE_S:
        return _out(HEARTBEAT_INVALID, False,
                    [f'heartbeat is {int(-age)}s in the future — check the clock'],
                    'Fix the host clock; no new entries are allowed', restrictions)
    if age > HEARTBEAT_MAX_AGE_S:
        return _out(STALE, False, [f'heartbeat {int(age)}s old'],
                    'Check the engine; no new entries are allowed', restrictions)

    if not connected:
        return _out(NO_CONNECTION, False, ['no exchange connection'],
                    'Connect an exchange', restrictions)
    if s.get('health_status') == 'SAFE':
        return _out(BLOCKED_SAFE, False,
                    [s.get('safe_mode_reason') or 'SAFE latched'],
                    'Resolve and /resume', restrictions)
    if not s.get('bot_enabled'):
        return _out(STOPPED, False, ['bot is not enabled'], 'Press Start',
                    restrictions)
    if not strategy:
        return _out(NO_STRATEGY, False, ['no saved strategy'],
                    'Choose a strategy', restrictions)
    if risk.get('error'):
        return _out(BLOCKED_RISK, False,
                    [f"risk state unavailable: {risk['error']}"],
                    'Fix the risk check; no new entries are allowed', restrictions)
    if risk_given:
        risk_at, risk_err = _parse_heartbeat(risk.get('published_at'))
        if risk_err:
            return _out(BLOCKED_RISK, False,
                        [f'risk state has no valid timestamp ({risk_err})'],
                        'Fix the risk publisher; no new entries are allowed',
                        restrictions)
        risk_age = (now - risk_at).total_seconds()
        if risk_age < -RISK_FUTURE_TOLERANCE_S:
            return _out(BLOCKED_RISK, False,
                        [f'risk state is {int(-risk_age)}s in the future'],
                        'Fix the host clock; no new entries are allowed',
                        restrictions)
        if risk_age > RISK_MAX_AGE_S:
            return _out(BLOCKED_RISK, False,
                        [f'risk state is stale ({int(risk_age)}s old)'],
                        'Fix the risk publisher; no new entries are allowed',
                        restrictions)
    if risk.get('kill_switch') is True:
        return _out(BLOCKED_RISK, False, ['platform kill switch is active'],
                    'Resolve the platform hold', restrictions)
    if not paper and not approved:
        blockers.append(f'lifecycle {state} does not permit new real-money entries')
        return _out(BLOCKED_LIFECYCLE, False, blockers,
                    'Owner must approve the strategy', restrictions)

    active_risk = []
    if risk.get('daily_loss_limit_reached') is True:
        active_risk.append('daily loss limit reached'
                           + (f" ({risk['daily_loss_pct']:.2f}% today)"
                              if isinstance(risk.get('daily_loss_pct'), (int, float)) else ''))
    if risk.get('losing_streak_reached') is True:
        active_risk.append('losing-streak brake active')
    if risk.get('peak_drawdown_limit_reached') is True:
        max_dd = risk.get('max_drawdown_pct', risk.get('max_drawdown_percent'))
        active_risk.append('peak-to-trough drawdown limit reached'
                           + (f" ({risk['drawdown_pct']:.2f}% vs {max_dd:g}%)"
                              if isinstance(risk.get('drawdown_pct'), (int, float))
                              and isinstance(max_dd, (int, float)) else ''))
    if active_risk:
        return _out(BLOCKED_RISK, False, active_risk,
                    'Risk holds new entries; open positions are still managed',
                    restrictions)

    if market_filter and market_filter.get('adx') is not None:
        try:
            if float(market_filter['adx']) < float(market_filter.get('min_adx', 35)):
                blockers.append(
                    f"{market_filter.get('leader','leader')} ADX "
                    f"{float(market_filter['adx']):.1f} < "
                    f"{float(market_filter.get('min_adx',35)):g}")
                return _out(WAITING_MARKET_FILTER, False, blockers,
                            'Wait for trend strength; no trade is correct',
                            restrictions)
        except (TypeError, ValueError):
            pass
    if paper:
        if open_count or pending_count:
            return _out(PAPER_RUNNING, True, [], 'Manage the paper book', restrictions)
        return _out(PAPER_RUNNING, True, [], 'Wait for a valid setup', restrictions)
    if open_count:
        return _out(RUNNING, True, [], 'Manage open positions', restrictions)
    return _out(WAITING_SIGNAL, True, [], 'Wait for a valid setup', restrictions)


def _restrictions(settings, risk):
    """The risk-entry restrictions in force, whether active or not."""
    out = {
        'bot_enabled': bool(settings.get('bot_enabled')),
        'paper_mode': bool(settings.get('paper_mode')),
        'daily_loss_limit_percent': risk.get('daily_loss_limit_percent'),
        'max_drawdown_percent': risk.get('max_drawdown_percent'),
        'max_open_trades': risk.get('max_open_trades'),
        'risk_per_trade_percent': risk.get('risk_per_trade_percent'),
        'daily_loss_limit_reached': bool(risk.get('daily_loss_limit_reached')),
        'losing_streak_reached': bool(risk.get('losing_streak_reached')),
        'peak_drawdown_limit_reached': bool(risk.get('peak_drawdown_limit_reached')),
        'safe_mode': settings.get('health_status') == 'SAFE',
        'kill_switch': bool(risk.get('kill_switch')),
        'state_published_at': risk.get('published_at'),
    }
    return out


def _out(state, entries_allowed, blockers, action, restrictions=None):
    return {'state': state, 'label': LABELS.get(state, state),
            'entries_allowed': bool(entries_allowed),
            'blockers': list(blockers), 'action': action,
            'restrictions': dict(restrictions or {})}
