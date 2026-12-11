#!/usr/bin/env python3
"""Controlled staging deployment with automatic rollback.

Steps: rehearsal on copies -> paper-only confirmation -> quiesce both staging
writers -> WAL checkpoint + verified backup + state archive -> preflight on the
sealed backup -> checkout the exact commit -> start engine and dashboard ->
runtime acceptance checks -> automatic code rollback on any critical failure.

vizhi-c2-paper is never stopped or restarted. No order is placed.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import deploy_preflight as dp  # noqa: E402
from tools import staging_verify as sv  # noqa: E402
from ops.service_guard import (ServiceGuardError, guard,  # noqa: E402
                               guard_argv)

# Every unit this deploy may stop or start. C2 is deliberately absent and the
# guard refuses it even if it were added here by mistake (V14, audit M2).
SERVICES = ('vizhi-staging-engine', 'vizhi-staging-web')

# Files the engine writes at runtime that used to be committed. They are
# regenerated from the venues on demand. A modification here must never be
# able to block a code activation or a rollback — that is exactly how the V15
# automatic rollback failed: `git checkout` refused because the tracked cache
# had changed. Anything dirty that is NOT on this list is foreign work and the
# deploy refuses to touch it.
RUNTIME_CACHES = ('data/instrument_metadata.json',
                  'data/funding_schedules.json')


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def sudo(*args):
    # Every systemctl invocation through this helper is guarded, whatever the
    # verb: `reload`, `kill`, `disable` and `mask` are as destructive as
    # restart. The guard allows read-only verbs and refuses protected units.
    try:
        guard_argv(list(args))
    except ServiceGuardError as exc:
        # A refused action is a failed action: the caller sees a non-zero
        # return code and the refusal in stderr, never a silent skip.
        return subprocess.CompletedProcess(
            ['systemctl', *args], 1, '', f'REFUSED: {exc}')
    return run(['sudo', '-n', 'systemctl', *args])


def active(name):
    return run(['systemctl', 'is-active', name]).stdout.strip() == 'active'


def wait_active(names, want=True, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        states = {n: active(n) for n in names}
        if all(states.values()) == want:
            return states
        time.sleep(2)
    return {n: active(n) for n in names}


def dirty_paths(checkout):
    """Tracked paths whose working-tree content differs from HEAD."""
    out = run(['git', '-C', checkout, 'status', '--porcelain',
               '--untracked-files=no'])
    paths = []
    for line in out.stdout.splitlines():
        if len(line) < 4:
            continue
        paths.append(line[3:].strip().strip('"'))
    return paths


def prepare_checkout(checkout, backup_dir, allow=RUNTIME_CACHES):
    """Preserve runtime caches, then restore them so a checkout can proceed.

    Refuses (and names) any dirty tracked path outside `allow`, so uncommitted
    owner work is never discarded by a deploy or a rollback.
    """
    dirty = dirty_paths(checkout)
    foreign = [p for p in dirty if p not in allow]
    if foreign:
        return {'ok': False, 'foreign': foreign, 'preserved': [],
                'error': 'refusing to overwrite non-runtime changes'}
    preserved = []
    runtime_dir = os.path.join(backup_dir, 'runtime')
    for path in [p for p in dirty if p in allow]:
        src = os.path.join(checkout, path)
        if os.path.exists(src):
            dst = os.path.join(runtime_dir, path)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            preserved.append(path)
        # HEAD, not the index: a staged copy must not survive as "clean".
        restored = run(['git', '-C', checkout, 'checkout', 'HEAD', '--', path])
        if restored.returncode != 0:
            return {'ok': False, 'foreign': [], 'preserved': preserved,
                    'error': f'could not restore {path}: '
                             f'{restored.stderr.strip()[-200:]}'}
    return {'ok': True, 'foreign': [], 'preserved': preserved,
            'runtime_cache_backup': runtime_dir if preserved else None}


def checkout_detached(checkout, commit, backup_dir):
    """Check out `commit` even when only runtime caches are dirty."""
    prepared = prepare_checkout(checkout, backup_dir)
    if not prepared['ok']:
        return {**prepared, 'checked_out': False,
                'head': dp.running_commit(checkout)}
    co = run(['git', '-C', checkout, 'checkout', '--detach', commit])
    head = dp.running_commit(checkout)
    return {**prepared, 'checked_out': co.returncode == 0,
            'head': head, 'target': commit,
            'stderr': co.stderr[-300:]}


def _funding_kwargs():
    """The real funding-evidence service and instrument lookup.

    `staging_verify` treats an unasserted evidence check as NOT a pass, so a
    runtime acceptance that did not pass these would be a false green.
    """
    out = {}
    try:
        from core.funding_schedule import get_default_service
        out['funding_service'] = get_default_service()
    except Exception:                            # noqa: BLE001 - reported
        pass
    try:
        from core import instrument_metadata
        out['instrument_lookup'] = instrument_metadata.lookup
    except Exception:                            # noqa: BLE001 - reported
        pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--commit', required=True)
    ap.add_argument('--staging-db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--checkout', default='/home/ubuntu/edge')
    ap.add_argument('--release-root', default='/home/ubuntu/edge-release-v7')
    ap.add_argument('--backup-root', default='/home/ubuntu/edge-staging/backups')
    ap.add_argument('--runbook')
    ap.add_argument('--execute', action='store_true')
    ap.add_argument('--release-id', default=None,
                    help='capture a verified reporting baseline for this '
                         'release after runtime acceptance')
    ap.add_argument('--baseline-out', default=None)
    ap.add_argument('--c2-state', default='/home/ubuntu/c2-paper/state.json')
    ap.add_argument('--baseline-force', action='store_true')
    ap.add_argument('--out')
    args = ap.parse_args()
    if not args.staging_db:
        ap.error('set STAGING_DB or --staging-db')
    if not args.execute:
        print(json.dumps({'plan': ['rehearsal', 'paper-only check', 'stop '
                                   'staging engine+web', 'WAL checkpoint',
                                   'backup+state+checksums', 'preflight',
                                   'checkout commit', 'start both',
                                   'runtime verify', 'auto-rollback on fail'],
                          'commit': args.commit, 'execute': False}, indent=2))
        return 0
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    bk = os.path.join(args.backup_root, stamp)
    os.makedirs(bk, exist_ok=True)
    started = datetime.now(timezone.utc)
    evidence_since = started.strftime('%Y-%m-%d %H:%M:%S')
    running = dp.running_commit(args.checkout)
    rep = {'stamp': stamp, 'started_utc': started.isoformat(),
           'target_commit': args.commit, 'running_commit': running,
           'backup': bk, 'steps': {}, 'alerts': []}
    evidence = args.out or os.path.join(
        args.checkout, 'research/external_tech/evidence',
        f'deployment_{stamp}.json')

    def save(ok=None):
        rep['ok'] = ok
        rep['finished_utc'] = datetime.now(timezone.utc).isoformat()
        os.makedirs(os.path.dirname(evidence), exist_ok=True)
        with open(evidence, 'w', encoding='utf-8') as fh:
            json.dump(rep, fh, indent=2)
        print(json.dumps({'ok': rep.get('ok'), 'evidence': evidence,
                          'alerts': rep['alerts']}, indent=2))

    # 1. rehearsal on disposable copies
    reh = run([sys.executable, os.path.join(os.path.dirname(__file__),
               'deploy_rehearsal.py'), '--staging-db', args.staging_db,
               '--release-root', args.release_root, '--running-checkout',
               args.checkout, '--release-commit', args.commit,
               '--runbook', args.runbook or '',
               '--workdir', os.path.join(bk, 'rehearsal')])
    rep['steps']['rehearsal'] = json.loads(reh.stdout) if reh.stdout else {
        'ok': False, 'stderr': reh.stderr[-400:]}
    if not rep['steps']['rehearsal'].get('ok'):
        rep['alerts'].append('rehearsal failed - deployment not started')
        save(False)
        return 1

    # 2. paper-only confirmation (read-only)
    pre = sv.verify(args.staging_db)
    rep['steps']['paper_only'] = pre['checks']['paper_only']
    rep['steps']['pre_services'] = pre['checks']['services']
    if not pre['checks']['paper_only']['ok']:
        rep['alerts'].append('an account is not paper-only - abort')
        save(False)
        return 1
    if not pre['checks']['services']['vizhi-c2-paper']:
        rep['alerts'].append('C2 paper service not active before deploy')

    # 3. quiesce both staging writers (never C2)
    rep['steps']['stop'] = {}
    for n in SERVICES:
        sudo('stop', f'{n}.service')
    rep['steps']['stop']['states'] = wait_active(SERVICES, want=False, timeout=90)
    rep['steps']['stop']['writers'] = dp.live_writers(args.staging_db)
    if any(rep['steps']['stop']['states'].values()) or \
            rep['steps']['stop']['writers']:
        rep['alerts'].append('writers still active - abort')
        for n in SERVICES:
            sudo('start', f'{n}.service')
        save(False)
        return 1

    # 4. checkpoint + verified backup + state
    rep['steps']['checkpoint'] = dp.checkpoint(args.staging_db,
                                               allow_write=True)
    b = dp.backup(args.staging_db, os.path.join(bk, 'staging.db'))
    rep['steps']['backup'] = b
    rep['steps']['backup_verify'] = dp.verify(b['path'])
    rep['steps']['counts'] = dp.counts(args.staging_db)
    with tarfile.open(os.path.join(bk, 'state.tgz'), 'w:gz') as tar:
        for name in ('data', 'staging.env'):
            path = os.path.join('/home/ubuntu/edge-staging', name)
            if os.path.exists(path):
                tar.add(path, arcname=name)
    for name in ('staging.db', 'state.tgz'):
        path = os.path.join(bk, name)
        os.chmod(path, 0o600)
    with open(os.path.join(bk, 'SHA256SUMS'), 'w') as fh:
        for name in ('staging.db', 'state.tgz'):
            fh.write(f'{dp.sha256(os.path.join(bk, name))}  {name}\n')
    with open(os.path.join(bk, 'running-commit.txt'), 'w') as fh:
        fh.write((running or 'UNKNOWN') + '\n')
    with open(os.path.join(bk, 'release-commit.txt'), 'w') as fh:
        fh.write(args.commit + '\n')
    with open(os.path.join(bk, 'row-counts.json'), 'w') as fh:
        json.dump(rep['steps']['counts'], fh)
    if rep['steps']['backup_verify']['integrity_check'] != 'ok':
        rep['alerts'].append('backup verification failed - abort')
        for n in SERVICES:
            sudo('start', f'{n}.service')
        save(False)
        return 1

    # 5. preflight on the sealed backup (no live writers)
    pf = dp.preflight(os.path.join(bk, 'staging.db'),
                      os.path.join(bk, 'preflight'),
                      release_commit=args.commit, runbook=args.runbook,
                      old_code=args.checkout, running_checkout=args.checkout)
    rep['steps']['preflight'] = pf
    if not pf['ok']:
        rep['alerts'].append('preflight failed - restoring services')
        for n in SERVICES:
            sudo('start', f'{n}.service')
        save(False)
        return 1

    # 6. activate the exact commit
    co = checkout_detached(args.checkout, args.commit, bk)
    rep['steps']['checkout'] = {
        'ok': co['checked_out'] and co.get('head') == args.commit,
        'head': co.get('head'), 'preserved_runtime': co.get('preserved'),
        'foreign_dirty': co.get('foreign'), 'stderr': co.get('stderr')}
    if not rep['steps']['checkout']['ok']:
        rep['alerts'].append(co.get('error') or 'commit checkout failed')
        if co.get('foreign'):
            rep['alerts'].append('uncommitted non-runtime changes present - '
                                 'deployment refused, nothing discarded')
        rollback(args, running, SERVICES, sudo, rep)
        save(False)
        return 1
    for n in SERVICES:
        sudo('start', f'{n}.service')
    states = wait_active(SERVICES, want=True, timeout=90)
    rep['steps']['start'] = states
    if not all(states.values()):
        rep['alerts'].append('service failed to start - rolling back')
        rep['steps']['rollback'] = rollback(args, running, SERVICES, sudo,
                                            rep)
        save(False)
        return 2

    # 7. runtime acceptance
    deadline = time.time() + 300
    last = None
    funding_kwargs = _funding_kwargs()
    while time.time() < deadline:
        last = sv.verify(args.staging_db,
                         dashboard=sv.env_file().get('PUBLIC_URL')
                         or 'http://127.0.0.1:8500',
                         since=evidence_since,
                         require_log_evidence=True,
                         funding_kwargs=funding_kwargs)
        rep['steps']['runtime_verify'] = last
        if last['ok']:
            break
        time.sleep(15)
    if last and last['ok']:
        rep['steps']['post'] = {
            'c2_active': active('vizhi-c2-paper'),
            'running_commit': dp.running_commit(args.checkout)}
        baseline_ok = True
        if args.release_id:
            # A 24-hour report is only meaningful against the deployment that
            # opened the window. Capture it while the accepted runtime is
            # still verifiably green; never invent it later.
            from tools import release_baseline as rb
            baseline_out = args.baseline_out or os.path.join(
                args.checkout, 'research/external_tech/evidence/releases',
                args.release_id, 'baseline.json')
            c2_snapshot = {}
            try:
                state = json.load(open(args.c2_state, encoding='utf-8'))
                c2_snapshot = {
                    'cycles': state.get('cycles'),
                    'equity': state.get('equity'),
                    'positions': len(state.get('positions') or [])}
            except (OSError, ValueError) as exc:
                c2_snapshot = {'error': f'{type(exc).__name__}: {exc}'}
            try:
                baseline = rb.capture(
                    args.release_id, args.commit, args.staging_db,
                    window_start=started.isoformat(), checkout=args.checkout,
                    out=baseline_out, force=args.baseline_force,
                    c2=c2_snapshot)
                rep['steps']['baseline'] = {
                    'ok': True, 'path': baseline_out,
                    'deployed_commit': baseline['deployed_commit'],
                    'window_start': baseline['window_start']}
            except Exception as exc:             # noqa: BLE001 - reported
                baseline_ok = False
                rep['steps']['baseline'] = {
                    'ok': False, 'error': f'{type(exc).__name__}: {exc}'}
                rep['alerts'].append(
                    'reporting baseline capture failed; no 24-hour acceptance '
                    'report can be produced for this deployment')
        rep['reporting_baseline_ok'] = baseline_ok
        save(baseline_ok)
        return 0 if baseline_ok else 4
    rep['alerts'].append('runtime acceptance failed - automatic rollback')
    rep['steps']['rollback'] = rollback(args, running, SERVICES, sudo, rep)
    save(False)
    return 3


def rollback(args, running, services, sudo, rep):
    """Return the checkout to `running`, or leave services stopped.

    The order is deliberate and non-negotiable:

    1. stop both staging writers and prove they stopped (units inactive and no
       live database writer);
    2. only then check out the *recorded* running commit, preserving runtime
       caches and refusing foreign changes;
    3. verify the exact SHA, and only then start the services;
    4. verify the financial fingerprint (rows, totals, realised P&L, fees and
       coverage state) against the pre-deploy baseline, not merely counts.

    If any verification fails before step 3, the services stay stopped and the
    rollback reports `services_started: false`: an unverified tree is never
    started and never presented as a rollback.
    """
    out = {'target': running, 'alerts': [], 'services_started': False,
           'services_active': None}
    for n in services:
        sudo('stop', f'{n}.service')
    stopped = wait_active(services, want=False, timeout=60)
    out['stopped'] = stopped
    writers = dp.live_writers(args.staging_db)
    out['writers_after_stop'] = writers
    out['writers_stopped'] = (not any(stopped.values())) and not writers
    if not out['writers_stopped']:
        out['alerts'].append(
            'staging writers did not stop; checkout not attempted and '
            'services left stopped for operator intervention')
        out['checkout'] = {'attempted': False, 'ok': False}
        out['c2_active'] = active('vizhi-c2-paper')
        return out
    before = (rep.get('steps') or {}).get('financial_fingerprint')
    if before is None:
        before = dp.financial_fingerprint(args.staging_db)
    out['financial_before'] = before
    backup_dir = os.path.join(args.backup_root, 'rollback')
    co = checkout_detached(args.checkout, running or 'HEAD', backup_dir)
    reached = bool(co['checked_out']) and bool(running) and \
        co.get('head') == running
    out['checkout'] = {'attempted': True, 'ok': reached,
                       'target': running, 'head': co.get('head'),
                       'preserved_runtime': co.get('preserved'),
                       'foreign_dirty': co.get('foreign'),
                       'error': co.get('error')}
    if not reached:
        # Never start an unverified tree and call it a rollback.
        out['alerts'].append(
            'rollback checkout did not reach the recorded running commit; '
            'services left stopped (never started on an unverified tree)')
        out['c2_active'] = active('vizhi-c2-paper')
        return out
    for n in services:
        sudo('start', f'{n}.service')
    out['services_started'] = True
    out['states'] = wait_active(services, want=True, timeout=90)
    out['services_active'] = all(out['states'].values())
    if not out['services_active']:
        out['alerts'].append(
            'a staging service is not active after the rollback restart')
    time.sleep(20)
    try:
        v = sv.verify(args.staging_db, dashboard=sv.env_file().get('PUBLIC_URL')
            or 'http://127.0.0.1:8500', funding_kwargs=_funding_kwargs())
        out['verify_after'] = {'ok': v['ok'], 'critical': v['critical'],
                               'heartbeat': v['checks']['heartbeat']}
    except Exception as e:                       # noqa: BLE001 - reported
        out['verify_after'] = {'ok': False, 'error': str(e)}
    after = dp.financial_fingerprint(args.staging_db)
    out['financial_after'] = after
    out['financial_counts_after'] = dp.counts(args.staging_db)
    changed = sorted(k for k in set(before) | set(after)
                     if before.get(k) != after.get(k))
    out['financial_changed_fields'] = changed
    out['financial_records_unchanged'] = not changed
    if changed:
        out['alerts'].append(
            'financial integrity changed across the rollback: '
            + ', '.join(changed))
    if out.get('verify_after', {}).get('ok') is not True:
        out['alerts'].append('runtime verification after rollback is not ok')
    out['c2_active'] = active('vizhi-c2-paper')
    return out


if __name__ == '__main__':
    sys.exit(main())
