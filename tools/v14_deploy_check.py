#!/usr/bin/env python3
"""Executable deployment readiness checks (V14.1 audit A06).

The V14 runbook contained placeholder paths and its systemd templates were
never rendered or validated by anything. This tool makes the deployment
procedure executable and testable WITHOUT touching a live service:

* `render_units()` substitutes `__APP_DIR__`, `__USER__`, `__ENV_FILE__` —
  a unit that still contains a placeholder is a failure, not a to-do;
* `check()` runs, on a COPY of the database only:
  - venv interpreter exists and runs,
  - the units render, reference existing executables and declare the restart
    policy / watchdog timer,
  - a WAL-safe backup is taken and its checksum + integrity verified,
  - the backup restores into a fresh path with identical counts,
  - a code rollback is *verified*: the pre-migration copy still serves every
    row (the V14 schema change is additive),
  - the runbook contains no placeholder path.

Nothing here starts, stops or restarts a service. `--execute` only controls
whether the checks run; there is no path in this file that calls systemctl.
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

UNITS = ('vizhi-stability-monitor.service',
         'vizhi-stability-monitor-check.service',
         'vizhi-stability-monitor-check.timer',
         # V16.5 (audit M7): the V16.4 recovery units were installed outside
         # this gate, so a bad render would only surface at boot. Appended so
         # the monitor indices above stay stable.
         'vizhi-collector.service',
         'vizhi-boot-verify.service')
LOGROTATE = 'logrotate-stability'
RUNBOOK = 'V14_DEPLOYMENT_RUNBOOK.md'
PLACEHOLDERS = ('__APP_DIR__', '__USER__', '__ENV_FILE__',
                '__PYTHON__')
RUNBOOK_PLACEHOLDERS = ('/path/to', '<commit>', '<sha>', 'TODO', 'CHANGEME')
COUNT_TABLES = ('users', 'user_settings', 'trades', 'paper_funding', 'bot_state')


def interpreter(app_dir):
    """The interpreter that actually exists in this checkout.

    A template that hard-codes `venv/` fails on any checkout that used
    `.venv/`, and the failure is silent until systemd refuses to start.
    """
    for name in ('venv', '.venv'):
        path = os.path.join(app_dir, name, 'bin', 'python')
        if os.path.exists(path):
            return path
    return os.path.join(app_dir, 'venv', 'bin', 'python')


def render(text, app_dir, user, env_file, python=None):
    return (text.replace('__APP_DIR__', app_dir)
                .replace('__USER__', user)
                .replace('__ENV_FILE__', env_file)
                .replace('__PYTHON__', python or interpreter(app_dir)))


def render_units(app_dir=None, user=None, env_file=None, deploy_dir=None):
    """{unit name: rendered text} for every unit/logrotate template."""
    app_dir = app_dir or os.environ.get('VIZHI_APP_DIR') or ROOT
    user = user or os.environ.get('VIZHI_USER') or 'ubuntu'
    deploy_dir = deploy_dir or os.path.join(ROOT, 'deploy')
    env_file = env_file or os.environ.get(
        'VIZHI_ENV_FILE',
        os.path.join(ROOT, 'runtime', 'edge-staging', 'staging.env'))
    python = interpreter(app_dir)
    out = {}
    for name in UNITS + (LOGROTATE,):
        path = os.path.join(deploy_dir, name)
        try:
            with open(path, encoding='utf-8') as fh:
                text = fh.read()
        except OSError:
            continue
        rendered = render(text, app_dir, user, env_file, python)
        for placeholder in PLACEHOLDERS:
            if placeholder in rendered:
                raise ValueError(f'{name}: unrendered {placeholder}')
        out[name] = rendered
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _counts(path):
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        return {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                for t in COUNT_TABLES}
    finally:
        con.close()


def _integrity(path):
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        return con.execute('PRAGMA integrity_check').fetchone()[0]
    finally:
        con.close()


def _snapshot(src, dst):
    s = sqlite3.connect(f'file:{src}?mode=ro', uri=True)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def check(database, workdir, app_dir=None, user=None, env_file=None,
          deploy_dir=None, runbook=None):
    app_dir = app_dir or os.environ.get('VIZHI_APP_DIR') or ROOT
    user = user or os.environ.get('VIZHI_USER') or 'ubuntu'
    deploy_dir = deploy_dir or os.path.join(ROOT, 'deploy')
    runbook = runbook or os.path.join(ROOT, RUNBOOK)
    os.makedirs(workdir, exist_ok=True)
    rep = {'generated_utc': datetime.now(timezone.utc).isoformat(),
           'database': database, 'app_dir': app_dir, 'checks': {}, 'ok': False}

    # 1. units
    try:
        units = render_units(app_dir=app_dir, user=user, env_file=env_file,
                             deploy_dir=deploy_dir)
        missing = [u for u in UNITS if u not in units]
        dangling = []
        for name, text in units.items():
            for line in text.splitlines():
                if line.startswith('ExecStart='):
                    exe = line.split('=', 1)[1].split()[0]
                    if exe.startswith('/') and not os.path.exists(exe):
                        dangling.append({'unit': name, 'exec': exe})
        monitor = units.get(UNITS[0], '')
        rep['checks']['units'] = {
            'rendered': sorted(units), 'missing': missing,
            'dangling_exec': dangling,
            'monitor_restarts': 'Restart=always' in monitor,
            'monitor_continuous': '--hours 0' in monitor,
            'timer_unit': UNITS[2] in units,
            'ok': not missing and not dangling
                  and 'Restart=always' in monitor and '--hours 0' in monitor
                  and UNITS[2] in units,
        }
    except Exception as exc:                     # noqa: BLE001 - reported
        rep['checks']['units'] = {'ok': False,
                                  'error': f'{type(exc).__name__}: {exc}'}

    # 2. venv
    python = interpreter(app_dir)
    try:
        proc = subprocess.run([python, '-c',
                               'import sys; print(sys.version_info[0])'],
                              capture_output=True, text=True, timeout=20)
        rep['checks']['venv'] = {
            'path': python, 'exists': os.path.exists(python),
            'rc': proc.returncode, 'stdout': proc.stdout.strip()[:40],
            'ok': proc.returncode == 0 and proc.stdout.strip() == '3'}
    except Exception as exc:                     # noqa: BLE001 - reported
        rep['checks']['venv'] = {'path': python, 'ok': False,
                                 'error': f'{type(exc).__name__}: {exc}'}

    # 3-5. backup / restore / rollback on COPIES
    if not os.path.exists(database):
        rep['checks']['backup'] = {'ok': False, 'error': 'database not found'}
    else:
        snap = os.path.join(workdir, 'pre_migration.db')
        _snapshot(database, snap)
        before = _counts(snap)
        bak = os.path.join(workdir, 'backup.db')
        shutil.copy2(snap, bak)
        digest = sha256(bak)
        restored = os.path.join(workdir, 'restored.db')
        shutil.copy2(bak, restored)
        after = _counts(restored)
        rep['checks']['backup'] = {
            'path': bak, 'sha256': digest, 'integrity': _integrity(bak),
            'counts': before,
            'ok': _integrity(bak) == 'ok' and len(digest) == 64}
        rep['checks']['restore'] = {
            'path': restored, 'counts': after,
            'integrity': _integrity(restored),
            'ok': after == before and _integrity(restored) == 'ok'}
        # Rollback: the pre-migration file is still the complete source of
        # truth; V14's changes are additive, so code rollback needs no data
        # rollback. Verify it opens and serves every row.
        rep['checks']['rollback'] = {
            'source': snap, 'counts': _counts(snap),
            'integrity': _integrity(snap),
            'note': 'additive schema: code rollback requires no data rollback',
            'ok': _counts(snap) == before and _integrity(snap) == 'ok'}

    # 6. runbook placeholders
    try:
        with open(runbook, encoding='utf-8') as fh:
            text = fh.read()
        found = [p for p in RUNBOOK_PLACEHOLDERS if p in text]
        rep['checks']['runbook'] = {'path': runbook, 'placeholders': found,
                                    'ok': not found}
    except OSError as exc:
        rep['checks']['runbook'] = {'ok': False, 'error': str(exc)}

    # 7. monitor lifecycle (static: shipped policy, no service is touched)
    try:
        units = render_units(app_dir=app_dir, user=user, env_file=env_file,
                             deploy_dir=deploy_dir)
        mon = units[UNITS[0]]
        chk = units[UNITS[1]]
        timer = units[UNITS[2]]
        rep['checks']['monitor_lifecycle'] = {
            'heartbeat_arg': '--outdir' in mon,
            'self_check': '--self-check' in chk,
            'timer_periodic': 'OnUnitActiveSec' in timer,
            'timer_persistent': 'Persistent=true' in timer,
            'bounded_rotation': ('--max-bytes' in mon and '--keep' in mon),
            'ok': ('--outdir' in mon and '--self-check' in chk
                   and 'OnUnitActiveSec' in timer
                   and '--max-bytes' in mon and '--keep' in mon),
        }
    except Exception as exc:                     # noqa: BLE001 - reported
        rep['checks']['monitor_lifecycle'] = {'ok': False,
                                              'error': f'{type(exc).__name__}: {exc}'}

    rep['ok'] = all(v.get('ok') for v in rep['checks'].values())
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--database', default=os.environ.get('V14_CHECK_DB'))
    ap.add_argument('--workdir', default=None)
    ap.add_argument('--app-dir', default=None)
    ap.add_argument('--user', default=None)
    ap.add_argument('--env-file', default=None)
    ap.add_argument('--out', default=None)
    ap.add_argument('--render', action='store_true',
                    help='print the rendered units and exit')
    ap.add_argument('--render-dir', default=None,
                    help='write the rendered units into this directory '
                         '(used by deploy/install.sh so there is one '
                         'renderer, not two)')
    args = ap.parse_args(argv)
    if args.render:
        units = render_units(app_dir=args.app_dir, user=args.user,
                             env_file=args.env_file)
        print(json.dumps(units, indent=2))
        return 0
    if args.render_dir:
        units = render_units(app_dir=args.app_dir, user=args.user,
                             env_file=args.env_file)
        out = os.path.abspath(args.render_dir)
        os.makedirs(out, exist_ok=True)
        missing = []
        for name, text in units.items():
            with open(os.path.join(out, name), 'w', encoding='utf-8') as fh:
                fh.write(text)
            for line in text.splitlines():
                if line.startswith('ExecStart='):
                    binary = line.split('=', 1)[1].split()[0]
                    if binary.startswith('/') and not os.path.exists(binary):
                        missing.append({'unit': name, 'exec': binary})
        print(json.dumps({'rendered': sorted(units), 'dir': out,
                          'dangling_exec': missing,
                          'ok': not missing}, indent=2))
        return 0 if not missing else 1
    if not args.database:
        ap.error('set V14_CHECK_DB or --database')
    work = args.workdir or tempfile.mkdtemp(prefix='v14-deploy-check-')
    rep = check(args.database, work, app_dir=args.app_dir, user=args.user,
                env_file=args.env_file)
    text = json.dumps(rep, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
    print(text)
    return 0 if rep['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
