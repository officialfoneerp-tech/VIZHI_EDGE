#!/usr/bin/env python3
"""Capture and validate a deployment-specific reporting baseline (V16.1).

A 24-hour report must compare the observed window against the deployment that
opened it — not against PIDs and dates compiled into the reporting script. The
baseline is captured once, at deployment acceptance, and is immutable for that
release/window.

`capture()` refuses (raises `BaselineError`) unless it can verify:

* a full 40-hex deployed commit that exists in the checkout;
* every named service active, with its current `MainPID`, `InvocationID` and
  monotonic start time;
* the collector process;
* a readable financial fingerprint and an `integrity_check` of `ok`.

No service is started, stopped or restarted; every database read is read-only.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import deploy_preflight as dp  # noqa: E402

SERVICES = ('vizhi-staging-engine', 'vizhi-staging-web', 'vizhi-c2-paper')
COLLECTOR_SCRIPT = 'paper_report_collector.py'
REQUIRED_SERVICES = ('vizhi-staging-engine', 'vizhi-staging-web',
                     'vizhi-c2-paper')


class BaselineError(RuntimeError):
    """The baseline cannot be verified, so no report may rely on it."""


def _run(cmd, timeout=30):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def service_identities(systemctl=None, names=SERVICES):
    """Current identity of each service, from systemd itself."""
    systemctl = systemctl or (lambda args: _run(['systemctl', 'show', *args]))
    out = {}
    for name in names:
        proc = systemctl([name, '-p', 'ActiveState', '-p', 'MainPID', '-p',
                          'InvocationID', '-p',
                          'ExecMainStartTimestampMonotonic'])
        text = proc.stdout or ''
        fields = {}
        for line in text.splitlines():
            if '=' in line:
                key, value = line.split('=', 1)
                fields[key] = value
        pid = fields.get('MainPID', '')
        out[name] = {
            'active': fields.get('ActiveState') == 'active',
            'pid': int(pid) if pid.isdigit() else 0,
            'invocation_id': fields.get('InvocationID') or None,
            'start_monotonic': int(fields.get(
                'ExecMainStartTimestampMonotonic') or 0),
        }
    return out


def collector_identity(ps_output=None):
    text = ps_output
    if text is None:
        text = _run(['ps', '-eo', 'pid=,args=']).stdout
    pids = []
    for line in (text or '').splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or COLLECTOR_SCRIPT not in parts[1]:
            continue
        exe = parts[1].split(None, 1)[0]
        if exe.endswith('bash') or exe.endswith('sh'):
            continue
        if parts[0].isdigit():
            pids.append(int(parts[0]))
    return {'pids': sorted(pids), 'running': bool(pids)}


def db_integrity(db_path):
    import sqlite3
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    try:
        return {'integrity_check':
                con.execute('PRAGMA integrity_check').fetchone()[0],
                'foreign_key_violations': len(con.execute(
                    'PRAGMA foreign_key_check').fetchall())}
    finally:
        con.close()


def validate(baseline):
    """Return the list of reasons this baseline cannot support a report."""
    errors = []
    if not isinstance(baseline, dict):
        return ['baseline is not an object']
    if not re.fullmatch(r'[0-9a-f]{40}', str(baseline.get('deployed_commit')
                                              or '')):
        errors.append('deployed_commit is not a full 40-hex SHA')
    if baseline.get('accepted') is not True:
        errors.append('baseline is not marked accepted')
    services = baseline.get('services')
    if not isinstance(services, dict) or not services:
        errors.append('services identity missing')
    else:
        for name in REQUIRED_SERVICES:
            entry = services.get(name)
            if not isinstance(entry, dict) or not entry.get('pid') \
                    or not entry.get('invocation_id'):
                errors.append(f'{name}: pid/invocation missing')
            elif entry.get('active') is not True:
                errors.append(f'{name}: not active at capture')
    if not isinstance(baseline.get('collector'), dict):
        errors.append('collector identity missing')
    fin = baseline.get('financial_fingerprint')
    if not isinstance(fin, dict) or not fin:
        errors.append('financial fingerprint missing')
    if not isinstance(baseline.get('db_counts'), dict) \
            or not baseline['db_counts']:
        errors.append('database counts missing')
    if not baseline.get('window_start'):
        errors.append('window_start missing')
    if not baseline.get('host_boot_id'):
        errors.append('host_boot_id missing')
    if baseline.get('db_integrity', {}).get('integrity_check') != 'ok':
        errors.append('database integrity was not ok at capture')
    return errors


def snapshot_c2(c2_state):
    """Read the C2 paper state into the continuity snapshot.

    Fail closed: a baseline for a C2-monitored release must never be
    written with an empty/partial C2 snapshot (V16.7 20261215T1757Z-24h
    failed on exactly that: the CLI baseline recorded ``c2: {}`` and the
    report could not verify C2 continuity for an otherwise green window).
    """
    try:
        with open(c2_state, encoding='utf-8') as fh:
            state = json.load(fh)
    except (OSError, ValueError) as exc:
        raise BaselineError(
            f'C2 state unreadable ({c2_state}): '
            f'{type(exc).__name__}: {exc}')
    if not isinstance(state, dict):
        raise BaselineError('C2 state is not a JSON object')
    cycles, equity = state.get('cycles'), state.get('equity')
    if not isinstance(cycles, (int, float)) or isinstance(cycles, bool):
        raise BaselineError('C2 state has no cycle counter')
    if not isinstance(equity, (int, float)) or isinstance(equity, bool) \
            or equity <= 0:
        raise BaselineError('C2 state has no positive equity')
    return {'cycles': cycles, 'equity': equity,
            'positions': len(state.get('positions') or [])}


def capture(release_id, deployed_commit, staging_db, *, window_start=None,
            checkout=None, services=None, collector=None, out=None,
            now=None, force=False, db_counts=None, fingerprint=None,
            boot_id=None, integrity=None, c2=None, c2_state=None):
    """Build and persist one verified baseline. Refuses unverifiable input.

    ``c2_state`` reads and validates the C2 paper state file (fail closed);
    ``c2`` lets a caller pass an already-snapshotted mapping.
    """
    if c2_state is not None:
        c2 = snapshot_c2(c2_state)
    if not re.fullmatch(r'[0-9a-f]{40}', str(deployed_commit or '')):
        raise BaselineError('deployed_commit must be a full 40-hex SHA')
    if checkout:
        check = _run(['git', '-C', checkout, 'cat-file', '-e',
                      f'{deployed_commit}^{{commit}}'])
        if check.returncode != 0:
            raise BaselineError(
                f'{deployed_commit} does not exist in {checkout}')
    services = services if services is not None else service_identities()
    for name in REQUIRED_SERVICES:
        entry = services.get(name) or {}
        if entry.get('active') is not True or not entry.get('pid') \
                or not entry.get('invocation_id'):
            raise BaselineError(f'{name} is not active with a known identity')
    collector = collector if collector is not None else collector_identity()
    if not collector.get('running'):
        raise BaselineError('collector process is not running')
    integrity = integrity if integrity is not None else db_integrity(staging_db)
    if integrity.get('integrity_check') != 'ok' \
            or integrity.get('foreign_key_violations'):
        raise BaselineError('staging database integrity is not ok')
    fingerprint = (fingerprint if fingerprint is not None
                   else dp.financial_fingerprint(staging_db))
    db_counts = db_counts if db_counts is not None else dp.counts(staging_db)
    if not fingerprint or not db_counts:
        raise BaselineError('financial fingerprint/counts unreadable')
    try:
        boot_id = boot_id or open('/proc/sys/kernel/random/boot_id',
                                  encoding='utf-8').read().strip()
    except OSError:
        boot_id = None
    if not boot_id:
        raise BaselineError('host boot id unavailable')
    captured = (now or datetime.now(timezone.utc))
    baseline = {
        'schema': 1,
        'release_id': release_id,
        'deployed_commit': deployed_commit,
        'deployed_at': captured.isoformat(),
        'accepted': True,
        'checkout': checkout,
        'services': services,
        'collector': collector,
        'financial_fingerprint': fingerprint,
        'db_counts': db_counts,
        'db_integrity': integrity,
        'window_start': window_start or captured.isoformat(),
        'host_boot_id': boot_id,
        'c2': c2 or {},
    }
    errors = validate(baseline)
    if errors:
        raise BaselineError('; '.join(errors))
    if out:
        if os.path.exists(out) and not force:
            raise BaselineError(
                f'{out} already exists; a historical baseline is immutable')
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        tmp = f'{out}.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(baseline, fh, indent=2, sort_keys=True)
        os.replace(tmp, out)
    return baseline


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--release-id', required=True)
    ap.add_argument('--commit', required=True)
    ap.add_argument('--staging-db', required=True)
    ap.add_argument('--window-start', default=None)
    ap.add_argument('--checkout', default=None)
    ap.add_argument('--out', required=True)
    ap.add_argument('--c2-state', required=True)
    ap.add_argument('--force', action='store_true')
    args = ap.parse_args(argv)
    try:
        baseline = capture(args.release_id, args.commit, args.staging_db,
                           window_start=args.window_start,
                           checkout=args.checkout, out=args.out,
                           force=args.force, c2_state=args.c2_state)
    except BaselineError as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        return 2
    print(json.dumps({'ok': True, 'baseline': args.out,
                      'release_id': baseline['release_id'],
                      'deployed_commit': baseline['deployed_commit']}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
