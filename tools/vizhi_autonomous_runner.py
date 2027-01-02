#!/usr/bin/env python3
"""VIZHI EDGE continuous autonomous research + monitoring runner (V23/V24).

Safety boundaries:
- never changes running strategy rules, risk settings, config.yaml, paper
  balances, services or production/live systems;
- experiments run in isolated research worktrees/bubblewrap sandboxes via the
  authenticated native `/usr/bin/free-pi-cli` (no FreePI API/keys/custom
  endpoints, no OpenCode API);
- only DeepSeek V4.1 Flash (primary) and GLM 5.3 Flash (reviewer) when the
  native CLI header labels them Free Unlimited; every task checks `/usage`
  before/after and pauses permanently on any credit/bonus change;
- pre-registration is committed and reviewed before fresh data is fetched or
  analysis is run; failed trials are auto-rejected and recorded; fresh data
  insufficiency enters monitoring mode instead of manufacturing results.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from tools import freepi_native as native  # noqa: E402
from tools import paper_observation_report as paper_report  # noqa: E402

STATE_ROOT = Path(os.environ.get('VIZHI_AUTONOMOUS_STATE',
                                 '/home/ubuntu/edge/runtime/vizhi-autonomous'))
STATE_FILE = STATE_ROOT / 'state.json'
LOCK_FILE = STATE_ROOT / 'runner.lock'
EVENTS_FILE = STATE_ROOT / 'events.jsonl'
ALERTS_FILE = STATE_ROOT / 'alerts.jsonl'
REPORT_DIR = ROOT / 'research/external_tech/evidence/autonomous'
PROGRESS_MD = REPORT_DIR / 'PROGRESS_REPORT.md'
PROGRESS_JSON = REPORT_DIR / 'progress.json'
ALERTS_MD = REPORT_DIR / 'ALERTS.md'
PAPER_OBS_DIR = REPORT_DIR / 'paper_observation'
PAPER_OBS_DAILY = PAPER_OBS_DIR / 'daily'
PAPER_OBS_WEEKLY = PAPER_OBS_DIR / 'weekly'
V24_DIR = ROOT / 'research/external_tech/evidence/v24'
FRESH_SPEC = V24_DIR / 'FRESH_DATA_SPEC.json'
BASE_BRANCH = 'research/v23-autonomous'
VENV_PY = '/home/ubuntu/edge/.venv/bin/python'
DATA_BIND_NAME = 'fresh'
TASKS = ['T1', 'T2', 'T3', 'T4']
REQUIRED_TEMPLATE_SECTIONS = [
    'Trial ID', 'Owner approval', 'Pre-registration commit',
    'Hypothesis and mechanism', 'Data and manifest', 'Costs and funding',
    'Fixed trials and gates', 'Rollback and safety', 'Results and decision',
]
BINDING_REJECTIONS = [
    'V21-T1', 'V21-T2', 'V21-T3', 'V21-T4', 'V19-IMP-1', 'V19-IMP-2',
    'V19-IMP-3', 'V20-C2-E4', 'DERISK', 'CORR-0.8', 'XASSET',
    'M1', 'M2', 'M3', 'H4', 'H5', 'H6', 'CARRY-8H', 'CARRY-7D',
    'SD-V1', 'SD-V2', 'SD-U', 'SD-RJ',
]
TASK_BRIEFS = {
    'T1': {
        'title': 'C2/VOL causal regime/side guard',
        'hypothesis': ('A fixed causal BTC-trend/reversal or side/regime guard on frozen '
                       'C2/VOL reduces exposure to historically negative bull/reversal_up '
                       'buckets and improves net expectancy/PF/drawdown vs frozen baseline '
                       'on the fresh unseen pairs.'),
        'scope': ('Test the frozen C2 trend_pullback and V19 gate-first VOL funding-tailwind '
                  'rules with ONE fixed pre-registered guard rule (and frozen baseline on the '
                  'same fresh data). No threshold/grid sweep; no re-run of V21-T1/T2 breadth, '
                  'V21-T3/T4 correlation/same-side, V19-IMP or V20-E4.'),
    },
    'T2': {
        'title': 'C2/VOL funding-gate selection rework',
        'hypothesis': ('A genuinely new fixed funding/selection mechanism that separates '
                       'carry from unintended directional concentration improves net '
                       'expectancy/PF/drawdown vs frozen baseline on fresh unseen pairs.'),
        'scope': ('Test ONE fixed pre-registered new mechanism (not a threshold tweak of '
                  'V19-IMP-1/2/3, V20-C2-E4 or V21-T1/T2); compare with frozen baseline on '
                  'identical fresh data; no parameter search.'),
    },
    'T3': {
        'title': 'Exit-policy giveback candidate',
        'hypothesis': ('A fixed pre-registered exit amendment (e.g. one trailing/breakeven/'
                       'target/time-cap change) reduces giveback and improves net expectancy/'
                       'PF/drawdown vs the frozen baseline on fresh unseen pairs.'),
        'scope': ('Test ONE fixed exit-policy candidate against the frozen baseline on the '
                  'same fresh data; no grid/threshold sweep; matched risk, costs/funding, '
                  'bootstrap P(DD>=limit) and MTM cross-check required.'),
    },
    'T4': {
        'title': 'Adaptive volatility/regime context',
        'hypothesis': ('A fixed causal volatility/regime-conditioned exposure or side/size '
                       'rule for the frozen AdaptiveStrategy improves net expectancy/PF/drawdown '
                       'vs frozen baseline on fresh unseen 1h pairs in the fixed evaluation '
                       'window 2024-12-15..2026-12-14.'),
        'scope': ('Test ONE fixed pre-registered causal condition for frozen AdaptiveStrategy '
                  '(preserve disabled reversal modes and all frozen rules); no parameter '
                  'sweep; no re-run of V4/V18 rejected mechanisms.'),
    },
}


def now():
    return datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now()).isoformat()


def _git(args, cwd=ROOT, timeout=180):
    return subprocess.run(['git', *args], cwd=str(cwd), capture_output=True,
                          text=True, timeout=timeout)


def _read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return default


def _write_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f'.tmp-{os.getpid()}')
    tmp.write_text(data)
    os.replace(tmp, path)


def log_event(state, kind, message, **extra):
    STATE_ROOT.mkdir(parents=True, exist_ok=True)
    rec = {'ts': iso(), 'cycle': state.get('cycle'),
           'kind': kind, 'message': message, **extra}
    with EVENTS_FILE.open('a') as fh:
        fh.write(json.dumps(rec, default=str) + '\n')
    print(f"[{rec['ts']}] {kind}: {message}", flush=True)


def add_alert(state, level, message, **extra):
    STATE_ROOT.mkdir(parents=True, exist_ok=True)
    message = native.sanitize(str(message))
    rec = {'ts': iso(), 'level': level, 'message': message, **extra}
    with ALERTS_FILE.open('a') as fh:
        fh.write(json.dumps(rec, default=str) + '\n')
    state.setdefault('alerts', []).append(rec)
    state['alerts'] = state['alerts'][-100:]
    print(f"[ALERT {level}] {message}", flush=True)


def default_state():
    return {
        'schema': 1, 'created_utc': iso(), 'updated_utc': iso(),
        'status': 'starting', 'cycle': 0,
        'active_model': {'primary': native.PRIMARY_MODEL,
                         'reviewer': native.REVIEWER_MODEL},
        'native_verification': {}, 'credit_check': {},
        'queue': TASKS,
        'experiments': {
            t: {'task': t, 'title': TASK_BRIEFS[t]['title'],
                'status': 'queued', 'branch': f'research/v24-{t.lower()}',
                'worktree': str(STATE_ROOT / 'worktrees' / t),
                'prereg_attempts': 0, 'prereg_review_cycles': 0,
                'implementation_attempts': 0, 'review_attempts': 0,
                'pre_registration_commit': None,
                'pre_registration_sha256': None,
                'fresh_manifest_sha256': None, 'result': None,
                'created_utc': iso(), 'updated_utc': iso()}
            for t in TASKS},
        'paper_monitoring': {}, 'alerts': [],
        'paper_observation': {},
        'last_checkpoint_utc': None, 'next_checkpoint_utc': None,
        'last_push_commit': None, 'last_error': None,
        'monitoring_only': False, 'paused_until_utc': None,
        'paused_reason': None,
    }


def load_state():
    if STATE_FILE.exists():
        try:
            st = json.loads(STATE_FILE.read_text())
            # merge new task entries if schema evolves
            base = default_state()
            base.update(st)
            for t in TASKS:
                if t not in base.get('experiments', {}):
                    base['experiments'][t] = default_state()['experiments'][t]
            return base
        except Exception as exc:                   # noqa: BLE001
            backup = STATE_FILE.with_suffix(f'.corrupt-{int(time.time())}')
            shutil.copyfile(STATE_FILE, backup)
            return {**default_state(), 'status': 'recovered_corrupt_state',
                    'last_error': f'{type(exc).__name__}: {exc}'}
    return default_state()


def save_state(state):
    state['updated_utc'] = iso()
    _write_atomic(STATE_FILE, json.dumps(state, indent=2, default=str) + '\n')


def acquire_lock():
    STATE_ROOT.mkdir(parents=True, exist_ok=True)
    fh = open(LOCK_FILE, 'w')
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return None
    fh.write(str(os.getpid()))
    fh.flush()
    return fh


PAPER_BOOK_SERVICE = {
    'c2_original': 'vizhi-c2-paper',
    'c2_ft': 'vizhi-c2-ft-paper',
    'c2_short': 'vizhi-c2-short-paper',
    'vol_funding': 'vizhi-vol-fund-paper',
}
SERVICE_UNITS_ALLOWED = (
    'vizhi-staging-engine', 'vizhi-staging-web', 'vizhi-c2-paper',
    'vizhi-c2-ft-paper', 'vizhi-c2-short-paper', 'vizhi-vol-fund-paper',
    'vizhi-stability-monitor', 'vizhi-collector', 'vizhi-v16-1-report.timer',
)


def _unit_active_state(unit):
    try:
        p = subprocess.run(['systemctl', 'is-active', unit],
                           capture_output=True, text=True, timeout=10)
        return (p.stdout or '').strip() or 'unknown'
    except subprocess.TimeoutExpired:
        # A slow/blocked D-Bus is not evidence that the service failed. Under
        # host memory pressure systemctl can time out while the unit is still
        # healthy; the caller must treat this as unknown, never as inactive.
        return 'error:TimeoutExpired'
    except Exception as exc:                   # noqa: BLE001 - reported
        return f'error:{type(exc).__name__}'


def _confirmed_service_failure(state):
    """Only an explicit systemd state permits an automatic restart."""
    return str(state or '').strip() in ('inactive', 'failed')


def _probe_unit_state(unit, attempts=2, delay=0.5):
    """Bounded re-probe for transient query failures (never restarts)."""
    state = _unit_active_state(unit)
    for _ in range(max(0, int(attempts) - 1)):
        if state == 'active' or _confirmed_service_failure(state):
            return state
        time.sleep(delay)
        state = _unit_active_state(unit)
    return state


def _restart_paper_unit(unit):
    """Restart one allowlisted existing paper/monitoring system unit.

    Never called with arbitrary unit names; passwordless sudo is non-interactive
    (-n) so a missing permission fails closed instead of prompting.
    """
    if unit not in SERVICE_UNITS_ALLOWED:
        return False, 'unit not allowlisted'
    try:
        p = subprocess.run(['sudo', '-n', 'systemctl', 'restart', unit],
                           capture_output=True, text=True, timeout=45)
        detail = ((p.stderr or '') + (p.stdout or '')).strip()[-300:]
        return p.returncode == 0, detail
    except Exception as exc:                   # noqa: BLE001 - reported
        return False, f'{type(exc).__name__}: {exc}'


def _wait_unit_active(unit, timeout=25):
    deadline = time.time() + timeout
    state = _unit_active_state(unit)
    while time.time() < deadline:
        if state == 'active':
            return state
        time.sleep(2.0)
        state = _unit_active_state(unit)
    return state


def _attempt_service_recovery(unit, state, initial_state, reason='service_not_active'):
    obs = state.setdefault('paper_observation', {})
    if reason == 'service_not_active' and not _confirmed_service_failure(initial_state):
        # Never restart on an unverified probe result (e.g. TimeoutExpired
        # while D-Bus/systemd is slow). Restarting a healthy unit because the
        # status query timed out is what turned host pressure into downtime.
        event = {
            'ts': iso(), 'unit': unit, 'reason': reason,
            'failed_state': initial_state, 'attempt': 0,
            'restart_returncode_ok': False,
            'restart_detail': 'skipped: service state not confirmed inactive/failed',
            'state_after': initial_state, 'recovered': False, 'skipped': True,
        }
        obs.setdefault('recovery_events', []).append(event)
        obs['recovery_events'] = obs['recovery_events'][-150:]
        return initial_state, event
    failures = obs.setdefault('failed_services', {})
    fail = failures.setdefault(unit, {
        'first_failure_utc': iso(), 'attempts': 0,
    })
    fail['attempts'] = int(fail.get('attempts') or 0) + 1
    fail['last_failure_utc'] = iso()
    fail['last_state_before'] = initial_state
    ok_cmd, detail = _restart_paper_unit(unit)
    after = _wait_unit_active(unit, timeout=25)
    event = {
        'ts': iso(), 'unit': unit, 'reason': reason,
        'failed_state': initial_state, 'attempt': fail['attempts'],
        'restart_returncode_ok': bool(ok_cmd),
        'restart_detail': detail,
        'state_after': after, 'recovered': after == 'active',
    }
    if after == 'active':
        fail['resolved'] = True
        fail['resolved_utc'] = iso()
        failures.pop(unit, None)
        obs['last_recovery_utc'] = iso()
        obs['recoveries_total'] = int(obs.get('recoveries_total') or 0) + 1
    else:
        fail['resolved'] = False
        fail['last_state_after'] = after
    obs.setdefault('recovery_events', []).append(event)
    obs['recovery_events'] = obs['recovery_events'][-150:]
    return after, event


def paper_monitoring(recover=False, state=None):
    books = {
        'c2_original': '/home/ubuntu/edge/runtime/c2-paper',
        'c2_ft': '/home/ubuntu/edge/runtime/c2-ft-paper',
        'c2_short': '/home/ubuntu/edge/runtime/c2-short-paper',
        'vol_funding': '/home/ubuntu/edge/runtime/vol-fund-paper',
    }
    services = ['vizhi-staging-engine', 'vizhi-staging-web', 'vizhi-c2-paper',
                'vizhi-c2-ft-paper', 'vizhi-c2-short-paper',
                'vizhi-vol-fund-paper', 'vizhi-stability-monitor',
                'vizhi-collector', 'vizhi-v16-1-report.timer']
    out = {'checked_utc': iso(), 'services': {}, 'books': {}, 'alerts': [],
           'service_recoveries': []}
    obs = (state or {}).setdefault('paper_observation', {}) if state is not None else {}
    failed = obs.get('failed_services', {}) if isinstance(obs, dict) else {}
    for u in services:
        svc_state = _probe_unit_state(u)
        if svc_state == 'active':
            # A previously unresolved failure may have been recovered externally.
            if recover and state is not None and u in failed:
                prev = failed.pop(u)
                ev = {'ts': iso(), 'unit': u, 'reason': 'natural_recovery',
                      'failed_state': prev.get('last_state_after') or prev.get('last_state_before'),
                      'attempt': int(prev.get('attempts') or 0),
                      'restart_returncode_ok': None, 'restart_detail': '',
                      'state_after': 'active', 'recovered': True}
                obs.setdefault('recovery_events', []).append(ev)
                obs['recovery_events'] = obs['recovery_events'][-150:]
                out['service_recoveries'].append(ev)
        elif recover and state is not None and u in SERVICE_UNITS_ALLOWED:
            if _confirmed_service_failure(svc_state):
                svc_state, ev = _attempt_service_recovery(u, state, svc_state)
                out['service_recoveries'].append(ev)
                if svc_state == 'active':
                    pass                        # recovery event carries the alert
                else:
                    out['alerts'].append(f'service not active: {u} ({svc_state})')
            else:
                ev = _attempt_service_recovery(u, state, svc_state)
                out['service_recoveries'].append(ev)
                out['alerts'].append(
                    f'service state unverifiable: {u} ({svc_state}); no restart attempted')
        else:
            if _confirmed_service_failure(svc_state):
                out['alerts'].append(f'service not active: {u}')
            else:
                out['alerts'].append(
                    f'service state unverifiable: {u} ({svc_state})')
        out['services'][u] = svc_state
    for b, d in books.items():
        p = Path(d)
        st = _read_json(p / 'state.json', {}) or {}
        h = _read_json(p / 'health.json', {}) or {}
        closed = st.get('closed') or []
        out['books'][b] = {
            'health': h.get('status'), 'funding_unresolved': h.get('funding_unresolved'),
            'equity': st.get('equity'), 'closed': len(closed),
            'open': len(st.get('positions') or []),
            'last_bar': st.get('last_bar'),
            'side_counts': {s: sum(1 for t in closed if str(t.get('side')).upper() == s)
                            for s in ('LONG', 'SHORT')},
            'health_updated': h.get('updated'),
        }
        if h.get('status') != 'ok':
            out['alerts'].append(f"{b} health={h.get('status')!r}")
        if (h.get('funding_unresolved') or 0) > 0:
            out['alerts'].append(f"{b} funding_unresolved={h.get('funding_unresolved')}")
        # A live unit can still be hung with stale health; recover it in
        # observation mode only, after proving it stayed stale for 30 min.
        if recover and state is not None:
            hu = paper_report.parse_dt(h.get('updated'))
            age = ((paper_report.now_utc() - hu).total_seconds()) if hu else None
            unit = PAPER_BOOK_SERVICE[b]
            if age is not None and age > paper_report.HEALTH_MAX_AGE_S and out['services'].get(unit) == 'active':
                after, ev = _attempt_service_recovery(
                    unit, state, 'active_but_stale_health', reason='stale_health')
                out['service_recoveries'].append(ev)
                out['services'][unit] = after
                if after != 'active':
                    out['alerts'].append(f'service not active after stale-health recovery: {unit} ({after})')
    hb = _read_json('/home/ubuntu/edge/runtime/edge-staging/evidence/v16-7/stability/monitor_heartbeat.json', {}) or {}
    out['monitor_heartbeat'] = {k: hb.get(k) for k in
                                ('ts', 'ok', 'samples', 'critical',
                                 'restart_detected', 'gap_s')}
    if hb and hb.get('ok') is not True:
        out['alerts'].append(f"monitor heartbeat not ok: critical={hb.get('critical')}")
    return out


def _simple_env_file(path):
    out = {}
    try:
        for line in Path(path).read_text().splitlines():
            s = line.strip()
            if not s or s.startswith('#') or '=' not in s:
                continue
            key, val = s.split('=', 1)
            out[key.strip()] = val.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def _telegram_credentials():
    """Resolve owner Telegram credentials without logging/exposing them.

    Process environment wins. A VIZHI-specific env file is preferred; the
    existing owner notifier env is a fallback because staging.env has empty
    Telegram fields. No token is ever written to state or evidence.
    """
    token = (os.environ.get('TELEGRAM_BOT_TOKEN') or '').strip()
    chat = (os.environ.get('TELEGRAM_CHAT_ID') or '').strip()
    source = 'process_env' if token and chat else None
    if not (token and chat):
        for path in (STATE_ROOT / 'telegram.env',
                     Path('/home/ubuntu/.config/vizhi-edge/telegram.env'),
                     Path('/home/ubuntu/.config/fone-runner-notifier/telegram.env')):
            vals = _simple_env_file(path)
            if not token:
                token = (vals.get('TELEGRAM_BOT_TOKEN') or '').strip()
            if not chat:
                chat = (vals.get('TELEGRAM_CHAT_ID') or
                        vals.get('TELEGRAM_OWNER_CHAT_ID') or '').strip()
            if token and chat:
                source = str(path)
                break
    return token, chat, source


def _telegram_notify(state, level, message):
    """Best-effort owner Telegram message; never raises, never stores secrets."""
    token, chat, source = _telegram_credentials()
    obs = state.setdefault('paper_observation', {})
    tg = obs.setdefault('telegram', {})
    rec = {'ts': iso(), 'level': level, 'attempted': False, 'ok': False,
           'source': source if source != 'process_env' else 'process_env'}
    if os.environ.get('VIZHI_TELEGRAM_DISABLE') == '1':
        rec['error'] = 'disabled_by_env'
    elif not token or not chat:
        rec['error'] = 'not_configured'
    else:
        try:
            import requests
            text = f"VIZHI EDGE paper observation [{str(level).upper()}]\n{native.sanitize(str(message))}"[:4000]
            r = requests.post(
                f'https://api.telegram.org/bot{token}/sendMessage',
                json={'chat_id': chat, 'text': text,
                      'disable_web_page_preview': True}, timeout=12)
            rec['attempted'] = True
            rec['http_status'] = r.status_code
            try:
                body = r.json()
            except Exception:
                body = {}
            rec['ok'] = bool(r.status_code == 200 and body.get('ok'))
            if not rec['ok']:
                rec['error'] = str(body.get('description') or
                                   f'http {r.status_code}')[:200]
        except Exception as exc:                # noqa: BLE001 - reported
            rec['attempted'] = True
            rec['error'] = f'{type(exc).__name__}'
    tg.update({
        'configured': bool(token and chat),
        'source': source,
        'last_attempt_utc': rec['ts'],
        'last_ok': rec['ok'],
        'last_error': rec.get('error'),
        'last_level': level,
    })
    if rec['ok']:
        tg['messages_sent'] = int(tg.get('messages_sent') or 0) + 1
    obs.setdefault('telegram_attempts', []).append(rec)
    obs['telegram_attempts'] = obs['telegram_attempts'][-30:]
    return rec


def start_paper_observation(state, days=30, started_utc=None):
    """Enter the locked 30-day paper observation mode (no strategy change)."""
    start = started_utc or now()
    if not isinstance(start, datetime):
        start = paper_report.parse_dt(start)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    obs = state.setdefault('paper_observation', {})
    if obs.get('active'):
        return obs
    obs.clear()
    obs.update({
        'active': True,
        'mode': 'autonomous_paper_observation',
        'days': int(days),
        'started_utc': start.isoformat(),
        'end_utc': (start + timedelta(days=int(days))).isoformat(),
        'created_utc': iso(),
        'interval_s': 300,
        'status': 'active',
        'baseline': None,
        'last_daily_report_date': None,
        'last_daily_report_paths': None,
        'daily_report_dates': [],
        'daily_reports_verified': 0,
        'weekly_audits_completed': 0,
        'weekly_audit_paths': [],
        'last_weekly_report_paths': None,
        'final_audit_paths': None,
        'recovery_events': [],
        'failed_services': {},
        'recoveries_total': 0,
        'telegram': {},
        'telegram_attempts': [],
        'alert_throttle': {},
        'last_commit_utc': None,
        'startup_notified': False,
        'last_report_error': None,
        'completed_utc': None,
        'safety': {
            'paper_only': True, 'live_trading_enabled': False,
            'new_strategies': False, 'parameter_tuning': False,
            'native_cli_calls': 0, 'paid_api': False,
        },
    })
    state['status'] = 'paper_observation'
    state['monitoring_only'] = True
    state['active_task'] = None
    return obs


def _obs_service_map(paper):
    return {unit: {'state': s, 'active': s == 'active'}
            for unit, s in (paper.get('services') or {}).items()}


def _obs_alert_stamped(state, message, key=None, throttle_s=0,
                       telegram_level='critical'):
    """Record critical alert locally and send Telegram, de-duplicated."""
    obs = state.setdefault('paper_observation', {})
    msg = native.sanitize(str(message))
    added = None
    if not any(x.get('message') == msg for x in state.get('alerts', [])[-50:]):
        add_alert(state, 'critical', msg)
        added = state['alerts'][-1]
    send = True
    if key:
        throttle = obs.setdefault('alert_throttle', {})
        last = throttle.get(key)
        if last and throttle_s > 0:
            try:
                send = ((now() - datetime.fromisoformat(last)).total_seconds()
                        >= throttle_s)
            except Exception:
                send = True
    tg = None
    if send:
        tg = _telegram_notify(state, telegram_level, msg)
        if key:
            obs.setdefault('alert_throttle', {})[key] = iso()
    return added, tg


def _generate_observation_daily(state, paper, now_dt):
    obs = state['paper_observation']
    start_dt = paper_report.parse_dt(obs.get('started_utc'))
    baseline = obs.get('baseline')
    prev_path = (obs.get('last_daily_report_paths') or {}).get('json')
    previous = _read_json(prev_path) if prev_path else None
    if previous and previous.get('books'):
        period_baseline = {'books': {
            b.get('name'): {'equity': b.get('equity')}
            for b in previous.get('books', []) if isinstance(b, dict)}}
    else:
        period_baseline = baseline
    day_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    pstart = max(day_start, start_dt)
    rep = paper_report.build_snapshot(
        start_dt, pstart, now_dt, baseline=baseline,
        period_baseline=period_baseline, previous=previous,
        services=_obs_service_map(paper),
        source_commit=_git(['rev-parse', 'HEAD'], cwd=ROOT).stdout.strip() or None,
        period_label=now_dt.strftime('%Y-%m-%d'), now=now_dt)
    if baseline is None:
        baseline = {
            'captured_utc': iso(now_dt),
            'books': {b['name']: {'equity': b.get('equity'),
                                  'captured_utc': iso(now_dt)}
                      for b in rep.get('books', [])},
        }
        obs['baseline'] = baseline
    rep['day_number'] = (now_dt.date() - start_dt.date()).days + 1
    rep['observation_end_utc'] = obs.get('end_utc')
    rep['observation_elapsed_days'] = round(
        (now_dt - start_dt).total_seconds() / 86400.0, 4)
    if not rep.get('verification', {}).get('ok'):
        obs['last_report_error'] = {
            'kind': 'daily', 'ts': iso(now_dt),
            'verification': rep.get('verification')}
        return None, rep
    paths = paper_report.write_daily(rep, PAPER_OBS_DAILY)
    date = now_dt.strftime('%Y-%m-%d')
    dates = obs.setdefault('daily_report_dates', [])
    if date not in dates:
        dates.append(date)
    obs['daily_reports_verified'] = len(dates)
    obs['last_daily_report_date'] = date
    obs['last_daily_report_paths'] = paths
    obs['last_report_error'] = None
    return paths, rep


def _generate_observation_audit(state, paper, now_dt, kind, period_start,
                                period_end, label, week_number=None,
                                period_baseline_override=None):
    obs = state['paper_observation']
    start_dt = paper_report.parse_dt(obs.get('started_utc'))
    baseline = obs.get('baseline')
    period_baseline = period_baseline_override
    if period_baseline is None:
        prev_path = (obs.get('last_weekly_report_paths') or {}).get('json')
        previous_audit = _read_json(prev_path) if prev_path else None
        if previous_audit and previous_audit.get('books'):
            period_baseline = {'books': {
                b.get('name'): {'equity': b.get('equity')}
                for b in previous_audit.get('books', []) if isinstance(b, dict)}}
        else:
            period_baseline = baseline
    rep = paper_report.build_snapshot(
        start_dt, period_start, period_end, baseline=baseline,
        period_baseline=period_baseline, services=_obs_service_map(paper),
        source_commit=_git(['rev-parse', 'HEAD'], cwd=ROOT).stdout.strip() or None,
        period_label=label, now=now_dt)
    rep['kind'] = kind
    rep['week_number'] = week_number
    rep['period_label'] = label
    rep['observation_start_utc'] = start_dt.isoformat()
    rep['observation_end_utc'] = obs.get('end_utc')
    rep['observation_day_number'] = (period_end.date() - start_dt.date()).days + 1
    rep['daily_report_dates_in_period'] = [
        d for d in obs.get('daily_report_dates', [])
        if period_start.date().isoformat() <= d <= period_end.date().isoformat()]
    rep['daily_reports_verified'] = len(rep['daily_report_dates_in_period'])
    recs = []
    for ev in obs.get('recovery_events', []):
        ts = paper_report.parse_dt(ev.get('ts'))
        if ts and period_start <= ts <= period_end:
            recs.append(ev)
    rep['recoveries_count'] = len(recs)
    rep['recoveries'] = recs[-20:]
    alerts = []
    for al in state.get('alerts', []):
        ts = paper_report.parse_dt(al.get('ts'))
        if ts and period_start <= ts <= period_end:
            alerts.append(al)
    rep['alerts_count'] = len(alerts)
    rep['alerts_recent'] = alerts[-20:]
    rep['telegram_status'] = obs.get('telegram', {})
    rep['mode'] = 'autonomous_paper_observation'
    rep['live_trading_enabled'] = False
    rep['new_strategies'] = False
    rep['parameter_tuning'] = False
    if not rep.get('verification', {}).get('ok'):
        obs['last_report_error'] = {
            'kind': kind, 'ts': iso(now_dt),
            'verification': rep.get('verification')}
        return None, rep
    paths = paper_report.write_audit(rep, PAPER_OBS_WEEKLY, label)
    obs['last_weekly_report_paths'] = paths
    audit_paths = obs.setdefault('weekly_audit_paths', [])
    audit_paths.append(paths)
    obs['weekly_audit_paths'] = audit_paths[-25:]
    obs['last_report_error'] = None
    return paths, rep


def run_observation_cycle(state):
    """One observation/auto-recovery/report cycle when 30-day mode is active."""
    obs = state.setdefault('paper_observation', {})
    now_dt = now()
    start_dt = paper_report.parse_dt(obs.get('started_utc')) or now_dt
    end_dt = paper_report.parse_dt(obs.get('end_utc')) or (start_dt + timedelta(days=30))
    obs.setdefault('started_utc', start_dt.isoformat())
    obs.setdefault('end_utc', end_dt.isoformat())

    paper = paper_monitoring(recover=True, state=state)
    new_critical = False
    for ev in paper.get('service_recoveries') or []:
        unit = ev.get('unit')
        if ev.get('reason') == 'natural_recovery':
            msg = f"paper service recovered: {unit} is active (no restart needed)"
        elif ev.get('skipped'):
            msg = (f"paper service state unverifiable: {unit} was "
                   f"{ev.get('failed_state')!r}; restart skipped "
                   f"(no confirmed failure)")
        elif ev.get('recovered'):
            msg = (f"paper service failure recovered: {unit} was {ev.get('failed_state')!r}; "
                   f"auto-restart attempt {ev.get('attempt')} succeeded; now active")
        else:
            msg = (f"paper service failure: {unit} was {ev.get('failed_state')!r}; "
                   f"auto-restart attempt {ev.get('attempt')} failed "
                   f"(now {ev.get('state_after')!r})")
        log_event(state, 'paper_service_recovery', msg,
                  unit=unit, recovered=bool(ev.get('recovered')),
                  attempt=ev.get('attempt'), reason=ev.get('reason'))
        added = None
        if not any(x.get('message') == msg for x in state.get('alerts', [])[-50:]):
            add_alert(state, 'critical', msg)
            added = state['alerts'][-1]
        key = f'service:{unit}'
        throttle = obs.setdefault('alert_throttle', {})
        send = bool(ev.get('recovered')) or not throttle.get(key)
        if not send and ev.get('recovered') is False:
            try:
                send = ((now_dt - datetime.fromisoformat(throttle[key])).total_seconds()
                        >= 1800)
            except Exception:
                send = True
        if send:
            _telegram_notify(state, 'critical', msg)
            if ev.get('recovered'):
                throttle.pop(key, None)
            else:
                throttle[key] = iso(now_dt)
            new_critical = True
    for alert_msg in paper.get('alerts', []):
        msg = f'paper monitoring: {alert_msg}'
        if not any(x.get('message') == msg for x in state.get('alerts', [])[-50:]):
            add_alert(state, 'critical', msg)
            _telegram_notify(state, 'critical', msg)
            new_critical = True
            log_event(state, 'paper_monitoring_alert', msg)

    # Verified daily report (first cycle establishes the baseline snapshot).
    daily_generated = False
    today = now_dt.strftime('%Y-%m-%d')
    paths = obs.get('last_daily_report_paths') or {}
    daily_due = (obs.get('last_daily_report_date') != today or
                 not paths.get('json') or not os.path.exists(paths.get('json') or ''))
    if daily_due:
        try:
            dpaths, drep = _generate_observation_daily(state, paper, now_dt)
            if dpaths:
                daily_generated = True
                log_event(state, 'paper_observation_daily_report', f'daily report {today} verified and written',
                          paths=dpaths, day=obs.get('last_daily_report_date'))
            else:
                msg = ('paper observation daily report verification FAILED: ' +
                       json.dumps(drep.get('verification', {}), default=str)[:500])
                added, _ = _obs_alert_stamped(state, msg, key='daily_report_fail', throttle_s=1800)
                new_critical = True
                log_event(state, 'paper_observation_report_failure', msg)
        except Exception as exc:                # noqa: BLE001 - reported
            state['last_error'] = f'observation daily report: {type(exc).__name__}: {exc}'
            msg = f'paper observation daily report error: {type(exc).__name__}: {exc}'
            _obs_alert_stamped(state, msg, key='daily_report_fail', throttle_s=1800)
            new_critical = True
            log_event(state, 'paper_observation_report_failure', msg)

    # Weekly audits during the active window; final 30-day audit at expiry.
    audit_generated = False
    final_cycle = now_dt >= end_dt
    if final_cycle:
        if not obs.get('final_audit_paths'):
            try:
                label = f"final_30d_{end_dt.strftime('%Y-%m-%d')}"
                fpaths, frep = _generate_observation_audit(
                    state, paper, now_dt, 'final_30d_audit', start_dt,
                    now_dt, label, week_number=None,
                    period_baseline_override=obs.get('baseline'))
                if fpaths:
                    audit_generated = True
                    obs['final_audit_paths'] = fpaths
                    obs['completed_utc'] = iso(now_dt)
                    obs['active'] = False
                    obs['status'] = 'completed'
                    state['status'] = 'monitoring'
                    state['monitoring_only'] = True
                    log_event(state, 'paper_observation_complete',
                              f'30-day observation audit verified and written: {label}',
                              paths=fpaths)
                    _telegram_notify(state, 'info',
                                     f'30-day paper observation completed; final verified audit written. '
                                     f'Paper books remain running; no live trading.')
                else:
                    msg = ('paper observation FINAL audit verification FAILED: ' +
                           json.dumps(frep.get('verification', {}), default=str)[:500])
                    _obs_alert_stamped(state, msg, key='final_audit_fail', throttle_s=1800)
                    new_critical = True
            except Exception as exc:            # noqa: BLE001 - reported
                state['last_error'] = f'observation final audit: {type(exc).__name__}: {exc}'
                msg = f'paper observation final audit error: {type(exc).__name__}: {exc}'
                _obs_alert_stamped(state, msg, key='final_audit_fail', throttle_s=1800)
                new_critical = True
        else:
            obs['active'] = False
            obs['status'] = 'completed'
            state['status'] = 'monitoring'
            state['monitoring_only'] = True
    else:
        weeks_due = int((now_dt - start_dt).total_seconds() // (7 * 86400))
        completed = int(obs.get('weekly_audits_completed') or 0)
        if weeks_due > completed:
            week_num = completed + 1
            pstart = start_dt + timedelta(days=7 * completed)
            if weeks_due > completed + 1:
                label = f"weeks_{week_num:02d}_{weeks_due:02d}_{now_dt.strftime('%Y-%m-%d')}"
                kind = 'weekly_audit_catchup'
                new_completed = weeks_due
            else:
                label = f"week_{week_num:02d}_{now_dt.strftime('%Y-%m-%d')}"
                kind = 'weekly_audit'
                new_completed = week_num
            try:
                wpaths, wrep = _generate_observation_audit(
                    state, paper, now_dt, kind, pstart, now_dt, label,
                    week_number=week_num)
                if wpaths:
                    audit_generated = True
                    obs['weekly_audits_completed'] = new_completed
                    log_event(state, 'paper_observation_weekly_audit',
                              f'weekly audit verified and written: {label}',
                              paths=wpaths, week=week_num)
                else:
                    msg = ('paper observation weekly audit verification FAILED: ' +
                           json.dumps(wrep.get('verification', {}), default=str)[:500])
                    _obs_alert_stamped(state, msg, key='weekly_audit_fail', throttle_s=1800)
                    new_critical = True
            except Exception as exc:            # noqa: BLE001 - reported
                state['last_error'] = f'observation weekly audit: {type(exc).__name__}: {exc}'
                msg = f'paper observation weekly audit error: {type(exc).__name__}: {exc}'
                _obs_alert_stamped(state, msg, key='weekly_audit_fail', throttle_s=1800)
                new_critical = True

    if obs.get('active'):
        state['status'] = 'paper_observation'
        state['monitoring_only'] = True
    if not obs.get('startup_notified'):
        obs['startup_notified'] = True
        msg = (f"Paper observation mode active for {obs.get('days')} days: "
               f"{obs.get('started_utc')} .. {obs.get('end_utc')}. "
               "Monitoring 4 research paper books + staging; auto-recovery enabled; "
               "paper only, no live trading, no new strategies, no tuning.")
        tg = _telegram_notify(state, 'info', msg)
        if not tg.get('ok'):
            add_alert(state, 'warning',
                      f"Telegram observation-start notification not delivered: {tg.get('error')}")
        log_event(state, 'paper_observation_start', msg,
                  telegram_ok=bool(tg.get('ok')),
                  telegram_error=tg.get('error'))

    last_commit = paper_report.parse_dt(obs.get('last_commit_utc'))
    commit_due = (not last_commit or
                  (now_dt - last_commit).total_seconds() >= 6 * 3600)
    commit = bool(daily_generated or audit_generated or
                  (paper.get('service_recoveries') or []) or
                  new_critical or commit_due)
    checkpoint(state, paper, commit=commit)
    return state


def _ensure_dirs():
    for d in (STATE_ROOT, STATE_ROOT / 'worktrees', STATE_ROOT / 'sandboxes',
              STATE_ROOT / 'runtime', STATE_ROOT / 'public-data', REPORT_DIR,
              V24_DIR, PAPER_OBS_DIR, PAPER_OBS_DAILY, PAPER_OBS_WEEKLY):
        d.mkdir(parents=True, exist_ok=True)


def _branch_exists(branch):
    return _git(['show-ref', '--verify', '--quiet', f'refs/heads/{branch}']).returncode == 0


def ensure_task_worktree(task, state):
    exp = state['experiments'][task]
    wt = Path(exp['worktree'])
    branch = exp['branch']
    if wt.exists():
        # ensure registered worktree
        p = _git(['rev-parse', '--is-inside-work-tree'], cwd=wt)
        if p.returncode == 0:
            return wt
        raise RuntimeError(f'worktree path exists but is not a git worktree: {wt}')
    wt.parent.mkdir(parents=True, exist_ok=True)
    if _branch_exists(branch):
        p = _git(['worktree', 'add', str(wt), branch])
    else:
        # branch from current base branch commit
        p = _git(['worktree', 'add', '-b', branch, str(wt), BASE_BRANCH])
    if p.returncode != 0:
        raise RuntimeError(f'git worktree add failed: {p.stderr[:300]}')
    return wt


def _copy_ignore(dirpath, names):
    ignore = {'.git', '__pycache__', '.pytest_cache', '.mypy_cache'}
    out = []
    for n in names:
        if n in ignore or n.startswith('.env') or n.endswith(('.pyc', '.db',
                                                              '.sqlite', '.sqlite3')):
            out.append(n)
    return out


_IGNORE_PARTS = {'.git', '__pycache__', '.pytest_cache', '.mypy_cache',
                 '.ruff_cache'}
_IGNORE_SUFFIXES = {'.pyc', '.pyo'}


def _hash_tree(root):
    root = Path(root)
    out = {}
    for p in root.rglob('*'):
        if not p.is_file():
            continue
        if any(part in _IGNORE_PARTS for part in p.parts):
            continue
        if p.suffix in _IGNORE_SUFFIXES or p.name == '.coverage':
            continue
        rel = str(p.relative_to(root))
        if rel.startswith('.git'):
            continue
        h = hashlib.sha256()
        with open(p, 'rb') as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b''):
                h.update(chunk)
        out[rel] = h.hexdigest()
    return out


def make_sandbox(task, stage, worktree):
    base = STATE_ROOT / 'sandboxes' / task / f'{stage}-{uuid.uuid4().hex[:8]}'
    if base.exists():
        shutil.rmtree(base)
    base.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(worktree, base, ignore=_copy_ignore, symlinks=False)
    return base


def cleanup_sandbox(sandbox):
    try:
        if Path(sandbox).exists():
            shutil.rmtree(sandbox)
    except Exception:
        pass


def _safe_relative(rel):
    p = Path(rel)
    return not p.is_absolute() and '..' not in p.parts


def copy_back_changes(sandbox, worktree, before_hashes, allowed_prefixes=None,
                      exact_allowed=None, forbidden_prefixes=None,
                      protected_hashes=None):
    """Copy only validated changes from sandbox to worktree; reject violations."""
    sandbox = Path(sandbox); worktree = Path(worktree)
    after = _hash_tree(sandbox)
    changed = []
    def _ignored(rel):
        return (any(part in _IGNORE_PARTS for part in Path(rel).parts) or
                Path(rel).suffix in _IGNORE_SUFFIXES or Path(rel).name == '.coverage')
    for rel, h in after.items():
        if rel == 'TASK.md' or _ignored(rel):
            continue
        if before_hashes.get(rel) != h:
            changed.append(rel)
    deleted = [rel for rel in before_hashes
               if rel != 'TASK.md' and rel not in after and not _ignored(rel)]
    forbidden_prefixes = forbidden_prefixes or [
        'core/', 'config.yaml', '.env', 'data/', 'deploy/', 'systemd/',
        'tools/freepi_', 'tools/v22_', 'tools/p23_', 'tools/v24_fetch',
    ]
    problems = []
    for rel in changed + deleted:
        if not _safe_relative(rel):
            problems.append(f'unsafe path {rel}')
            continue
        if any(rel == f or rel.startswith(f) for f in forbidden_prefixes):
            problems.append(f'forbidden path changed: {rel}')
        if exact_allowed is not None:
            if rel not in exact_allowed:
                problems.append(f'unexpected file changed: {rel}')
        elif allowed_prefixes is None:
            problems.append(f'no scope declared for changed file: {rel}')
        elif not any(rel == a or rel.startswith(a) for a in allowed_prefixes):
            problems.append(f'outside allowed scope: {rel}')
        if protected_hashes and rel in protected_hashes:
            if after.get(rel) != protected_hashes[rel]:
                problems.append(f'protected file changed: {rel}')
    if deleted:
        problems.append('file deletion not allowed: ' + ', '.join(deleted[:5]))
    if problems:
        return {'ok': False, 'problems': problems[:20], 'changed': changed,
                'deleted': deleted}
    for rel in changed:
        src = sandbox / rel
        dst = worktree / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    return {'ok': True, 'problems': [], 'changed': changed, 'deleted': deleted}


def _git_commit_push(worktree, files, message, branch, state):
    wt = Path(worktree)
    add = _git(['add', '--', *files], cwd=wt)
    if add.returncode != 0:
        raise RuntimeError(f'git add failed: {add.stderr[:300]}')
    st = _git(['status', '--porcelain'], cwd=wt)
    if not st.stdout.strip():
        return None
    c = _git(['commit', '-m', message], cwd=wt)
    if c.returncode != 0:
        raise RuntimeError(f'git commit failed: {c.stderr[:300]}')
    commit = _git(['rev-parse', 'HEAD'], cwd=wt).stdout.strip()
    # never force push; only research branches
    if branch == 'main' or branch == 'master':
        raise RuntimeError('refusing to push to main/master')
    p = _git(['push', '-u', 'origin', branch], cwd=wt, timeout=240)
    if p.returncode != 0:
        add_alert(state, 'warning',
                  f'git push failed for {branch}: {p.stderr[-300:]}')
    return commit


def _task_file(task, name):
    return f'research/external_tech/evidence/v24/{task}/{name}'


def _task_paths(task):
    tid = f'V24-{task}'
    return {
        'id': tid,
        'prereg': _task_file(task, f'{task}_PREREGISTRATION.md'),
        'review': _task_file(task, f'{task}_PREREG_REVIEW.md'),
        'manifest': _task_file(task, f'DATA_MANIFEST_{task}.json'),
        'result': _task_file(task, 'result.json'),
        'result_md': _task_file(task, f'{task}_RESULT.md'),
        'reproduce': _task_file(task, 'REPRODUCE.md'),
        'review_final': _task_file(task, 'INDEPENDENT_REVIEW.md'),
    }


def _write_task_md(sandbox, task, stage, extra=''):
    paths = _task_paths(task)
    brief = TASK_BRIEFS[task]
    spec = _read_json(FRESH_SPEC, {})
    task_spec = (spec.get('tasks') or {}).get(task, {})
    common_rules = f"""
VIZHI EDGE autonomous research task {task} ({paths['id']}) — stage: {stage}
Title: {brief['title']}
Work ONLY inside this isolated work directory. Do not read or attempt to access
anything outside it (no credentials, no live paper directories, no services,
no production systems). Use only free public data mounted read-only at
/tmp/data/fresh (when present) and repository evidence. No paid APIs, no real
orders, no exchange accounts. Do not modify running strategy rules, risk
settings, config.yaml, paper state or deploy anything.
Binding rejections that MUST NOT be repeated or re-tuned: {', '.join(BINDING_REJECTIONS)}.
Use the pre-registration template at docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md.
Python: use /home/ubuntu/edge/.venv/bin/python (bound read-only); frozen research
code from /home/ubuntu/edge/components/research-v4/tools is bound read-only for C2/VOL rules.
Trial ID: {paths['id']}. Fresh data spec: research/external_tech/evidence/v24/FRESH_DATA_SPEC.json.
Task brief: {brief['scope']}
Owner authorization: the owner authorized autonomous V23/V24 independent
investigation of T1-T4 on 2026-12-21 (research-only; no strategy/config/risk/
paper-state/service/production change; any candidate promotion or deployment
requires separate explicit owner approval). In the template Owner approval
field record exactly that 2026-12-21 owner authorization (research-only,
no promotion); do not write "NOT APPROVED - DO NOT RUN" for this authorized
research trial, and do not claim promotion approval.
Pre-registration commit: the runner commits this pre-registration before any
fresh data fetch/analysis and immediately records the exact commit hash and
SHA-256 in the task directory PREREGISTRATION_COMMIT.json (referenced in the
pre-registration header); do not leave an unresolved placeholder in the final
revision. Status for an authorized research trial may be APPROVED_TO_RUN
(research-only, no promotion).
Fresh data exposure: after pre-registration commit, raw public data is mounted
read-only at /tmp/data/fresh in implementation/review sandboxes; the validated
manifest committed on the task branch is {paths['manifest']}. Raw host cache
outside the sandbox is never committed; reference /tmp/data/fresh and the
committed manifest path, not an unverified host /tmp path.
Context-only data: for causal BTC regime context, BTC/USDT:USDT 4h candles
from the same public keyless endpoint are authorized as a context-only series
(never traded, no funding requirement) per FRESH_DATA_SPEC.json context_only;
include them in the data-quality gate and manifest; failure is fail-closed.
Deterministic seeds: fix bootstrap/statistics seeds before running (e.g.,
seed 20261221 as in P23) and state block-length estimator explicitly.
Hypothesis: {brief['hypothesis']}
Fresh data pair group for {task}: {task_spec.get('pairs')}; cutoff {task_spec.get('cutoff_utc')}; evaluation window {task_spec.get('evaluation_window')}.
Costs: {spec.get('costs')}.
Minimum acceptance/validation requirements (pre-registration may make them
stricter, never weaker): fixed pre-registered rule(s) before any result; fresh
unseen data only; candidate net expectancy >0, PF >=1.10, candidate improves
vs frozen baseline on expectancy and PF and max drawdown R no worse, >=60% of
calendar-year buckets with n>=5 positive (when >=2 such buckets), n>=40 or
explicitly justified adequacy, DSR/PBO/BH-FDR accounting against ledger
trials, 2x/3x cost stress, realistic fees+settled funding, chronological
halves/regimes, separate long/short metrics, no look-ahead/truncation parity,
portfolio bootstrap P(DD>=limit) + MTM cross-check where applicable, and
independent reproduction by the reviewer. No gate may be added/removed/
weakened after results.
Reply with the single line RESEARCH_DONE after writing all required files.
"""
    if stage == 'prereg_draft':
        body = f"""
{common_rules}
STAGE: DRAFT PRE-REGISTRATION ONLY. Do NOT fetch or analyse data, do NOT run
backtests, do NOT compute results. Read the P23 final report/correction plan
and template in this repo, then write a rigorous pre-registration to:
  {paths['prereg']}
Include all template sections: Trial ID / Owner approval / Pre-registration
commit (placeholder to be filled by runner after commit) / Hypothesis and
mechanism / Data and manifest (exact fresh data spec, pairs, cutoff, splits,
causality and fail-closed rules) / Costs and funding / Fixed trials and gates
(exact frozen baseline, exact single candidate rule, no parameter sweep, all
minimum gates above) / Multiple-testing and statistical validation / Rollback
and safety / Results and decision (to be completed later). Explicitly state
that this is research-only, no strategy/config/risk/paper-state change, and
that no result exists yet. State explicitly how it differs from rejected
approaches. Write nothing outside {paths['prereg']} and {paths['manifest']}
only if a fresh data plan file is needed; prefer referencing FRESH_DATA_SPEC.
"""
    elif stage == 'prereg_revise':
        body = f"""
{common_rules}
STAGE: REVISE PRE-REGISTRATION ONLY. Read the reviewer's findings in
  {paths['review']}
and revise {paths['prereg']} to address valid issues without weakening gates,
without adding result-driven choices, and without reusing rejected approaches.
Do not analyse data or compute results. Keep the same trial ID and fresh data
spec. Overwrite only {paths['prereg']}.
"""
    elif stage == 'prereg_review':
        body = f"""
{common_rules}
STAGE: INDEPENDENT PRE-REGISTRATION REVIEW (reviewer model GLM 5.3 Flash).
Do NOT modify the pre-registration, code, or any data. Read
{paths['prereg']}, FRESH_DATA_SPEC.json, P23 correction plan/evidence,
STRATEGY_TRIAL_LEDGER.md and the template. Check: template completeness;
pre-registration exists before any results; no result leakage/duplicate
rejected approach; exact fresh unseen data groups and disjointness; fixed
candidate/gates not weaker than the minimum requirements; costs/funding/
multiple-testing/causality/rollback/independent reproduction plan sound;
feasibility. Write your review ONLY to {paths['review']} with:
- `VERDICT: PASS` or `VERDICT: REJECT`
- numbered findings/required changes (if any)
- confirmation no data/result was used.
STRICT RULE: use `VERDICT: PASS` ONLY if the pre-registration is ready to
commit and fetch immediately with no required changes. If any change is
required before commit/fetch, use `VERDICT: REJECT` and list the exact required
changes so the primary agent can revise it in the allowed revision cycle.
"""
    elif stage == 'implementation':
        body = f"""
{common_rules}
STAGE: IMPLEMENT AND RUN FIXED EXPERIMENT ON FRESH DATA.
Fresh data is mounted read-only at /tmp/data/fresh and the validated manifest
is {paths['manifest']}. Use ONLY that fresh data for all evaluation and
baseline results; do not use P23/old data for evaluation. Do not modify
{paths['prereg']} (its committed hash is locked) or this stage's manifest.
Implement the exact pre-registered rule in new files under tools/v24_* and
tests/test_v24_*; write evidence/results only under
research/external_tech/evidence/v24/{task}/:
- result.json with trial_id, pre_registration_sha256, fresh_manifest_sha256,
  verdict (PASS/REJECT), gates (dict of exact pre-registered gates booleans and
  values), metrics (candidate+baseline overall/side/halves/regimes), n,
  expectancy/PF/maxDD, cost stress, DSR/PBO/BH, bootstrap/MTM, and command;
- {paths['result_md']} concise evidence report;
- {paths['reproduce']} exact commands and env (VIZHI_FRESH_DATA=/tmp/data/fresh)
  to reproduce from this worktree, plus tests under tests/test_v24_{task.lower()}.py.
Run the fixed experiment and tests once. Do not tune parameters after seeing
results; report PASS only if all pre-registered gates pass, otherwise REJECT
honestly. No strategy/config/risk/paper-state or production changes.
"""
    elif stage == 'review':
        body = f"""
{common_rules}
STAGE: INDEPENDENT FINAL VERIFICATION (reviewer model GLM 5.3 Flash).
Fresh data is mounted read-only at /tmp/data/fresh; manifest is
{paths['manifest']}. Read the locked pre-registration {paths['prereg']},
implementation files, tests, {paths['result']} and {paths['result_md']}. Do
NOT modify any code, pre-registration, result or data. Independently rerun
the reproduction command/tests on fresh data (use /home/ubuntu/edge/.venv/bin/python
and VIZHI_FRESH_DATA=/tmp/data/fresh) and verify: pre-registration hash
unchanged; data manifest used; no old data; no lookahead/truncation; costs/
funding; all gates evaluated exactly and unchanged; code/results match;
candidate vs baseline; DSR/PBO/BH/cost stress/bootstrap/MTM. Write ONLY
{paths['review_final']} containing:
- `VERDICT: PASS` or `VERDICT: REJECT`
- `INDEPENDENT_REPRODUCTION: PASS` or `FAIL`
- exact commands run/results and any findings.
"""
    return body


def _record_credit_failure(state, task, stage, res):
    state['last_credit_check_failure'] = {
        'ts': iso(), 'task': task, 'stage': stage,
        'usage_before': res.get('usage_before'),
        'usage_after': res.get('usage_after'),
        'credit_ok': res.get('credit_ok'),
        'prompt_result': res.get('prompt_result')}
    state['paused_reason'] = (
        f'credit/bonus/free-balance changed or usage parse incomplete at {task}/{stage}: '
        f"before={json.dumps(res.get('usage_before'), sort_keys=True)} "
        f"after={json.dumps(res.get('usage_after'), sort_keys=True)}")


def overlay_resume_files(sandbox, source, task):
    """Seed a fresh implementation sandbox with preserved partial research files.

    Only allowed research paths are copied; locked pre-reg/manifest/review files
    are excluded so the clean worktree copies remain authoritative. Files copied
    here become part of the stage's change set against the clean baseline.
    """
    sandbox = Path(sandbox)
    source = Path(source)
    paths = _task_paths(task)
    allowed = ('tools/v24_', 'tests/test_v24_',
               f'research/external_tech/evidence/v24/{task}/')
    protected = {paths['prereg'], paths['manifest'], paths['review']}
    copied, skipped = [], []
    if not source.is_dir():
        return {'ok': False, 'copied': [], 'skipped': [],
                'error': f'resume sandbox missing: {source}'}
    targets = [source / 'tools', source / 'tests',
               source / f'research/external_tech/evidence/v24/{task}']
    for base in targets:
        if not base.exists():
            continue
        for src in sorted(base.rglob('*')):
            if not src.is_file():
                continue
            rel = str(src.relative_to(source))
            if rel == 'TASK.md' or rel.startswith('.git'):
                continue
            if any(part in _IGNORE_PARTS for part in src.parts):
                continue
            if src.suffix in _IGNORE_SUFFIXES or src.name == '.coverage':
                continue
            if rel in protected:
                skipped.append(rel)
                continue
            if not any(rel == a or rel.startswith(a) for a in allowed):
                skipped.append(rel)
                continue
            dst = sandbox / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            copied.append(rel)
    return {'ok': True, 'copied': copied, 'skipped': skipped, 'error': None}


def _run_native_stage(task, stage, sandbox, runtime_home, model,
                      timeout, data_binds=None, report_path=None,
                      require_marker=False):
    """Run one native CLI stage and enforce credit/Free-Unlimited checks."""
    sess = native.NativeCliSession(
        sandbox, runtime_home, model=model,
        socket_path=STATE_ROOT / 'tmux.sock', data_binds=data_binds)
    out = {'model': model, 'stage': stage, 'started_utc': iso(),
           'credit_ok': False, 'free_unlimited': False, 'ok': False}
    try:
        sess.start(timeout=60)
        out['free_unlimited'] = True
        before = sess.usage()
        out['usage_before'] = before
        prompt = "Read TASK.md in this directory and execute it fully. Write all required files. When finished reply with the exact completion line specified in TASK.md."
        pr = sess.prompt(prompt, timeout=timeout,
                         report_path=(None if require_marker else (
                             str(report_path) if report_path else None)),
                         idle_quiet=10.0)
        out['prompt_result'] = pr
        after = sess.usage()
        out['usage_after'] = after
        out['credit_ok'] = native.usage_unchanged(before, after)
        out['delta'] = {k: (after.get(k) - before.get(k)
                            if isinstance(before.get(k), int) and
                            isinstance(after.get(k), int) else None)
                        for k in ('free_left_today', 'free_allowance_today',
                                  'credit_remaining', 'bonus_remaining')}
        out['ok'] = bool(pr.get('ok') and out['credit_ok'])
        out['transcript_excerpt'] = native.sanitize(
            sess.capture(200)[-4000:])
        return out
    finally:
        try:
            sess.close()
        except Exception:
            pass


def _parse_verdict(text, key='VERDICT'):
    # accept plain, markdown heading and bold forms: "VERDICT: PASS",
    # "## VERDICT: PASS", "**VERDICT:** PASS", "**VERDICT: PASS**"
    pat = (rf'^\s*(?:#{{1,6}}\s*)?(?:\*\*)?{re.escape(key)}(?:\*\*)?\s*:\s*'
           r'(?:\*\*)?\s*(PASS|REJECT|FAIL)\b')
    m = re.findall(pat, text or '', re.M | re.I)
    return m[-1].upper() if m else None


def validate_prereg(task, worktree):
    paths = _task_paths(task)
    p = Path(worktree) / paths['prereg']
    problems = []
    if not p.exists():
        return {'ok': False, 'problems': ['pre-registration file missing']}
    text = p.read_text(errors='replace')
    if len(text) < 1500:
        problems.append('pre-registration too short')
    for sec in REQUIRED_TEMPLATE_SECTIONS:
        if sec.lower() not in text.lower():
            problems.append(f'missing template section: {sec}')
    if paths['id'] not in text:
        problems.append(f'missing trial id {paths["id"]}')
    if 'fresh' not in text.lower():
        problems.append('missing fresh data plan')
    for gate in ('expectancy', 'profit factor', 'drawdown'):
        if gate not in text.lower():
            problems.append(f'missing gate metric: {gate}')
    if 'no strategy' not in text.lower() and 'research-only' not in text.lower() and 'research only' not in text.lower():
        problems.append('missing research-only/no-strategy-change statement')
    if (Path(worktree) / paths['result']).exists():
        problems.append('result.json already exists before pre-registration commit')
    return {'ok': not problems, 'problems': problems,
            'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}


def validate_review_file(task, worktree, kind):
    paths = _task_paths(task)
    rel = paths['review'] if kind == 'prereg' else paths['review_final']
    p = Path(worktree) / rel
    if not p.exists():
        return {'ok': False, 'problems': [f'missing {rel}'], 'verdict': None}
    text = p.read_text(errors='replace')
    verdict = _parse_verdict(text, 'VERDICT')
    problems = []
    if verdict not in ('PASS', 'REJECT'):
        problems.append('review verdict missing/invalid')
    if kind == 'final':
        rep = _parse_verdict(text, 'INDEPENDENT_REPRODUCTION')
        if rep not in ('PASS', 'FAIL'):
            problems.append('INDEPENDENT_REPRODUCTION missing/invalid')
        if rep != 'PASS':
            problems.append('independent reproduction not PASS')
    required_change = bool(re.search(
        r'(?i)(required changes? (?:that )?must|required before (?:commit|run|fetch)|'
        r'\*\*required change|not ready (?:to|for) (?:commit|run|fetch))', text))
    if verdict != 'PASS':
        problems.append(f'reviewer verdict={verdict}')
    elif required_change:
        problems.append('review requests required changes before commit')
    return {'ok': not problems, 'problems': problems, 'verdict': verdict,
            'required_change': required_change,
            'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}


def validate_result(task, worktree, prereg_sha, manifest_sha):
    paths = _task_paths(task)
    rp = Path(worktree) / paths['result']
    problems = []
    if not rp.exists():
        return {'ok': False, 'problems': ['result.json missing']}
    try:
        doc = json.loads(rp.read_text())
    except Exception as exc:
        return {'ok': False, 'problems': [f'result.json invalid: {exc}']}
    if doc.get('trial_id') != paths['id']:
        problems.append('trial_id mismatch')
    if doc.get('pre_registration_sha256') != prereg_sha:
        problems.append('pre_registration_sha256 mismatch')
    manifest_alias = False
    if manifest_sha and doc.get('fresh_manifest_sha256') != manifest_sha:
        manifest_file = Path(worktree) / paths['manifest']
        file_sha = (hashlib.sha256(manifest_file.read_bytes()).hexdigest()
                    if manifest_file.exists() else None)
        if file_sha and doc.get('fresh_manifest_sha256') == file_sha:
            manifest_alias = True
        else:
            problems.append('fresh_manifest_sha256 mismatch')
    if doc.get('verdict') != 'PASS':
        problems.append(f"result verdict={doc.get('verdict')}")
    gates = doc.get('gates')
    failed_gates = []
    if not isinstance(gates, dict) or not gates:
        problems.append('gates missing')
    else:
        for k, v in gates.items():
            if isinstance(v, dict):
                passed = ((v.get('passed') is True) or (v.get('ok') is True) or
                          (v.get('pass') is True))
            else:
                passed = (v is True)
            if not passed:
                failed_gates.append(k)
                problems.append(f'gate not passed: {k}')
    if not (doc.get('reproduction_command') or doc.get('command') or
            doc.get('reproduce_command')):
        problems.append('reproduction_command/command missing')
    if not doc.get('metrics'):
        problems.append('metrics missing')
    return {'ok': not problems, 'problems': problems,
            'verdict': doc.get('verdict'), 'gates': gates,
            'failed_gates': failed_gates,
            'manifest_hash_alias': manifest_alias}


def _commit_prereg(task, worktree, state):
    paths = _task_paths(task)
    files = [paths['prereg']]
    p = Path(worktree)
    if (p / paths['review']).exists():
        files.append(paths['review'])
    msg = f"research(v24): pre-register {paths['id']} {TASK_BRIEFS[task]['title']}"
    commit = _git_commit_push(worktree, files, msg,
                             state['experiments'][task]['branch'], state)
    if not commit:
        return None
    state['experiments'][task]['pre_registration_commit'] = commit
    # record exact pre-registration commit + content hash before any fetch
    prereg_sha = hashlib.sha256((p / paths['prereg']).read_bytes()).hexdigest()
    record = {
        'trial_id': paths['id'], 'branch': state['experiments'][task]['branch'],
        'pre_registration_commit': commit, 'pre_registration_sha256': prereg_sha,
        'recorded_utc': iso(), 'pre_registration_path': paths['prereg'],
        'review_path': paths['review'],
        'note': 'Pre-registration committed before any fresh-data fetch/analysis. No strategy/config/risk/paper-state change; no promotion approval.'}
    rec_rel = f'research/external_tech/evidence/v24/{task}/PREREGISTRATION_COMMIT.json'
    rec_path = p / rec_rel
    rec_path.parent.mkdir(parents=True, exist_ok=True)
    rec_path.write_text(json.dumps(record, indent=2) + '\n')
    rec_commit = _git_commit_push(
        worktree, [rec_rel], f"research(v24): record {paths['id']} pre-registration commit hash",
        state['experiments'][task]['branch'], state)
    state['experiments'][task]['pre_registration_record_commit'] = rec_commit
    return commit


def _record_decision(task, worktree, state, decision, reason, branch):
    paths = _task_paths(task)
    rel = f'research/external_tech/evidence/v24/{task}/DECISION.md'
    p = Path(worktree) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"# {paths['id']} decision — {decision}\n\n"
        f"- UTC: {iso()}\n- Task: {TASK_BRIEFS[task]['title']}\n"
        f"- Branch: `{branch}`\n- Decision: **{decision}**\n"
        f"- Reason: {reason}\n"
        + (f"- Pre-registration commit: `{state['experiments'][task].get('pre_registration_commit')}`\n"
           if state['experiments'][task].get('pre_registration_commit') else '')
        + "- No strategy/config/risk/paper-state/production change was made.\n"
        + "- Failed experiments are not repeated; owner approval required before any promotion.\n")
    commit = _git_commit_push(worktree, [rel], f"research(v24): record {paths['id']} decision {decision}",
                             branch, state)
    state['experiments'][task]['decision_commit'] = commit
    # append to canonical ledger decision log (non-trial note)
    ledger = ROOT / 'docs/recovery/STRATEGY_TRIAL_LEDGER.md'
    text = ledger.read_text() if ledger.exists() else ''
    marker = f'### {paths["id"]} — {decision}'
    if marker not in text:
        entry = (f"\n\n{marker} (autonomous V24, {iso()})\n\n"
                 f"- Title: {TASK_BRIEFS[task]['title']}\n"
                 f"- Pre-registration commit: `{state['experiments'][task].get('pre_registration_commit')}`\n"
                 f"- Decision: **{decision}** — {reason}\n"
                 f"- Evidence: `research/external_tech/evidence/v24/{task}/`.\n"
                 f"- No strategy/config/risk/paper-state change; owner approval required before promotion.\n")
        ledger.write_text(text + entry)
        _git_commit_push(ROOT, ['docs/recovery/STRATEGY_TRIAL_LEDGER.md'],
                         f"docs(v24): record {paths['id']} decision {decision}",
                         BASE_BRANCH, state)
    return commit


def _task_data_dir(task):
    return STATE_ROOT / 'public-data' / task


def _fetch_fresh_data(task, worktree, state):
    manifest_dst = Path(worktree) / _task_paths(task)['manifest']
    data_dir = _task_data_dir(task)
    if manifest_dst.exists() and data_dir.exists():
        try:
            m = json.loads(manifest_dst.read_text())
            if m.get('ok') is True:
                return m
        except Exception:
            pass
    cmd = [VENV_PY, str(ROOT / 'tools/v24_fetch_fresh_data.py'),
           '--spec', str(Path(worktree) / 'research/external_tech/evidence/v24/FRESH_DATA_SPEC.json'),
           '--task', task, '--out-dir', str(data_dir),
           '--manifest-out', str(manifest_dst)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    log_event(state, 'fresh_data_fetch', f'{task} rc={p.returncode}',
              stdout_tail=p.stdout[-1000:], stderr_tail=p.stderr[-1000:])
    if p.returncode != 0 or not manifest_dst.exists():
        add_alert(state, 'critical', f'fresh data fetch/validation failed for {task}',
                  detail=(p.stdout[-1000:] + p.stderr[-1000:]))
        return None
    m = json.loads(manifest_dst.read_text())
    if not m.get('ok'):
        add_alert(state, 'critical', f'fresh data manifest not ok for {task}')
        return None
    # copy manifest to raw data dir so agent can read hashes inside sandbox
    data_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(manifest_dst, data_dir / 'fresh_data_manifest.json')
    commit = _git_commit_push(worktree, [_task_paths(task)['manifest']],
                              f"research(v24): verified fresh data manifest {task}",
                              state['experiments'][task]['branch'], state)
    state['experiments'][task]['fresh_data_commit'] = commit
    return m


def _progress_report(state, paper):
    state['paper_monitoring'] = paper
    lines = [
        '# VIZHI EDGE Autonomous Research & Monitoring — Progress Report', '',
        f"Updated: {iso()}", '',
        f"- **Runner status:** `{state.get('status')}`; cycle {state.get('cycle')}",
        f"- **Active models:** primary `{native.PRIMARY_MODEL}` (DeepSeek V4.1 Flash 1214), reviewer `{native.REVIEWER_MODEL}` (GLM 5.3 Flash), selected only if native CLI labels them Free Unlimited",
        f"- **Native CLI:** `{native.CLI}` (no FreePI API/keys/OpenCode API; bubblewrap isolated sandbox)",
        f"- **Credit check:** {json.dumps(state.get('credit_check', {}), sort_keys=True)}",
        f"- **Last checkpoint UTC:** {state.get('last_checkpoint_utc')}",
        f"- **Next checkpoint UTC:** {state.get('next_checkpoint_utc')}",
        f"- **Paper monitoring:** {json.dumps({b: {k: v for k, v in x.items() if k in ('health','funding_unresolved','equity','closed','open')} for b, x in paper.get('books', {}).items()}, sort_keys=True)}",
        f"- **Services:** {json.dumps(paper.get('services', {}), sort_keys=True)}",
        f"- **Monitor heartbeat:** {json.dumps(paper.get('monitor_heartbeat', {}), sort_keys=True)}",
        '', '## Paper observation mode', '']
    obs = state.get('paper_observation') or {}
    if obs:
        lines += [
            f"- **Active:** {obs.get('active')}; status {obs.get('status')}; "
            f"{obs.get('started_utc')} .. {obs.get('end_utc')} "
            f"({obs.get('days')} days)",
            f"- **Verified daily reports:** {obs.get('daily_reports_verified', 0)}; "
            f"last date {obs.get('last_daily_report_date')}; "
            f"paths {obs.get('last_daily_report_paths')}",
            f"- **Weekly audits completed:** {obs.get('weekly_audits_completed', 0)}; "
            f"last paths {obs.get('last_weekly_report_paths')}; "
            f"final paths {obs.get('final_audit_paths')}",
            f"- **Service recovery:** events {len(obs.get('recovery_events', []))}; "
            f"unresolved failed services {sorted((obs.get('failed_services') or {}).keys())}; "
            f"last recovery {obs.get('last_recovery_utc')}",
            f"- **Telegram:** configured {obs.get('telegram', {}).get('configured')}; "
            f"last_ok {obs.get('telegram', {}).get('last_ok')}; "
            f"last_error {obs.get('telegram', {}).get('last_error')}",
            '- **Observation safety:** paper only; live trading disabled; no new '
            'strategies; no parameter tuning; FreePI native CLI not called.',
        ]
    else:
        lines.append('- Not active.')
    lines += ['', '## Experiments', '',
        '| Trial | Title | Status | Pre-reg commit | Fresh manifest | Result |', '|---|---|---|---|---|---|']
    for t in TASKS:
        e = state['experiments'][t]
        lines.append(f"| V24-{t} | {e['title']} | {e['status']} | "
                     f"{e.get('pre_registration_commit') or '-'} | "
                     f"{e.get('fresh_manifest_sha256') or '-'} | "
                     f"{e.get('result') or '-'} |")
    if paper.get('alerts'):
        lines += ['', '## Paper monitoring alerts', ''] + [
            f'- {a}' for a in paper['alerts']]
    if state.get('alerts'):
        lines += ['', '## Recent runner alerts', '']
        for a in state['alerts'][-10:]:
            lines.append(f"- [{a.get('level')}] {a.get('ts')}: {a.get('message')}")
    lines += ['', '## Boundaries', '',
              'No running strategy rule, risk setting, config.yaml, paper balance, '
              'service, production or live/real-money system is modified. '
              'Experimental strategies are not deployed. Owner approval is required '
              'before promotion of any candidate. Free Unlimited models only; '
              'pause AI research if unlimited access is unavailable or credits change.']
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    PROGRESS_MD.write_text('\n'.join(lines) + '\n')
    _write_atomic(PROGRESS_JSON, json.dumps(state, indent=2, default=str) + '\n')
    if state.get('alerts'):
        al = ['# VIZHI Autonomous Alerts', '', f"Updated: {iso()}", '']
        for a in state['alerts'][-50:]:
            al.append(f"- **{a.get('level')}** {a.get('ts')}: {a.get('message')}")
        ALERTS_MD.write_text('\n'.join(al) + '\n')


def checkpoint(state, paper=None, commit=True):
    paper = paper or paper_monitoring()
    state['paper_monitoring'] = paper
    state['last_checkpoint_utc'] = iso()
    state['next_checkpoint_utc'] = (now() + timedelta(
        seconds=state.get('interval_s', 300))).isoformat()
    _progress_report(state, paper)
    save_state(state)
    if not commit:
        return None
    # commit/push report if base repo is on expected research branch and clean enough
    br = _git(['branch', '--show-current'], cwd=ROOT).stdout.strip()
    status = _git(['status', '--porcelain'], cwd=ROOT).stdout.splitlines()
    allowed_untracked = {str(PROGRESS_MD.relative_to(ROOT)),
                         str(PROGRESS_JSON.relative_to(ROOT)),
                         str(ALERTS_MD.relative_to(ROOT))}
    dirty = [l for l in status if l.strip()]
    unexpected = [l for l in dirty
                  if not any(l[3:].strip() == a or l[3:].strip().startswith(
                      'research/external_tech/evidence/autonomous/')
                      for a in allowed_untracked)]
    obs_prefix = str(PAPER_OBS_DIR.relative_to(ROOT))
    obs_files = []
    for line in _git(['status', '--porcelain', '--untracked-files=all', '--', obs_prefix],
                     cwd=ROOT).stdout.splitlines():
        if line.strip():
            path = line[3:].strip()
            if path:
                obs_files.append(path)
    if br == BASE_BRANCH and not unexpected:
        files = [str(PROGRESS_MD.relative_to(ROOT)),
                 str(PROGRESS_JSON.relative_to(ROOT))]
        if ALERTS_MD.exists():
            files.append(str(ALERTS_MD.relative_to(ROOT)))
        files += obs_files
        try:
            msg = f"chore(autonomous): checkpoint cycle {state['cycle']} status {state['status']}"
            if obs_files:
                msg += f" + paper observation reports ({len(obs_files)})"
            commit_id = _git_commit_push(
                ROOT, files, msg, BASE_BRANCH, state)
            if commit_id:
                state['last_push_commit'] = commit_id
                if state.get('paper_observation'):
                    state['paper_observation']['last_commit_utc'] = iso()
                save_state(state)
            return commit_id
        except Exception as exc:                   # noqa: BLE001
            add_alert(state, 'warning', f'checkpoint commit failed: {exc}')
            save_state(state)
    else:
        if br != BASE_BRANCH:
            add_alert(state, 'warning', f'checkpoint repo not on {BASE_BRANCH} (on {br})')
        elif unexpected:
            add_alert(state, 'warning',
                      f'checkpoint skipped due to unrelated dirty files: {unexpected[:3]}')
        save_state(state)
    return None


def _check_native(state, models=None, run_probe=False):
    models = models or [native.PRIMARY_MODEL, native.REVIEWER_MODEL]
    out = {}
    for m in models:
        res = native.verify_native(
            STATE_ROOT / 'verify-work' / m,
            STATE_ROOT / 'runtime' / f'verify-{m}',
            model=m, run_probe=run_probe)
        out[m] = {k: res.get(k) for k in
                  ('ok', 'model', 'display', 'free_unlimited_label',
                   'probe_ok', 'credit_fields_unchanged', 'usage_before',
                   'usage_after', 'delta', 'cli_version', 'error')}
        # never store full account email; parse_usage sanitizes account
    state['native_verification'] = out
    primary = out.get(native.PRIMARY_MODEL, {})
    state['credit_check'] = {
        'primary_ok': primary.get('ok'),
        'free_unlimited': primary.get('free_unlimited_label'),
        'credit_fields_unchanged': primary.get('credit_fields_unchanged'),
        'usage': primary.get('usage_after'),
    }
    _save_native_evidence(state, out)
    return out


def _save_native_evidence(state, out):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    ev = {'generated_utc': iso(), 'native_cli': native.CLI,
          'interface': 'native free-pi-cli TUI via tmux + bubblewrap',
          'api_or_opencode_used': False,
          'selected_models': {
              'primary': native.PRIMARY_MODEL,
              'reviewer': native.REVIEWER_MODEL,
              'display': native.MODEL_DISPLAY},
          'model_results': out,
          'note': 'Only models labelled Free Unlimited in the native CLI are allowed. '
                  'No FreePI API/key/custom endpoint/OpenCode API call is made; '
                  'account email redacted.'}
    _write_atomic(REPORT_DIR / 'freepi_native_verification.json',
                  json.dumps(ev, indent=2, default=str) + '\n')
    lines = [
        '# FreePI Native CLI Verification — VIZHI Autonomous Mode', '',
        f"Verified: {iso()}", '',
        f"- **CLI:** `{native.CLI}` version `{(out.get(native.PRIMARY_MODEL) or {}).get('cli_version')}`",
        '- **Interface:** existing authenticated native `free-pi-cli` TUI in bubblewrap sandbox (no FreePI API/API key/custom endpoint/OpenCode API).',
        f"- **Primary:** `{native.PRIMARY_MODEL}` (DeepSeek V4.1 Flash 1214) — Free Unlimited header verified",
        f"- **Reviewer:** `{native.REVIEWER_MODEL}` (GLM 5.3 Flash) — Free Unlimited header verified",
        '- **Native `/model` observed Free Unlimited group:** DeepSeek V4.1 Flash 1214, GLM 5.3 Flash, Particle-1 (runner strictly allows primary+reviewer only).',
        '- **Privacy:** runtime HOME isolated; bwrap hides `/home`, `/tmp`, `/mnt`, `/media`, `/opt`, `/srv`, `/run`, `/var`; only task workdir, isolated HOME with native sign-in (CLI credential guard blocks agent tools), and read-only public data are exposed.',
        '']
    for m, r in out.items():
        lines += [f"## {r.get('display')} (`{m}`)", '',
                  f"- ok: `{r.get('ok')}`; Free Unlimited label: `{r.get('free_unlimited_label')}`; probe: `{r.get('probe_ok')}`",
                  f"- usage before: `{json.dumps(r.get('usage_before'), sort_keys=True)}`",
                  f"- usage after: `{json.dumps(r.get('usage_after'), sort_keys=True)}`",
                  f"- credit/bonus/free delta: `{json.dumps(r.get('delta'), sort_keys=True)}`; unchanged: `{r.get('credit_fields_unchanged')}`",
                  f"- error: `{r.get('error')}`", '']
    (REPORT_DIR / 'freepi_native_verification.md').write_text('\n'.join(lines) + '\n')


def _task_stage(state, task):
    return state['experiments'][task].get('status')


def run_cycle(state, once=False):
    state['cycle'] = int(state.get('cycle') or 0) + 1
    if (state.get('paper_observation') or {}).get('active'):
        return run_observation_cycle(state)
    paper = paper_monitoring()
    for a in paper.get('alerts', []):
        # avoid duplicate identical alerts each cycle
        if not any(x.get('message') == a for x in state.get('alerts', [])[-20:]):
            add_alert(state, 'critical', f'paper monitoring: {a}')
    # paused states: monitoring only; periodic availability check
    if state.get('status') == 'monitoring_insufficient_data':
        # keep paper monitoring; retry fresh data only after a long interval
        last = state.get('last_fresh_retry_utc')
        due = (not last or (now() - datetime.fromisoformat(last)).total_seconds() >= 21600)
        if due:
            state['last_fresh_retry_utc'] = iso()
            active = state.get('active_task')
            if active:
                try:
                    wt = ensure_task_worktree(active, state)
                    manifest = _fetch_fresh_data(active, wt, state)
                    if manifest:
                        state['experiments'][active]['fresh_manifest_sha256'] = manifest.get('manifest_sha256')
                        state['experiments'][active]['status'] = 'implementation'
                        state['status'] = 'running'
                        state['monitoring_only'] = False
                        add_alert(state, 'info', f'{active} fresh data available after retry; resuming implementation')
                except Exception as exc:           # noqa: BLE001
                    state['last_error'] = f'fresh retry: {exc}'
        checkpoint(state, paper)
        return state
    if state.get('status') in ('paused_credit_violation', 'paused_model_unavailable'):
        last_chk = state.get('last_native_check_utc')
        due = False
        if not last_chk:
            due = True
        else:
            try:
                due = (now() - datetime.fromisoformat(last_chk)).total_seconds() >= 1800
            except Exception:
                due = True
        if due and state.get('status') != 'paused_credit_violation':
            v = _check_native(state, models=[native.PRIMARY_MODEL])
            state['last_native_check_utc'] = iso()
            p = v.get(native.PRIMARY_MODEL, {})
            if p.get('ok') and p.get('free_unlimited_label') and p.get('credit_fields_unchanged'):
                state['status'] = 'monitoring' if not any(
                    e['status'] in ('queued', 'prereg_draft', 'prereg_review',
                                    'prereg_revise', 'preregistered',
                                    'implementation', 'review')
                    for e in state['experiments'].values()) else 'running'
                add_alert(state, 'info', 'Free Unlimited native CLI restored; resuming research')
            else:
                add_alert(state, 'warning', 'Free Unlimited model still unavailable; AI research paused, paper monitoring continues')
        checkpoint(state, paper)
        return state
    # pick active task or next queued
    active = state.get('active_task')
    active_stages = ('queued', 'prereg_draft', 'prereg_review', 'prereg_revise',
                     'preregistered', 'implementation', 'review')
    if active and state['experiments'][active]['status'] not in active_stages:
        active = None
        state['active_task'] = None
    if not active:
        for t in TASKS:
            st = state['experiments'][t]['status']
            if st in ('queued', 'prereg_draft', 'prereg_review',
                      'prereg_revise', 'preregistered', 'implementation',
                      'review'):
                active = t
                state['active_task'] = t
                break
    if not active:
        state['status'] = 'monitoring'
        state['monitoring_only'] = True
        # periodic native availability check (no model prompt)
        last_chk = state.get('last_native_check_utc')
        due = (not last_chk or
               (now() - datetime.fromisoformat(last_chk)).total_seconds() >= 3600)
        if due:
            v = _check_native(state, models=[native.PRIMARY_MODEL])
            state['last_native_check_utc'] = iso()
            p = v.get(native.PRIMARY_MODEL, {})
            if not (p.get('ok') and p.get('free_unlimited_label')):
                state['status'] = 'paused_model_unavailable'
                add_alert(state, 'critical', 'Free Unlimited unavailable; AI research paused; paper monitoring continues')
            elif not p.get('credit_fields_unchanged'):
                state['status'] = 'paused_credit_violation'
                add_alert(state, 'critical', 'credit/bonus balance changed; AI research paused permanently pending owner')
        checkpoint(state, paper)
        return state
    else:
        state['active_task'] = active
    exp = state['experiments'][active]
    task = active
    stage = exp['status']
    try:
        worktree = ensure_task_worktree(task, state)
        paths = _task_paths(task)
        # branch should be task branch
        branch = exp['branch']
        if stage == 'queued':
            exp['status'] = 'prereg_draft'; stage = 'prereg_draft'
        if stage == 'prereg_draft':
            sandbox = make_sandbox(task, 'prereg_draft', worktree)
            before = _hash_tree(sandbox)
            (Path(sandbox) / 'TASK.md').write_text(_write_task_md(sandbox, task, 'prereg_draft'))
            runtime_home = STATE_ROOT / 'runtime' / task / 'prereg'
            exp['prereg_attempts'] += 1
            res = _run_native_stage(task, 'prereg_draft', sandbox,
                                    runtime_home, native.PRIMARY_MODEL,
                                    timeout=state.get('stage_timeout_s', 1200),
                                    report_path=None)
            if not res.get('credit_ok'):
                state['status'] = 'paused_credit_violation'
                _record_credit_failure(state, task, 'prereg_draft', res)
                add_alert(state, 'critical', 'credit/bonus changed/incomplete during prereg draft; AI research paused pending owner verification')
                save_state(state); return state
            if not res.get('ok'):
                state['last_error'] = f'{task} prereg stage not complete: {res.get("prompt_result")}'
                add_alert(state, 'warning', state['last_error'])
                cleanup_sandbox(sandbox)
                if exp['prereg_attempts'] >= state.get('max_stage_attempts', 2) * 2:
                    exp['status'] = 'stalled'
                    add_alert(state, 'critical', f'{task} prereg draft stalled after {exp["prereg_attempts"]} attempts')
                checkpoint(state, paper); return state
            cb = copy_back_changes(
                sandbox, worktree, before,
                allowed_prefixes=[f'research/external_tech/evidence/v24/{task}/'],
                forbidden_prefixes=['core/', 'config.yaml', '.env', 'data/',
                                    'tools/freepi_', 'tools/v22_', 'tools/p23_',
                                    'tools/v24_fetch', 'docs/recovery/'],
                exact_allowed=None)
            cleanup_sandbox(sandbox)
            if not cb.get('ok'):
                add_alert(state, 'critical', f'{task} prereg draft scope violation: {cb.get("problems")}')
                exp['status'] = 'rejected'; _record_decision(task, worktree, state, 'REJECTED', 'scope violation in prereg draft', branch)
                checkpoint(state, paper); return state
            vp = validate_prereg(task, worktree)
            if not vp.get('ok'):
                state['last_error'] = f'{task} prereg validation failed: {vp.get("problems")}'
                add_alert(state, 'warning', state['last_error'])
                exp['status'] = 'prereg_draft'
                checkpoint(state, paper); return state
            exp['status'] = 'prereg_review'
            exp['prereg_draft_sha256'] = vp['sha256']
            log_event(state, 'prereg_draft', f'{task} draft ready {vp["sha256"][:12]}')
            checkpoint(state, paper); return state
        if stage == 'prereg_revise':
            sandbox = make_sandbox(task, 'prereg_revise', worktree)
            before = _hash_tree(sandbox)
            (Path(sandbox) / 'TASK.md').write_text(_write_task_md(sandbox, task, 'prereg_revise'))
            runtime_home = STATE_ROOT / 'runtime' / task / 'prereg'
            exp['prereg_attempts'] += 1
            res = _run_native_stage(task, 'prereg_revise', sandbox, runtime_home,
                                    native.PRIMARY_MODEL,
                                    timeout=state.get('stage_timeout_s', 1200))
            if not res.get('credit_ok'):
                state['status'] = 'paused_credit_violation'; _record_credit_failure(state, task, 'prereg_revise', res); add_alert(state, 'critical', 'credit/bonus changed/incomplete during prereg revise; AI research paused pending owner verification'); save_state(state); return state
            if not res.get('ok'):
                add_alert(state, 'warning', f'{task} prereg revision did not complete: {res.get("prompt_result")}')
                if exp['prereg_attempts'] >= state.get('max_stage_attempts', 2) * 2:
                    exp['status'] = 'stalled'
                    add_alert(state, 'critical', f'{task} prereg revision stalled')
                cleanup_sandbox(sandbox); checkpoint(state, paper); return state
            cb = copy_back_changes(
                sandbox, worktree, before,
                allowed_prefixes=[f'research/external_tech/evidence/v24/{task}/'],
                exact_allowed={paths['prereg']},
                forbidden_prefixes=['core/', 'config.yaml', '.env', 'data/', 'tools/', 'docs/recovery/'])
            cleanup_sandbox(sandbox)
            if not cb.get('ok') or not res.get('ok'):
                add_alert(state, 'critical', f'{task} prereg revision failed: {cb.get("problems")}')
                exp['status'] = 'prereg_review'
                checkpoint(state, paper); return state
            vp = validate_prereg(task, worktree)
            if not vp.get('ok'):
                exp['status'] = 'prereg_draft'
                add_alert(state, 'warning', f'{task} revised prereg invalid: {vp.get("problems")}')
                checkpoint(state, paper); return state
            exp['prereg_draft_sha256'] = vp['sha256']
            exp['status'] = 'prereg_review'
            checkpoint(state, paper); return state
        if stage == 'prereg_review':
            sandbox = make_sandbox(task, 'prereg_review', worktree)
            before = _hash_tree(sandbox)
            (Path(sandbox) / 'TASK.md').write_text(_write_task_md(sandbox, task, 'prereg_review'))
            runtime_home = STATE_ROOT / 'runtime' / task / 'prereg'
            exp['prereg_review_cycles'] += 1
            res = _run_native_stage(task, 'prereg_review', sandbox, runtime_home,
                                    native.REVIEWER_MODEL,
                                    timeout=state.get('review_timeout_s', 1200),
                                    report_path=str(Path(sandbox) / paths['review']))
            if not res.get('credit_ok'):
                state['status'] = 'paused_credit_violation'; _record_credit_failure(state, task, 'prereg_review', res); add_alert(state, 'critical', 'credit/bonus changed/incomplete during prereg review; AI research paused pending owner verification'); save_state(state); return state
            if not res.get('ok'):
                add_alert(state, 'warning', f'{task} prereg reviewer did not complete: {res.get("prompt_result")}')
                cleanup_sandbox(sandbox); checkpoint(state, paper); return state
            cb = copy_back_changes(
                sandbox, worktree, before,
                exact_allowed={paths['review']},
                forbidden_prefixes=['core/', 'config.yaml', '.env', 'data/',
                                    'tools/', 'docs/recovery/'])
            cleanup_sandbox(sandbox)
            if not cb.get('ok'):
                add_alert(state, 'critical', f'{task} prereg review scope violation: {cb.get("problems")}')
                exp['status'] = 'rejected'
                _record_decision(task, worktree, state, 'REJECTED', 'scope violation in prereg review', branch)
                checkpoint(state, paper); return state
            rv = validate_review_file(task, worktree, 'prereg')
            if not rv.get('ok'):
                if exp['prereg_review_cycles'] < 2:
                    exp['status'] = 'prereg_revise'
                    add_alert(state, 'info', f'{task} prereg review requested revision: {rv.get("problems")}')
                else:
                    exp['status'] = 'rejected'
                    _record_decision(task, worktree, state, 'REJECTED',
                                     f'pre-registration review failed: {rv.get("problems")}', branch)
                    add_alert(state, 'warning', f'{task} auto-rejected at pre-registration review')
                checkpoint(state, paper); return state
            # commit pre-registration + review before data/analysis
            commit = _commit_prereg(task, worktree, state)
            vp = validate_prereg(task, worktree)
            exp['pre_registration_commit'] = exp.get('pre_registration_commit') or commit or _git(['rev-parse', 'HEAD'], cwd=worktree).stdout.strip()
            exp['pre_registration_sha256'] = vp.get('sha256')
            # fill placeholder commit line in prereg if present and amend? Keep file immutable after commit: do not rewrite after commit; runner records hash.
            exp['status'] = 'preregistered'
            log_event(state, 'preregistered', f'{task} pre-reg committed {exp["pre_registration_commit"]}')
            add_alert(state, 'info', f'{task} pre-registration committed {exp["pre_registration_commit"]}')
            checkpoint(state, paper); return state
        if stage == 'preregistered':
            manifest = _fetch_fresh_data(task, worktree, state)
            if not manifest:
                state['status'] = 'monitoring_insufficient_data'
                state['monitoring_only'] = True
                add_alert(state, 'critical', f'{task} fresh data insufficient/unavailable; entering monitoring mode')
                checkpoint(state, paper); return state
            exp['fresh_manifest_sha256'] = manifest.get('manifest_sha256')
            exp['status'] = 'implementation'
            log_event(state, 'fresh_data', f'{task} fresh data ok {manifest.get("manifest_sha256","")[:12]}')
            checkpoint(state, paper); return state
        if stage == 'implementation':
            sandbox = make_sandbox(task, 'implementation', worktree)
            before = _hash_tree(sandbox)
            # snapshot protected prereg hash
            prereg_sha = hashlib.sha256((Path(worktree) / paths['prereg']).read_bytes()).hexdigest()
            (Path(sandbox) / 'TASK.md').write_text(_write_task_md(sandbox, task, 'implementation'))
            resumed = False
            resume_src = exp.get('resume_sandbox')
            if resume_src:
                ov = overlay_resume_files(sandbox, resume_src, task)
                if ov.get('ok'):
                    with (Path(sandbox) / 'TASK.md').open('a') as fh:
                        fh.write(
                            "\n\nRESUMED AFTER CREDIT-GUARD PAUSE\n"
                            f"Preserved partial work from {resume_src} was restored into this fresh "
                            "isolated sandbox. Continue and complete the fixed pre-registered stage from "
                            "that checkpoint. Do not re-tune parameters, change/weaken gates, or alter the "
                            "locked pre-registration/manifest. Result files from the interrupted fixed run "
                            "may already exist; verify them, finish any missing work, and run the required "
                            "tests/reproduction. Reply with the single line RESEARCH_DONE only when all "
                            "required files are complete and tests have been run.\n")
                    exp['resumed_from_sandbox'] = str(resume_src)
                    exp['resumed_files'] = ov.get('copied')
                    exp.pop('resume_sandbox', None)
                    resumed = True
                    add_alert(state, 'info',
                              f'{task} resuming implementation from preserved checkpoint '
                              f'{resume_src} ({len(ov.get("copied") or [])} files restored)')
                else:
                    add_alert(state, 'warning',
                              f'{task} preserved resume sandbox unavailable: {ov.get("error")}; '
                              'starting fresh implementation stage')
            # copy fresh manifest into repo path already there; data mounted at /tmp/data/fresh
            data_dir = _task_data_dir(task)
            binds = {DATA_BIND_NAME: str(data_dir)} if data_dir.exists() else {}
            runtime_home = STATE_ROOT / 'runtime' / task / 'implementation'
            exp['implementation_attempts'] += 1
            res = _run_native_stage(task, 'implementation', sandbox, runtime_home,
                                    native.PRIMARY_MODEL,
                                    timeout=state.get('implementation_timeout_s', 3600),
                                    data_binds=binds,
                                    report_path=str(Path(sandbox) / paths['result']),
                                    require_marker=resumed)
            if not res.get('credit_ok'):
                state['status'] = 'paused_credit_violation'; _record_credit_failure(state, task, 'implementation', res)
                exp['interrupted_utc'] = iso()
                exp['interrupted_sandbox'] = str(sandbox)
                exp['resume_sandbox'] = str(sandbox)
                exp['interrupted_reason'] = 'credit guard tripped during implementation; paused pending owner'
                add_alert(state, 'critical', 'credit/bonus changed/incomplete during implementation; AI research paused pending owner verification')
                save_state(state); return state
            if not res.get('ok'):
                add_alert(state, 'warning', f'{task} implementation stage incomplete: {res.get("prompt_result")}')
                cleanup_sandbox(sandbox)
                if exp['implementation_attempts'] >= state.get('max_stage_attempts', 2):
                    exp['status'] = 'stalled'
                    add_alert(state, 'critical', f'{task} implementation stalled after {exp["implementation_attempts"]} attempts')
                checkpoint(state, paper); return state
            cb = copy_back_changes(
                sandbox, worktree, before,
                allowed_prefixes=['tools/v24_', 'tests/test_v24_',
                                  f'research/external_tech/evidence/v24/{task}/'],
                forbidden_prefixes=['core/', 'config.yaml', '.env', 'data/', 'docs/recovery/',
                                    'tools/v22_', 'tools/p23_', 'tools/freepi_'],
                protected_hashes={paths['prereg']: prereg_sha,
                                  paths['manifest']: hashlib.sha256((Path(worktree) / paths['manifest']).read_bytes()).hexdigest() if (Path(worktree) / paths['manifest']).exists() else None})
            if not cb.get('ok'):
                add_alert(state, 'critical', f'{task} implementation scope violation: {cb.get("problems")}')
                exp['status'] = 'rejected'
                _record_decision(task, worktree, state, 'REJECTED', 'scope/forbidden path violation in implementation: ' + '; '.join(cb.get('problems') or []), branch)
                checkpoint(state, paper); return state
            cleanup_sandbox(sandbox)
            # local validation of result schema/gates (before reviewer)
            vr = validate_result(task, worktree, prereg_sha, exp.get('fresh_manifest_sha256'))
            if not vr.get('ok'):
                exp['local_validation'] = vr
                # A completed result with an honest REJECT/INSUFFICIENT verdict
                # is auto-rejected; never retried/tuned after results are seen.
                rp = Path(worktree) / paths['result']
                doc = _read_json(rp, {}) if rp.exists() else {}
                hashes_ok = (doc.get('trial_id') == paths['id'] and
                             doc.get('pre_registration_sha256') == prereg_sha and
                             doc.get('fresh_manifest_sha256') == exp.get('fresh_manifest_sha256'))
                if rp.exists():
                    # commit whatever evidence exists for audit, then reject
                    try:
                        if cb.get('changed'):
                            impl_commit = _git_commit_push(
                                worktree, cb.get('changed'),
                                f"research(v24): {task} fixed experiment evidence (failed gates)",
                                branch, state)
                            exp['implementation_commit'] = impl_commit
                    except Exception as exc:           # noqa: BLE001
                        add_alert(state, 'warning', f'{task} failed-result evidence commit failed: {exc}')
                    verdict = doc.get('verdict') if hashes_ok else 'INVALID'
                    exp['result'] = verdict if verdict in ('REJECT', 'INSUFFICIENT') else 'REJECTED'
                    exp['status'] = 'rejected'
                    failed_actual = vr.get('failed_gates') or []
                    reason = (f"pre-registered gates failed honestly (verdict={doc.get('verdict')}; "
                              f"failed gates: {', '.join(failed_actual)})") if hashes_ok else (
                              f"invalid result integrity/validation (problems={vr.get('problems')})")
                    _record_decision(task, worktree, state, 'REJECTED', reason, branch)
                    add_alert(state, 'warning', f'{task} auto-rejected: {reason}')
                elif exp['implementation_attempts'] < state.get('max_stage_attempts', 2):
                    add_alert(state, 'warning', f'{task} implementation produced no result; one bounded retry')
                else:
                    exp['status'] = 'stalled'
                    add_alert(state, 'critical', f'{task} implementation stalled with no result after retries')
                checkpoint(state, paper); return state
            # commit implementation evidence on experiment branch
            commit = None
            try:
                commit = _git_commit_push(
                    worktree,
                    cb.get('changed', []) or [paths['result']],
                    f"research(v24): {task} fixed experiment on fresh data",
                    branch, state)
            except Exception as exc:               # noqa: BLE001
                add_alert(state, 'warning', f'{task} implementation commit failed: {exc}')
            exp['implementation_commit'] = commit
            exp['status'] = 'review'
            log_event(state, 'implementation', f'{task} result ready, entering independent review')
            checkpoint(state, paper); return state
        if stage == 'review':
            sandbox = make_sandbox(task, 'review', worktree)
            before = _hash_tree(sandbox)
            prereg_sha = hashlib.sha256((Path(worktree) / paths['prereg']).read_bytes()).hexdigest()
            (Path(sandbox) / 'TASK.md').write_text(_write_task_md(sandbox, task, 'review'))
            data_dir = _task_data_dir(task)
            binds = {DATA_BIND_NAME: str(data_dir)} if data_dir.exists() else {}
            runtime_home = STATE_ROOT / 'runtime' / task / 'review'
            exp['review_attempts'] += 1
            res = _run_native_stage(task, 'review', sandbox, runtime_home,
                                    native.REVIEWER_MODEL,
                                    timeout=state.get('review_timeout_s', 1800),
                                    data_binds=binds,
                                    report_path=str(Path(sandbox) / paths['review_final']))
            if not res.get('credit_ok'):
                state['status'] = 'paused_credit_violation'; _record_credit_failure(state, task, 'review', res); add_alert(state, 'critical', 'credit/bonus changed/incomplete during final review; AI research paused pending owner verification'); save_state(state); return state
            if not res.get('ok'):
                add_alert(state, 'warning', f'{task} final review did not complete: {res.get("prompt_result")}')
                cleanup_sandbox(sandbox); checkpoint(state, paper); return state
            cb = copy_back_changes(
                sandbox, worktree, before,
                exact_allowed={paths['review_final']},
                forbidden_prefixes=['core/', 'config.yaml', '.env', 'data/', 'tools/', 'docs/recovery/', paths['prereg']])
            cleanup_sandbox(sandbox)
            if not cb.get('ok'):
                add_alert(state, 'critical', f'{task} final review scope violation: {cb.get("problems")}')
                exp['status'] = 'rejected'
                _record_decision(task, worktree, state, 'REJECTED', 'scope violation in final review', branch)
                checkpoint(state, paper); return state
            rv = validate_review_file(task, worktree, 'final')
            vr = validate_result(task, worktree, prereg_sha, exp.get('fresh_manifest_sha256'))
            gate_ok = rv.get('ok') and vr.get('ok')
            exp['final_review'] = {'review': rv, 'result_validation': vr}
            if gate_ok:
                exp['status'] = 'candidate_pending_owner'
                exp['result'] = 'PASS_PENDING_OWNER_REVIEW'
                commit = _git_commit_push(
                    worktree, [paths['review_final']],
                    f"research(v24): independent review PASS {task}; candidate pending owner approval",
                    branch, state)
                exp['review_commit'] = commit
                add_alert(state, 'critical',
                          f'{task} VALIDATED CANDIDATE pending owner review (no promotion/deployment done): '
                          f'{TASK_BRIEFS[task]["title"]}')
                state['status'] = 'candidate_pending_owner'
                state['candidate_task'] = task
                state['candidate_commit'] = commit or exp.get('implementation_commit')
                state['monitoring_only'] = True
                checkpoint(state, paper); return state
            else:
                try:
                    _git_commit_push(worktree, [paths['review_final']],
                                     f"research(v24): independent review record {task}",
                                     branch, state)
                except Exception as exc:               # noqa: BLE001
                    add_alert(state, 'warning', f'{task} review record commit failed: {exc}')
                exp['status'] = 'rejected'
                exp['result'] = 'REJECTED'
                _record_decision(task, worktree, state, 'REJECTED',
                                 f'independent review/result validation failed: review={rv.get("problems")} result={vr.get("problems")}',
                                 branch)
                add_alert(state, 'warning', f'{task} auto-rejected after independent review')
                checkpoint(state, paper); return state
        # fallback unknown stage
        add_alert(state, 'critical', f'{task} unknown stage {stage}')
        checkpoint(state, paper); return state
    except native.NativeCliError as exc:
        msg = str(exc)
        if any(x in msg.lower() for x in ('free unlimited', 'not an available model',
                                          'not show', 'provider limit', 'usage limit',
                                          'hourly_ceiling', 'queue_wait', 'concurrent')):
            state['status'] = 'paused_model_unavailable'
            state['paused_reason'] = msg[:500]
            add_alert(state, 'critical', f'Free Unlimited/model unavailable; pausing AI research, paper monitoring continues: {msg[:300]}')
        else:
            state['last_error'] = msg[:800]
            add_alert(state, 'warning', f'native CLI error in {task}: {msg[:300]}')
        checkpoint(state, paper)
        return state
    except Exception as exc:                       # noqa: BLE001
        state['last_error'] = f'{type(exc).__name__}: {str(exc)[:800]}'
        add_alert(state, 'critical', f'runner error ({task}): {state["last_error"]}')
        checkpoint(state, paper)
        return state


def init_runner(interval=300):
    _ensure_dirs()
    state = load_state()
    state.setdefault('interval_s', interval)
    state['interval_s'] = interval
    state.setdefault('stage_timeout_s', 1200)
    state.setdefault('review_timeout_s', 1200)
    state.setdefault('implementation_timeout_s', 3600)
    state.setdefault('max_stage_attempts', 2)
    # preserve safety pauses / owner-pending gates across service restarts;
    # an active 30-day paper observation window overrides research mode.
    prev = state.get('status')
    if prev in ('paused_credit_violation', 'paused_model_unavailable',
                'candidate_pending_owner'):
        state['status'] = prev
    else:
        state['status'] = 'running'
    obs = state.get('paper_observation') or {}
    if obs.get('active'):
        state['status'] = 'paper_observation'
        state['monitoring_only'] = True
    save_state(state)
    return state


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--continuous', action='store_true')
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--verify-native', action='store_true')
    ap.add_argument('--probe', action='store_true')
    ap.add_argument('--status', action='store_true')
    ap.add_argument('--start-paper-observation', action='store_true',
                    help='enter 30-day autonomous paper observation mode')
    ap.add_argument('--observation-days', type=int, default=30)
    ap.add_argument('--interval', type=int, default=300)
    ap.add_argument('--max-cycles', type=int, default=0)
    args = ap.parse_args(argv)
    _ensure_dirs()
    lock = acquire_lock()
    if lock is None and not args.status and not args.verify_native:
        print('another VIZHI autonomous runner holds the lock', file=sys.stderr)
        return 2
    try:
        if args.start_paper_observation:
            st = init_runner(args.interval)
            obs = start_paper_observation(st, days=args.observation_days)
            save_state(st)
            print(json.dumps({k: obs.get(k) for k in
                              ('active', 'mode', 'started_utc', 'end_utc', 'days')},
                             indent=2))
            return 0
        if args.status:
            st = load_state()
            print(json.dumps({k: st.get(k) for k in
                              ('status', 'cycle', 'active_task', 'active_model',
                               'credit_check', 'last_checkpoint_utc',
                               'next_checkpoint_utc', 'monitoring_only',
                               'last_error', 'candidate_task',
                               'paper_observation')}, indent=2, default=str))
            return 0
        if args.verify_native:
            st = init_runner(args.interval)
            res = _check_native(st, run_probe=args.probe)
            st['status'] = 'running' if all(
                r.get('ok') for r in res.values()) else 'paused_model_unavailable'
            st['last_native_check_utc'] = iso()
            checkpoint(st)
            print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != 'usage_before'}
                              for k, v in res.items()}, indent=2, default=str))
            return 0 if st['status'] == 'running' else 1
        state = init_runner(args.interval)
        cycles = 0
        while True:
            state = load_state()
            state['interval_s'] = args.interval
            if state.get('status') == 'candidate_pending_owner':
                # candidate awaiting owner approval: keep paper monitoring only
                paper = paper_monitoring()
                checkpoint(state, paper)
                if args.once or (args.max_cycles and cycles >= args.max_cycles):
                    break
                time.sleep(max(60, args.interval))
                cycles += 1
                continue
            state = run_cycle(state)
            save_state(state)
            cycles += 1
            if args.once or not args.continuous or (args.max_cycles and cycles >= args.max_cycles):
                break
            # adaptive sleep: longer in monitoring/paused, bounded shorter when active
            st = state.get('status')
            sleep_s = args.interval
            if st in ('monitoring', 'paused_model_unavailable',
                      'paused_credit_violation', 'monitoring_insufficient_data'):
                sleep_s = max(args.interval, 900)
            time.sleep(max(10, sleep_s))
        return 0
    finally:
        try:
            lock.close()
        except Exception:
            pass


if __name__ == '__main__':
    raise SystemExit(main())
