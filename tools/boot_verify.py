#!/usr/bin/env python3
"""Boot-time recovery verification (V16.4).

Runs after a host reboot (systemd oneshot) and proves, rather than assumes,
that the paper stack recovered:

* engine, dashboard, C2 and monitor units are active;
* the collector is running and its checkpoint is not stale;
* the staging database is readable and integrity-checked;
* the engine heartbeat and funding coverage are fresh;
* the automatic report timer is enabled.

Evidence is written to `<evidence-dir>/<boot_id>.json` with the failure list.
The unit exits non-zero when any check fails, so the failure is visible in
`systemctl --failed` and the journal.

Service/timer/collector probes are injectable so the behaviour is tested
without systemd.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.funding_summary import COVERAGE_MAX_AGE_MS  # noqa: E402
from tools.collector_checkpoint import checkpoint  # noqa: E402

SERVICES = ('vizhi-staging-engine', 'vizhi-staging-web',
            'vizhi-c2-paper', 'vizhi-stability-monitor',
            'vizhi-collector')
REPORT_TIMER = 'vizhi-v16-1-report.timer'


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None


def service_states(names=SERVICES):
    out = {}
    for name in names:
        proc = _run(['systemctl', 'show', name, '-p', 'ActiveState', '-p',
                     'NRestarts', '-p', 'MainPID'])
        fields = {}
        if proc is not None:
            for line in proc.stdout.splitlines():
                if '=' in line:
                    key, value = line.split('=', 1)
                    fields[key] = value
        out[name] = {'active': fields.get('ActiveState') == 'active',
                     'n_restarts': int(fields.get('NRestarts') or 0),
                     'pid': int(fields.get('MainPID') or 0)}
    return out


def timer_state(name=REPORT_TIMER):
    enabled = _run(['systemctl', 'is-enabled', name])
    active = _run(['systemctl', 'is-active', name])
    # V16.5 round-2 (audit L2): an enabled+active timer stuck far in the future
    # used to pass. The next elapse is now part of the fact set.
    nxt = _run(['systemctl', 'show', '-p', 'NextElapseUSecRealtime',
                '--value', name])
    next_elapse = (nxt.stdout.strip() if nxt else '') or None
    return {'enabled': (enabled.stdout.strip() if enabled else None),
            'active': (active.stdout.strip() if active else None),
            'next_elapse': next_elapse}


def db_state(db_path):
    import sqlite3
    try:
        con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True,
                              timeout=10)
        try:
            integrity = con.execute('PRAGMA integrity_check').fetchone()[0]
            fk = len(con.execute('PRAGMA foreign_key_check').fetchall())
            heartbeat = con.execute(
                "SELECT value FROM bot_state WHERE key='last_heartbeat'"
            ).fetchone()
            # V16.5 (audit M5): coverage freshness is the funding model's
            # 26 h evidence age, not an ad-hoc 2 h. The 2 h rule failed a
            # healthy stack whose rows were last refreshed 2-26 h ago, which
            # the model still accepts.
            stale_cov = con.execute(
                'SELECT COUNT(*) FROM funding_coverage WHERE checked_ms < ?',
                (int(time.time() * 1000) - COVERAGE_MAX_AGE_MS,)).fetchone()[0]
        finally:
            con.close()
        return {'readable': True, 'integrity': integrity,
                'foreign_key_violations': fk,
                'last_heartbeat': heartbeat[0] if heartbeat else None,
                'stale_coverage_rows': int(stale_cov or 0)}
    except Exception as exc:                     # noqa: BLE001 - reported
        return {'readable': False,
                'error': f'{type(exc).__name__}: {exc}'}


def boot_id():
    try:
        return open('/proc/sys/kernel/random/boot_id',
                    encoding='utf-8').read().strip()
    except OSError:
        return None


def verify(db, collector_log, *, boot=None, services=None, collector=None,
           timer=None, db_state_fn=None, max_heartbeat_age_s=300,
           collector_interval_s=6 * 3600, collector_max_age_s=7 * 3600,
           now=None):
    now = now or datetime.now(timezone.utc)
    boot = boot or boot_id()
    services = services if services is not None else service_states()
    collector = collector if collector is not None else checkpoint(
        collector_log, collector_interval_s,
        max_age_s=collector_max_age_s, now=now, boot_id=boot)
    timer = timer if timer is not None else timer_state()
    db = db_state_fn(db) if db_state_fn else db_state(db)
    fails = []
    for name, state in services.items():
        if not state.get('active'):
            fails.append(f'{name} is not active')
    if not collector.get('readable'):
        fails.append('collector log unreadable')
    elif collector.get('last_ok_run') is None:
        fails.append('collector has no successful run')
    elif collector.get('stale'):
        fails.append(f"collector checkpoint stale: gap "
                     f"{collector.get('gap_s')}s")
    if not db.get('readable'):
        fails.append(f"database unreadable: {db.get('error')}")
    else:
        if db.get('integrity') != 'ok':
            fails.append(f"database integrity {db.get('integrity')!r}")
        if db.get('foreign_key_violations'):
            fails.append(f"database foreign-key violations: "
                         f"{db.get('foreign_key_violations')}")
        heartbeat = db.get('last_heartbeat')
        if not heartbeat:
            fails.append('engine heartbeat missing')
        else:
            try:
                parsed = datetime.fromisoformat(str(heartbeat))
                if parsed.tzinfo is None:
                    # V16.5 (audit M6): a naive timestamp used to raise
                    # TypeError outside the handler and crash the verifier.
                    parsed = parsed.replace(tzinfo=timezone.utc)
                age = (now - parsed).total_seconds()
            except (TypeError, ValueError):
                age = None
            if age is None or age > max_heartbeat_age_s:
                fails.append(f'engine heartbeat stale: {age}s')
        if db.get('stale_coverage_rows'):
            fails.append(f"stale funding coverage rows: "
                         f"{db.get('stale_coverage_rows')}")
    if timer.get('enabled') not in ('enabled', 'static'):
        fails.append(f"report timer not enabled: {timer.get('enabled')}")
    if timer.get('active') not in ('active', 'waiting'):
        fails.append(f"report timer not active: {timer.get('active')}")
    # A daily timer must have an elapse inside the next 36 h. `next_elapse` is
    # absent when systemd cannot answer (unit absent); then only the two flags
    # above apply.
    if timer.get('next_elapse'):
        raw = str(timer['next_elapse']).strip()
        moment = None
        for fmt in ('%a %Y-%m-%d %H:%M:%S %Z', '%a %Y-%m-%d %H:%M:%S',
                    '%Y-%m-%d %H:%M:%S %Z', '%Y-%m-%d %H:%M:%S'):
            try:
                moment = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
        if moment is None:
            try:
                moment = datetime.fromisoformat(raw.replace('Z', '+00:00'))
            except (TypeError, ValueError):
                moment = None
        if moment is None:
            fails.append('report timer next elapse unreadable')
        else:
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            delta_h = (moment - now).total_seconds() / 3600.0
            if delta_h > 36:
                fails.append(f'report timer next elapse too far away: '
                             f'{delta_h:.1f}h')
    out = {'schema': 1, 'boot_id': boot, 'generated_utc': now.isoformat(),
           'ok': not fails, 'fails': fails, 'services': services,
           'collector': collector, 'database': db, 'timer': timer}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default='/home/ubuntu/edge-staging/data/staging.db')
    ap.add_argument('--collector-log',
                    default='/home/ubuntu/edge-tools/research/external_tech/'
                            'evidence/reports7d/collector.log')
    ap.add_argument('--evidence-dir',
                    default='/home/ubuntu/edge-staging/evidence/boot')
    ap.add_argument('--wait-s', type=float, default=120)
    ap.add_argument('--max-heartbeat-age', type=float, default=300)
    ap.add_argument('--collector-max-age', type=float, default=7 * 3600)
    args = ap.parse_args(argv)
    deadline = time.monotonic() + max(0.0, args.wait_s)
    while True:
        report = verify(args.db, args.collector_log,
                        max_heartbeat_age_s=args.max_heartbeat_age,
                        collector_max_age_s=args.collector_max_age)
        if report['ok'] or time.monotonic() >= deadline:
            break
        time.sleep(5)
    Path(args.evidence_dir).mkdir(parents=True, exist_ok=True)
    path = Path(args.evidence_dir) / f"{report['boot_id'] or 'unknown'}.json"
    path.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'ok': report['ok'], 'fails': report['fails'],
                      'evidence': str(path)}, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
