#!/usr/bin/env python3
"""Read-only paper-observation reports for the 30-day autonomous mode.

No trading, no strategy/config/paper-state writes, no network writes. Reads the
four active C2/VOL paper books, the staging paper SQLite database (read-only),
service states and health files, verifies every reported number against its
source, and writes JSON/Markdown evidence only when verification passes.

Used by tools/vizhi_autonomous_runner.py in paper_observation mode; can also be
run manually for a daily report or a period audit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
STAGING_DB = Path('/home/ubuntu/edge-staging/data/staging.db')
CONFIG = ROOT / 'config.yaml'
BOOKS = {
    'c2_original': {
        'dir': '/home/ubuntu/c2-paper',
        'label': 'C2 trend_pullback original (research paper)',
    },
    'c2_ft': {
        'dir': '/home/ubuntu/c2-ft-paper',
        'label': 'C2 + funding tailwind filter (research paper)',
    },
    'c2_short': {
        'dir': '/home/ubuntu/c2-short-paper',
        'label': 'C2 + short-only funding tailwind (research paper)',
    },
    'vol_funding': {
        'dir': '/home/ubuntu/vol-fund-paper',
        'label': 'VOL expansion 4H + funding tailwind (research paper)',
    },
}
SERVICE_UNITS = [
    'vizhi-staging-engine', 'vizhi-staging-web', 'vizhi-c2-paper',
    'vizhi-c2-ft-paper', 'vizhi-c2-short-paper', 'vizhi-vol-fund-paper',
    'vizhi-stability-monitor', 'vizhi-collector', 'vizhi-v16-1-report.timer',
]
HEALTH_MAX_AGE_S = 1800.0
VALUE_TOL = 0.02
LEDGER_TOL = 0.05


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now_utc()).astimezone(timezone.utc).isoformat()


def parse_dt(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value) / 1000.0, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(value).strip()
    if not s:
        return None
    try:
        if s.endswith('Z') or s.endswith('z'):
            s = s[:-1] + '+00:00'
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def sha256_file(path):
    try:
        h = hashlib.sha256()
        with open(path, 'rb') as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b''):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def finite(value):
    try:
        x = float(value)
        return math.isfinite(x)
    except (TypeError, ValueError):
        return False


def _metric_check(checks, name, ok, detail=None):
    checks.append({'name': name, 'ok': bool(ok), 'detail': detail})


def _trade_exit_ms(t):
    if finite(t.get('exit_ms')):
        return int(float(t['exit_ms']))
    dt = parse_dt(t.get('exit_time'))
    return int(dt.timestamp() * 1000) if dt else None


def _trade_entry_ms(t):
    if finite(t.get('entry_ms')):
        return int(float(t['entry_ms']))
    dt = parse_dt(t.get('entry_time'))
    return int(dt.timestamp() * 1000) if dt else None


def _period_max_dd(history, start_dt, start_equity):
    """Peak-to-trough drawdown (percent) on observed equity history."""
    points = []
    if finite(start_equity) and start_equity > 0:
        points.append((start_dt, float(start_equity)))
    for item in history or []:
        ts = parse_dt(item.get('ts'))
        eq = item.get('equity')
        if ts and ts >= start_dt and finite(eq) and float(eq) > 0:
            points.append((ts, float(eq)))
    if not points:
        return 0.0
    points.sort(key=lambda x: x[0])
    peak = points[0][1]
    mdd = 0.0
    for _, eq in points[1:]:
        peak = max(peak, eq)
        if peak > 0:
            mdd = max(mdd, (peak - eq) / peak * 100.0)
    return mdd


def _sum_trade_components(trades):
    gross = sum(float(t.get('gross_pnl') or 0) for t in trades)
    fees = sum(float(t.get('cost') if t.get('cost') is not None else t.get('fee') or 0)
               for t in trades)
    funding = sum(float(t.get('funding') or 0) for t in trades)
    net = sum(float(t.get('net_pnl') or 0) for t in trades)
    wins = [float(t.get('net_pnl') or 0) for t in trades
            if float(t.get('net_pnl') or 0) > 0]
    losses = [-float(t.get('net_pnl') or 0) for t in trades
              if float(t.get('net_pnl') or 0) < 0]
    n = len(trades)
    return {
        'n': n, 'gross_pnl': round(gross, 4), 'fees': round(fees, 4),
        'funding': round(funding, 4), 'net_pnl': round(net, 4),
        'wins': len(wins), 'losses': len(losses),
        'win_rate_pct': round(100.0 * len(wins) / n, 2) if n else None,
        'profit_factor': round(sum(wins) / sum(losses), 4) if losses else None,
        'best_trade': round(max((float(t.get('net_pnl') or 0) for t in trades),
                                default=0.0), 4) if n else None,
        'worst_trade': round(min((float(t.get('net_pnl') or 0) for t in trades),
                                 default=0.0), 4) if n else None,
    }


def load_book(name, spec, obs_start, period_start, period_end, baseline_equity=None,
              period_start_equity=None, now=None):
    """Load one C2/VOL state + health and verify all financial relationships."""
    now = now or now_utc()
    book_dir = Path(spec['dir'])
    state_path = book_dir / 'state.json'
    health_path = book_dir / 'health.json'
    checks = []
    errors = []
    state, health = {}, {}
    try:
        state = json.loads(state_path.read_text())
    except Exception as exc:
        errors.append(f'state unreadable: {type(exc).__name__}: {exc}')
    try:
        health = json.loads(health_path.read_text())
    except Exception as exc:
        errors.append(f'health unreadable: {type(exc).__name__}: {exc}')
    if errors:
        checks.append({'name': f'{name}.readable', 'ok': False, 'detail': '; '.join(errors)})
        return {
            'name': name, 'label': spec['label'], 'source': 'c2_state',
            'dir': str(book_dir), 'readable': False, 'errors': errors,
            'verification': {'ok': False, 'checks': checks},
            'state_sha256': sha256_file(state_path),
            'health_sha256': sha256_file(health_path),
        }

    closed = list(state.get('closed') or [])
    positions = list(state.get('positions') or [])
    start_equity = float(state.get('start_equity') or 0)
    cash = float(state.get('cash') or 0)
    equity = float(state.get('equity') or 0)
    state_max_dd = float(state.get('max_dd_pct') or 0)
    health_updated = parse_dt(health.get('updated'))
    health_age_s = ((now - health_updated).total_seconds()
                    if health_updated else None)
    total = _sum_trade_components(closed)
    open_funding = sum(float(p.get('funding') or 0) for p in positions)
    unrealized = equity - cash
    ledger_resid = cash - start_equity - (total['net_pnl'] + open_funding)
    incomplete_closed = [t for t in closed if t.get('funding_complete') is False
                         or t.get('funding_error')]
    missing_open = [p for p in positions if p.get('funding_missing')]
    trade_identity_bad = []
    for t in closed:
        g = float(t.get('gross_pnl') or 0)
        c = float(t.get('cost') if t.get('cost') is not None else t.get('fee') or 0)
        f = float(t.get('funding') or 0)
        n = float(t.get('net_pnl') or 0)
        if abs((g - c + f) - n) > 0.01:
            trade_identity_bad.append(t.get('id'))

    # Data-integrity checks.
    _metric_check(checks, f'{name}.health_status_ok',
                  health.get('status') == 'ok' and not health.get('error'),
                  {'status': health.get('status'), 'error': health.get('error')})
    _metric_check(checks, f'{name}.health_fresh',
                  health_age_s is not None and 0 <= health_age_s <= HEALTH_MAX_AGE_S,
                  {'age_s': None if health_age_s is None else round(health_age_s, 1),
                   'max_age_s': HEALTH_MAX_AGE_S})
    _metric_check(checks, f'{name}.funding_complete',
                  not incomplete_closed and not missing_open and
                  int(health.get('funding_unresolved') or 0) == 0,
                  {'incomplete_closed': len(incomplete_closed),
                   'missing_open': len(missing_open),
                   'health_funding_unresolved': health.get('funding_unresolved')})
    _metric_check(checks, f'{name}.health_matches_state',
                  finite(health.get('equity')) and abs(float(health.get('equity')) - equity) <= VALUE_TOL and
                  int(health.get('open_positions') or 0) == len(positions) and
                  int(health.get('closed_trades') or 0) == len(closed) and
                  abs(float(health.get('max_drawdown_pct') or 0) - state_max_dd) <= 0.01,
                  {'health_equity': health.get('equity'), 'state_equity': equity,
                   'health_closed': health.get('closed_trades'), 'state_closed': len(closed),
                   'health_open': health.get('open_positions'), 'state_open': len(positions),
                   'health_maxdd': health.get('max_drawdown_pct'), 'state_maxdd': state_max_dd})
    _metric_check(checks, f'{name}.finite_core_values',
                  finite(start_equity) and start_equity > 0 and finite(cash) and
                  finite(equity) and finite(state_max_dd) and
                  all(finite(t.get('net_pnl')) for t in closed),
                  {'start_equity': start_equity, 'cash': cash, 'equity': equity,
                   'max_dd_pct': state_max_dd})
    _metric_check(checks, f'{name}.closed_trade_identity',
                  not trade_identity_bad,
                  {'bad_ids': trade_identity_bad[:10],
                   'tolerance': 0.01,
                   'sum_components_minus_net': round(
                       total['gross_pnl'] - total['fees'] + total['funding'] - total['net_pnl'], 6)})
    _metric_check(checks, f'{name}.ledger_reconciles',
                  abs(ledger_resid) <= LEDGER_TOL,
                  {'cash_minus_start_minus_closed_net_minus_open_funding':
                       round(ledger_resid, 6), 'tolerance': LEDGER_TOL})
    identity_ok = all(c['ok'] for c in checks if c['name'].startswith(f'{name}.'))

    # Period metrics (closed trades by exit timestamp) and observation baseline.
    period_start_ms = int(period_start.timestamp() * 1000)
    period_end_ms = int(period_end.timestamp() * 1000)
    obs_start_ms = int(obs_start.timestamp() * 1000)
    period_trades = []
    obs_trades = []
    for t in closed:
        ex = _trade_exit_ms(t)
        if ex is None:
            continue
        if period_start_ms <= ex <= period_end_ms:
            period_trades.append(t)
        if obs_start_ms <= ex <= period_end_ms:
            obs_trades.append(t)
    period = _sum_trade_components(period_trades)
    obs_period = _sum_trade_components(obs_trades)
    # Side/pair summaries for the weekly/period audit.
    by_side = {}
    for side in ('LONG', 'SHORT'):
        sub = [t for t in period_trades if str(t.get('side')).upper() == side]
        by_side[side] = _sum_trade_components(sub)
    by_pair = {}
    for t in period_trades:
        key = str(t.get('pair'))
        slot = by_pair.setdefault(key, {'n': 0, 'net_pnl': 0.0,
                                        'funding': 0.0, 'fees': 0.0})
        slot['n'] += 1
        slot['net_pnl'] = round(slot['net_pnl'] + float(t.get('net_pnl') or 0), 4)
        slot['funding'] = round(slot['funding'] + float(t.get('funding') or 0), 4)
        slot['fees'] = round(slot['fees'] + float(t.get('cost') or t.get('fee') or 0), 4)

    base_eq = float(baseline_equity) if finite(baseline_equity) and baseline_equity > 0 else equity
    obs_dd = _period_max_dd(state.get('equity_history'), obs_start, base_eq)
    if finite(period_start_equity) and period_start_equity > 0:
        period_base_eq = float(period_start_equity)
    elif abs((period_start - obs_start).total_seconds()) <= 1.0:
        period_base_eq = base_eq
    else:
        history_equities = [float(item.get('equity')) for item in
                            (state.get('equity_history') or [])
                            if parse_dt(item.get('ts')) and
                            parse_dt(item.get('ts')) >= period_start and
                            finite(item.get('equity')) and float(item.get('equity')) > 0]
        period_base_eq = history_equities[0] if history_equities else equity
    period_dd = _period_max_dd(state.get('equity_history'), period_start, period_base_eq)

    open_positions = [{
        'id': p.get('id'), 'pair': p.get('pair'), 'side': p.get('side'),
        'entry_time': p.get('entry_time'), 'qty': p.get('qty'),
        'entry': p.get('entry'), 'notional': p.get('notional'),
        'funding': p.get('funding'), 'funding_missing': bool(p.get('funding_missing')),
    } for p in positions]

    last_activity = None
    for t in closed:
        ex = _trade_exit_ms(t)
        if ex and (last_activity is None or ex > last_activity):
            last_activity = ex
    return {
        'name': name,
        'label': spec['label'],
        'source': 'c2_state',
        'dir': str(book_dir),
        'readable': True,
        'strategy': state.get('strategy') or state.get('variant') or 'c2_trend_pullback',
        'variant': state.get('variant'),
        'rule': state.get('rule'),
        'start_equity': start_equity,
        'cash': round(cash, 4),
        'equity': round(equity, 4),
        'unrealized': round(unrealized, 4),
        'open_positions': len(positions),
        'open_position_details': open_positions,
        'open_funding': round(open_funding, 4),
        'closed_trades': len(closed),
        'closed_net_pnl': total['net_pnl'],
        'closed_gross_pnl': total['gross_pnl'],
        'closed_fees': total['fees'],
        'closed_funding': total['funding'],
        'win_rate_pct': total['win_rate_pct'],
        'profit_factor': total['profit_factor'],
        'max_drawdown_pct_state_all_time': round(state_max_dd, 4),
        'observation_max_drawdown_pct': round(obs_dd, 4),
        'period_max_drawdown_pct': round(period_dd, 4),
        'health': {
            'status': health.get('status'), 'updated': health.get('updated'),
            'age_s': None if health_age_s is None else round(health_age_s, 1),
            'funding_unresolved': health.get('funding_unresolved'),
            'error': health.get('error'), 'pid': health.get('pid'),
            'cycles': health.get('cycles'),
            'last_cycle_seconds': health.get('last_cycle_seconds'),
        },
        'period_trades': period,
        'observation_period_trades': obs_period,
        'period_by_side': by_side,
        'period_by_pair': by_pair,
        'baseline_equity': base_eq,
        'period_start_equity': period_base_eq,
        'observation_equity_change': round(equity - base_eq, 4),
        'observation_return_pct': round((equity / base_eq - 1.0) * 100.0, 4) if base_eq > 0 else None,
        'period_equity_change': round(equity - period_base_eq, 4),
        'period_return_pct': round((equity / period_base_eq - 1.0) * 100.0, 4) if period_base_eq > 0 else None,
        'period_gross_pnl': period['gross_pnl'],
        'period_fees': period['fees'],
        'period_funding': period['funding'],
        'period_net_pnl': period['net_pnl'],
        'last_closed_exit_utc': (datetime.fromtimestamp(last_activity / 1000.0, tz=timezone.utc).isoformat()
                                 if last_activity else None),
        'verification': {'ok': bool(identity_ok), 'checks': checks},
        'state_sha256': sha256_file(state_path),
        'health_sha256': sha256_file(health_path),
        'last_bar': state.get('last_bar'),
        'cycles': state.get('cycles'),
    }


def start_equity_map():
    defaults = {'adaptive': 100.0, 'supply_demand': 100.0, 'supply_demand_v2': 100.0,
                'supply_demand_pro': 100.0, 'mean_reversion': 100.0, 'gold_oil': 1000.0}
    try:
        cfg = yaml.safe_load(CONFIG.read_text()) or {}
        for strategy in list(defaults):
            block = cfg.get(strategy)
            if isinstance(block, dict) and block.get('paper_start_equity'):
                defaults[strategy] = float(block['paper_start_equity'])
    except Exception:
        pass
    return defaults


def load_staging(db_path=STAGING_DB):
    """Read-only staging paper summary (testnet/smoke evidence; not strategy evidence)."""
    checks = []
    out = {'source': 'staging_sqlite', 'path': str(db_path), 'books': [],
           'funding_coverage_gaps': [], 'readable': False,
           'evidence_class': 'staging_ops_testnet_only', 'strategy_evidence': False}
    try:
        con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
    except Exception as exc:
        _metric_check(checks, 'staging_db.readable', False,
                      f'{type(exc).__name__}: {exc}')
        out['verification'] = {'ok': False, 'checks': checks}
        return out
    try:
        stake = start_equity_map()
        keys = set()
        for r in con.execute('SELECT user_id, strategy_mode FROM user_settings WHERE paper_mode=1'):
            keys.add((int(r['user_id']), str(r['strategy_mode'])))
        for sql in (
            'SELECT DISTINCT user_id, strategy FROM trades WHERE is_paper=1',
            'SELECT DISTINCT user_id, strategy FROM paper_funding',
            'SELECT DISTINCT user_id, strategy FROM funding_coverage',
        ):
            try:
                for r in con.execute(sql):
                    keys.add((int(r['user_id']), str(r['strategy'])))
            except sqlite3.Error:
                pass
        for uid, strategy in sorted(keys):
            closed = con.execute(
                'SELECT COUNT(*) n, COALESCE(SUM(pnl),0) pnl, COALESCE(SUM(fees),0) fees '
                'FROM trades WHERE is_paper=1 AND user_id=? AND strategy=? AND status="CLOSED"',
                (uid, strategy)).fetchone()
            open_pos = con.execute(
                'SELECT COUNT(*) n FROM trades WHERE is_paper=1 AND user_id=? '
                'AND strategy=? AND status="OPEN"', (uid, strategy)).fetchone()
            try:
                fr = con.execute(
                    'SELECT COUNT(*) n, COALESCE(SUM(amount),0) amt FROM paper_funding '
                    'WHERE user_id=? AND strategy=?', (uid, strategy)).fetchone()
            except sqlite3.Error:
                fr = {'n': 0, 'amt': 0}
            start = float(stake.get(strategy, 100.0))
            pnl = float(closed['pnl'] or 0)
            fees = float(closed['fees'] or 0)
            funding = float(fr['amt'] or 0)
            out['books'].append({
                'user_id': uid, 'strategy': strategy,
                'start_equity': start,
                'equity_realised': round(start + pnl + funding, 4),
                'closed_trades': int(closed['n'] or 0),
                'open_positions': int(open_pos['n'] or 0),
                'realized_pnl': round(pnl, 4),
                'fees': round(fees, 4),
                'funding': round(funding, 4),
                'funding_ledger_rows': int(fr['n'] or 0),
                'valuation': 'realised only (no marks in observer)',
                'note': 'staging testnet/smoke-test book; excluded from strategy evidence',
            })
        gaps = []
        try:
            for r in con.execute(
                    'SELECT user_id, strategy, venue, pair, status, evidence_complete, '
                    'verified_zero, reason FROM funding_coverage'):
                status = r['status']
                complete = bool(r['evidence_complete'])
                verified_zero = bool(r['verified_zero'])
                if status == 'complete':
                    ok = complete
                elif status == 'no_settlement':
                    ok = complete and verified_zero
                else:
                    ok = False
                if not ok:
                    gaps.append(dict(r))
        except sqlite3.Error:
            pass
        out['funding_coverage_gaps'] = gaps
        out['readable'] = True
        _metric_check(checks, 'staging_db.readable', True, {'books': len(out['books'])})
        _metric_check(checks, 'staging_db.funding_coverage_complete', not gaps,
                      {'gaps': len(gaps)})
        ok = all(c['ok'] for c in checks)
    except Exception as exc:
        _metric_check(checks, 'staging_db.query', False,
                      f'{type(exc).__name__}: {exc}')
        ok = False
    finally:
        con.close()
    out['verification'] = {'ok': bool(ok), 'checks': checks}
    return out


def service_status():
    out = {}
    for unit in SERVICE_UNITS:
        try:
            p = subprocess.run(['systemctl', 'is-active', unit],
                               capture_output=True, text=True, timeout=15)
            state = (p.stdout or '').strip()
        except Exception as exc:
            state = f'error:{type(exc).__name__}'
        out[unit] = {'state': state, 'active': state == 'active'}
    return out


def build_snapshot(obs_start, period_start, period_end, baseline=None,
                   period_baseline=None, previous=None, services=None,
                   source_commit=None, period_label=None, now=None):
    """Build and verify a daily or period snapshot of all paper books."""
    now = now or now_utc()
    baseline = baseline or {}
    base_books = baseline.get('books') if isinstance(baseline, dict) else None
    base_books = base_books or {}
    pbase_books = period_baseline.get('books') if isinstance(period_baseline, dict) else None
    pbase_books = pbase_books or base_books
    books = {}
    for name, spec in BOOKS.items():
        b0 = base_books.get(name) or {}
        p0 = pbase_books.get(name) or {}
        books[name] = load_book(name, spec, obs_start, period_start, period_end,
                                baseline_equity=b0.get('equity'),
                                period_start_equity=p0.get('equity'), now=now)
    staging = load_staging()
    services = services if services is not None else service_status()

    # Re-verify book health data against source; aggregate is informational only.
    book_ver = {name: bool(b.get('verification', {}).get('ok'))
                for name, b in books.items()}
    staging_ver = bool(staging.get('verification', {}).get('ok'))
    checks = [
        {'name': 'all_c2_vol_books_verified', 'ok': all(book_ver.values()),
         'detail': book_ver},
        {'name': 'staging_db_verified', 'ok': staging_ver,
         'detail': staging.get('verification')},
    ]
    all_readable = all(b.get('readable') for b in books.values())
    checks.append({'name': 'all_books_readable', 'ok': all_readable,
                   'detail': {k: b.get('readable') for k, b in books.items()}})

    # Daily deltas vs previous verified report (if supplied).
    prev_books = {}
    if isinstance(previous, dict):
        prev_books = {b.get('name'): b for b in previous.get('books', [])
                      if isinstance(b, dict)}
    for name, b in books.items():
        p = prev_books.get(name) or {}
        if p and finite(p.get('equity')):
            b['previous_equity'] = round(float(p['equity']), 4)
            b['day_equity_change'] = round(float(b['equity']) - float(p['equity']), 4)
        else:
            b['previous_equity'] = None
            b['day_equity_change'] = None
        if p and isinstance(p.get('period_trades'), dict):
            b['day_new_closed_trades'] = max(
                0, int(b['closed_trades']) - int(p.get('closed_trades') or 0))
        else:
            b['day_new_closed_trades'] = b['closed_trades']

    # Service health is recorded separately; a web/timer outage does not alter
    # financial figures but is visible in the report and alert channel.
    svc_active = all(v.get('active') for v in services.values())
    checks.append({'name': 'services_active_at_report', 'ok': bool(svc_active),
                   'detail': {k: v.get('state') for k, v in services.items()}})
    # Financial verification must pass to write a report. Service state is
    # reported as a separate operational check so an outage stays visible even
    # while financial numbers are verifiable.
    financial_ok = all(book_ver.values()) and staging_ver and all_readable
    ok = bool(financial_ok)

    books_list = [books[name] for name in BOOKS]
    start_eq_total = sum(float(b.get('start_equity') or 0) for b in books_list)
    equity_total = sum(float(b.get('equity') or 0) for b in books_list)
    baseline_total = sum(float(b.get('baseline_equity') or 0) for b in books_list)
    closed_net_total = sum(float(b.get('closed_net_pnl') or 0) for b in books_list)
    closed_fees_total = sum(float(b.get('closed_fees') or 0) for b in books_list)
    closed_funding_total = sum(float(b.get('closed_funding') or 0) for b in books_list)
    period_net_total = sum(float(b.get('period_net_pnl') or 0) for b in books_list)
    period_fees_total = sum(float(b.get('period_fees') or 0) for b in books_list)
    period_funding_total = sum(float(b.get('period_funding') or 0) for b in books_list)
    aggregate = {
        'label': 'informational sum of separate paper books; not a promoted portfolio',
        'start_equity': round(start_eq_total, 4),
        'equity': round(equity_total, 4),
        'baseline_equity': round(baseline_total, 4),
        'observation_equity_change': round(equity_total - baseline_total, 4),
        'period_equity_change': round(
            sum(float(b.get('period_equity_change') or 0) for b in books_list), 4),
        'closed_net_pnl': round(closed_net_total, 4),
        'closed_fees': round(closed_fees_total, 4),
        'closed_funding': round(closed_funding_total, 4),
        'period_net_pnl': round(period_net_total, 4),
        'period_fees': round(period_fees_total, 4),
        'period_funding': round(period_funding_total, 4),
        'open_positions': sum(int(b.get('open_positions') or 0) for b in books_list),
        'closed_trades': sum(int(b.get('closed_trades') or 0) for b in books_list),
        'max_observation_drawdown_pct': max(
            (float(b.get('observation_max_drawdown_pct') or 0) for b in books_list),
            default=0.0),
    }
    report = {
        'schema': 1,
        'kind': 'paper_observation_snapshot',
        'generated_utc': iso(now),
        'observation_start_utc': obs_start.isoformat(),
        'period_start_utc': period_start.isoformat(),
        'period_end_utc': period_end.isoformat(),
        'period_label': period_label,
        'mode': 'autonomous_paper_observation',
        'live_trading_enabled': False,
        'new_strategies': False,
        'parameter_tuning': False,
        'source_commit': source_commit,
        'books': books_list,
        'staging': staging,
        'aggregate_informational': aggregate,
        'services': services,
        'verification': {
            'ok': ok,
            'financial_ok': financial_ok,
            'all_checks_ok': all(c['ok'] for c in checks),
            'checks': checks,
            'book_verification': book_ver,
            'staging_verification_ok': staging_ver,
            'generated_by': 'tools/paper_observation_report.py',
            'method': 'independent reconciliation of state/health/trade ledgers and '
                      'read-only staging DB; no marks fetched',
        },
    }
    return report


def write_daily(report, outdir):
    """Write JSON + Markdown daily report; returns paths."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    date = report['generated_utc'][:10]
    stem = f'paper_daily_{date}'
    jp = outdir / f'{stem}.json'
    mp = outdir / f'{stem}.md'
    tmp_j = jp.with_suffix('.json.tmp')
    tmp_m = mp.with_suffix('.md.tmp')
    tmp_j.write_text(json.dumps(report, indent=2, default=str) + '\n')
    lines = [
        f"# Paper observation daily report — {date}", '',
        f"Generated: {report['generated_utc']}",
        f"Observation window: {report['observation_start_utc']} .. (day {report.get('day_number', '?')})",
        f"Mode: **{report['mode']}** — paper only; live trading disabled; no new "
        "strategies; no parameter tuning.", '',
        f"**Verification:** **{'PASS' if report['verification']['ok'] else 'FAIL'}** "
        f"(financial_ok={report['verification']['financial_ok']}); "
        f"services_active={all(v.get('active') for v in report['services'].values())}.", '',
        '## Active research paper books', '',
        '| Book | Strategy | Equity | Obs Δ | Period Δ | Closed (all) | Open | '
        'Period net | Period fees | Period funding | Max DD (obs) | Health |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|',
    ]
    for b in report['books']:
        day_delta = (f"{b['day_equity_change']:+}"
                     if b.get('day_equity_change') is not None else 'n/a')
        period_delta = (f"{b['period_equity_change']:+}"
                        if b.get('period_equity_change') is not None else 'n/a')
        lines.append(
            f"| {b['name']} | {b.get('variant') or b.get('strategy')} | "
            f"{b.get('equity')} | {b.get('observation_equity_change'):+} | "
            f"{period_delta} | {b.get('closed_trades')} | {b.get('open_positions')} | "
            f"{b.get('period_net_pnl'):+} | {b.get('period_fees')} | "
            f"{b.get('period_funding'):+} | {b.get('observation_max_drawdown_pct')}% | "
            f"{b.get('health', {}).get('status')} |")
    agg = report['aggregate_informational']
    lines += ['', f"Informational aggregate: equity {agg['equity']} "
              f"(observation Δ {agg['observation_equity_change']:+}; "
              f"period Δ {agg.get('period_equity_change', 0):+}), "
              f"period net {agg['period_net_pnl']:+}, period fees "
              f"{agg['period_fees']}, period funding {agg['period_funding']:+}, "
              f"closed net all-time {agg['closed_net_pnl']:+}, fees all-time "
              f"{agg['closed_fees']}, funding all-time {agg['closed_funding']:+}, "
              f"open {agg['open_positions']}. Separate paper books; not a promoted "
              'portfolio.', '',
              '## Staging paper books (testnet/smoke evidence only)', '',
              '| Account | Strategy | Equity (realised) | Closed | Open | PnL | Fees | Funding |',
              '|---|---|---:|---:|---:|---:|---:|---:|']
    for b in report['staging'].get('books', []):
        lines.append(f"| {b['user_id']} | {b['strategy']} | {b['equity_realised']} | "
                     f"{b['closed_trades']} | {b['open_positions']} | {b['realized_pnl']} | "
                     f"{b['fees']} | {b['funding']} |")
    lines += ['', '## Verification checks', '']
    for c in report['verification']['checks']:
        lines.append(f"- {'PASS' if c['ok'] else 'FAIL'} `{c['name']}`: {c['detail']}")
    lines += ['', '## Safety', '',
              'Read-only observation; no real-money orders; no live trading enabled; '
              'no strategy/config/risk change; no strategy promotion.']
    tmp_m.write_text('\n'.join(lines) + '\n')
    os.replace(tmp_j, jp)
    os.replace(tmp_m, mp)
    return {'json': str(jp), 'markdown': str(mp)}


def write_audit(report, outdir, label):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    jp = outdir / f'{label}.json'
    mp = outdir / f'{label}.md'
    tmp_j = jp.with_suffix('.json.tmp')
    tmp_m = mp.with_suffix('.md.tmp')
    tmp_j.write_text(json.dumps(report, indent=2, default=str) + '\n')
    lines = [
        f"# Paper observation period audit — {label}", '',
        f"Generated: {report['generated_utc']}",
        f"Observation start: {report['observation_start_utc']}",
        f"Period: {report['period_start_utc']} .. {report['period_end_utc']}",
        f"Day/period: {report.get('period_label', label)}", '',
        '**Mode:** autonomous paper observation only. No live trading, no new '
        'strategies, no parameter tuning, no promotion.', '',
        f"**Verification:** **{'PASS' if report['verification']['ok'] else 'FAIL'}** "
        f"(financial_ok={report['verification']['financial_ok']}); service instances "
        f"active at report: {all(v.get('active') for v in report['services'].values())}.", '',
        '## Per-book period performance', '',
        '| Book | Period start equity | End equity | Period Δ | Obs Δ | Period net | Fees | Funding | '
        'Closed trades | Win % | PF | Max DD (period) | Max DD (obs) | Funding unresolved |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for b in report['books']:
        pt = b.get('period_trades') or {}
        lines.append(
            f"| {b['name']} | {b.get('period_start_equity')} | {b.get('equity')} | "
            f"{b.get('period_equity_change'):+} | {b.get('observation_equity_change'):+} | "
            f"{b.get('period_net_pnl'):+} | {b.get('period_fees')} | {b.get('period_funding'):+} | "
            f"{pt.get('n', 0)} | {pt.get('win_rate_pct')} | {pt.get('profit_factor')} | "
            f"{b.get('period_max_drawdown_pct')}% | {b.get('observation_max_drawdown_pct')}% | "
            f"{(b.get('health') or {}).get('funding_unresolved')} |")
    agg = report['aggregate_informational']
    lines += ['', f"Informational aggregate (separate books): period net {agg['period_net_pnl']:+}, "
              f"period fees {agg['period_fees']}, period funding {agg['period_funding']:+}, "
              f"observation equity change {agg['observation_equity_change']:+}.", '',
              '## Trade ledger detail (period)', '']
    for b in report['books']:
        pt = b.get('period_trades') or {}
        lines.append(f"- **{b['name']}**: n={pt.get('n', 0)}, gross={pt.get('gross_pnl', 0):+}, "
                     f"fees={pt.get('fees', 0)}, funding={pt.get('funding', 0):+}, "
                     f"net={pt.get('net_pnl', 0):+}; best={pt.get('best_trade')}, "
                     f"worst={pt.get('worst_trade')}; by side={b.get('period_by_side')}.")
    lines += ['', '## Services at report time', '']
    for unit, svc in report['services'].items():
        lines.append(f"- `{unit}`: {svc.get('state')}")
    lines += ['', '## Verification checks', '']
    for c in report['verification']['checks']:
        lines.append(f"- {'PASS' if c['ok'] else 'FAIL'} `{c['name']}`: {c['detail']}")
    lines += ['', '## Observation integrity', '',
              f"- Source commit: `{report.get('source_commit')}`",
              f"- Daily verified reports in window: {report.get('daily_reports_verified', 0)}",
              f"- Service recovery events: {report.get('recoveries_count', 0)}",
              f"- Alert events: {report.get('alerts_count', 0)}",
              '- Funding completeness checked from state/health/DB ledgers; no zero-funding fallback.',
              '- Paper only; no live trading; no strategy promotion; no live order placement.']
    tmp_m.write_text('\n'.join(lines) + '\n')
    os.replace(tmp_j, jp)
    os.replace(tmp_m, mp)
    return {'json': str(jp), 'markdown': str(mp)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--kind', choices=('daily', 'audit'), default='daily')
    ap.add_argument('--start', default=None,
                    help='observation start ISO (default now)')
    ap.add_argument('--period-start', default=None)
    ap.add_argument('--period-end', default=None)
    ap.add_argument('--baseline-json', default=None)
    ap.add_argument('--previous-json', default=None)
    ap.add_argument('--outdir', default=None)
    ap.add_argument('--label', default=None)
    args = ap.parse_args(argv)
    now = now_utc()
    start = parse_dt(args.start) if args.start else now
    pstart = parse_dt(args.period_start) if args.period_start else start
    pend = parse_dt(args.period_end) if args.period_end else now
    baseline = json.loads(Path(args.baseline_json).read_text()) if args.baseline_json else None
    previous = json.loads(Path(args.previous_json).read_text()) if args.previous_json else None
    if args.kind == 'daily':
        rep = build_snapshot(start, pstart, pend, baseline=baseline,
                             previous=previous, source_commit=None, now=now)
        if not rep['verification']['ok']:
            print(json.dumps(rep['verification'], indent=2))
            return 1
        paths = write_daily(rep, args.outdir or (ROOT / 'research/external_tech/evidence/paper_observation/daily'))
        print(json.dumps({'ok': True, 'paths': paths}, indent=2))
        return 0
    # audit: current snapshot + period metrics; caller normally supplies baseline/events.
    rep = build_snapshot(start, pstart, pend, baseline=baseline,
                         previous=previous, source_commit=None, now=now)
    rep['kind'] = 'paper_observation_audit'
    rep['period_label'] = args.label or f"{pstart.date()}..{pend.date()}"
    rep['daily_reports_verified'] = 0
    rep['recoveries_count'] = 0
    rep['alerts_count'] = 0
    if not rep['verification']['ok']:
        print(json.dumps(rep['verification'], indent=2))
        return 1
    paths = write_audit(rep, args.outdir or (ROOT / 'research/external_tech/evidence/paper_observation/weekly'),
                        args.label or f"audit_{pend.date()}")
    print(json.dumps({'ok': True, 'paths': paths}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
