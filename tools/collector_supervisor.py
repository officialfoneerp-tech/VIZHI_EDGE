#!/usr/bin/env python3
"""Run the seven-day collector under a checkpointed supervisor (V16.4).

The collector itself is a long-running loop. This supervisor:

* records the startup checkpoint (last run, gap, missed intervals) without
  fabricating observations;
* runs the collector as a child and refreshes the checkpoint from its log;
* forwards SIGTERM/SIGINT to the child and records the exit;
* exits with the child's status so a systemd unit with `Restart=always`
  restarts both the collector and this supervisor after a crash or reboot.

The state file is the recovery evidence: a reboot gap is visible, never
silently filled.
"""
import argparse
import json
import math
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.collector_checkpoint import checkpoint  # noqa: E402

DEFAULT_INTERVAL_S = 6 * 3600


def _write(path, payload):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        tmp = f'{path}.tmp'
        Path(tmp).write_text(json.dumps(payload, indent=2) + '\n')
        os.replace(tmp, path)
    except OSError:
        pass


def _boot_id():
    try:
        return open('/proc/sys/kernel/random/boot_id',
                    encoding='utf-8').read().strip()
    except OSError:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--collector', required=True)
    ap.add_argument('--db', required=True)
    ap.add_argument('--outdir', required=True)
    ap.add_argument('--log', default=None,
                    help='collector log (default <outdir>/collector.log)')
    ap.add_argument('--state', required=True)
    ap.add_argument('--interval', type=int, default=DEFAULT_INTERVAL_S)
    ap.add_argument('--days', type=float, default=7)
    ap.add_argument('--poll', type=float, default=60)
    args = ap.parse_args(argv)
    log = args.log or os.path.join(args.outdir, 'collector.log')
    boot = _boot_id()
    started = datetime.now(timezone.utc)
    previous = {}
    try:
        previous = json.loads(Path(args.state).read_text())
    except (OSError, ValueError):
        pass
    startup = checkpoint(log, args.interval, now=started, boot_id=boot)
    # The log may not exist yet after a reboot. The persisted state file is
    # then the checkpoint: compute the gap from its last run instead of
    # pretending there was no previous observation.
    if startup.get('last_run') is None and previous.get('last_run'):
        try:
            last_at = datetime.fromisoformat(
                previous['last_run']['at'])
            gap = max(0.0, (started - last_at).total_seconds())
            startup.update({
                'last_run': previous['last_run'],
                'last_ok_run': previous.get('last_ok_run')
                or previous['last_run'],
                'gap_s': round(gap, 1),
                'missed_intervals': (max(0, int(math.ceil(
                    gap / float(args.interval))) - 1)
                                     if args.interval > 0 else None)})
        except (KeyError, TypeError, ValueError):
            pass
    state = {'schema': 1, 'boot_id': boot, 'started_utc': started.isoformat(),
             'pid': os.getpid(), 'child_pid': None,
             'previous_boot_id': previous.get('boot_id'),
             'startup_gap_s': startup.get('gap_s'),
             'startup_missed_intervals': startup.get('missed_intervals'),
             'last_run': startup.get('last_run'),
             'last_ok_run': startup.get('last_ok_run'),
             'failed_runs': startup.get('failed_runs'),
             # V16.5 (audit M4): this process *is* a restart. The counter
            # used to be read and never written, so it stayed at its seed.
            'restarts': int(previous.get('restarts') or 0) + 1,
             'exits': previous.get('exits') or [],
             'last_exit': None}
    state['reboot_detected'] = bool(previous.get('boot_id')
                                    and previous['boot_id'] != boot)
    _write(args.state, state)
    cmd = [sys.executable, args.collector, '--db', args.db,
           '--outdir', args.outdir, '--interval', str(args.interval),
           '--days', str(args.days)]
    child = subprocess.Popen(cmd)
    state['child_pid'] = child.pid
    _write(args.state, state)

    def _stop(signum, _frame):
        try:
            child.terminate()
        except OSError:
            pass

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        while True:
            rc = child.poll()
            check = checkpoint(log, args.interval, boot_id=boot)
            state.update({'last_run': check.get('last_run'),
                          'last_ok_run': check.get('last_ok_run'),
                          'failed_runs': check.get('failed_runs'),
                          'last_check_utc':
                              datetime.now(timezone.utc).isoformat()})
            if rc is not None:
                state['last_exit'] = rc
                state['exits'] = (state['exits'] + [{
                    'at': datetime.now(timezone.utc).isoformat(), 'rc': rc}]
                )[-20:]
                _write(args.state, state)
                return rc if rc != 0 else 0
            _write(args.state, state)
            time.sleep(max(1.0, float(args.poll)))
    finally:
        if child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=20)
            except Exception:                     # noqa: BLE001 - reported
                child.kill()
        _write(args.state, state)


if __name__ == '__main__':
    sys.exit(main())
