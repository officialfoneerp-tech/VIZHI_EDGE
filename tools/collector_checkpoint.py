#!/usr/bin/env python3
"""Collector checkpoint and continuity evidence (V16.4).

The seven-day collector is a long-running process. Before V16.4 it was started
with `nohup`, so a host reboot killed it permanently and the 24-hour report
correctly failed its collector-continuity check.

This module turns the existing collector log into an explicit checkpoint:
last successful run, last attempt, observed cadence, the startup gap and the
number of missed intervals. It **never fabricates a run**: a missed interval is
reported as missed, not inserted.

Modes:
  --check   parse, write the state file, exit 1 when the last successful run is
            older than `--max-age-s` (used by boot verification)
  default   parse and write the state file only
"""
import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

LOG_LINE = re.compile(
    r'^(?P<ts>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?\+00:00)\s+rc=(?P<rc>-?\d+)')


def _ts(value):
    return datetime.fromisoformat(value)


def parse_log(path):
    runs = []
    try:
        with open(path, encoding='utf-8', errors='replace') as fh:
            for line in fh:
                match = LOG_LINE.match(line.strip())
                if match:
                    runs.append({'at': match.group('ts'),
                                 'rc': int(match.group('rc'))})
    except OSError:
        return None, f'unreadable: {path}'
    return runs, None


def checkpoint(log_path, interval_s=6 * 3600, max_age_s=None, now=None,
               boot_id=None):
    now = now or datetime.now(timezone.utc)
    runs, error = parse_log(log_path)
    out = {'schema': 1, 'generated_utc': now.isoformat(),
           'log': str(log_path), 'interval_s': int(interval_s),
           'readable': runs is not None,
           'boot_id': boot_id or _boot_id(),
           'runs': len(runs or []),
           'failed_runs': len([r for r in (runs or []) if r['rc'] != 0]),
           'last_run': (runs[-1] if runs else None),
           'last_ok_run': next((r for r in reversed(runs or [])
                                if r['rc'] == 0), None),
           'gap_s': None, 'missed_intervals': None,
           'stale': False, 'error': error}
    last = out['last_ok_run'] or out['last_run']
    if last:
        gap = max(0.0, (now - _ts(last['at'])).total_seconds())
        out['gap_s'] = round(gap, 1)
        if interval_s > 0:
            # Missed scheduled slots = slots strictly *before* now. An exactly
            # on-schedule log (gap == interval) has one slot due now, not one
            # missed; a 13 h gap over a 6 h interval has two (V16.5, audit M2).
            out['missed_intervals'] = max(
                0, int(math.ceil(gap / float(interval_s))) - 1)
        if last['rc'] != 0:
            out['last_ok_run'] = out['last_ok_run']  # already None if no rc=0
    if max_age_s is not None and last is not None:
        out['stale'] = out['gap_s'] > float(max_age_s)
    elif max_age_s is not None:
        out['stale'] = True
    # V16.5 (audit M1): a log whose only runs failed must not read as OK.
    out['ok'] = bool(out['readable'] and out['last_ok_run'] is not None
                     and not out['stale'])
    return out


def _boot_id():
    try:
        return open('/proc/sys/kernel/random/boot_id',
                    encoding='utf-8').read().strip()
    except OSError:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--log', required=True)
    ap.add_argument('--state', default=None)
    ap.add_argument('--interval', type=int, default=6 * 3600)
    ap.add_argument('--max-age-s', type=float, default=None)
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args(argv)
    out = checkpoint(args.log, args.interval,
                     max_age_s=args.max_age_s if args.check else None)
    if args.state:
        Path(args.state).parent.mkdir(parents=True, exist_ok=True)
        tmp = f'{args.state}.tmp'
        Path(tmp).write_text(json.dumps(out, indent=2) + '\n')
        os.replace(tmp, args.state)
    print(json.dumps(out, indent=2))
    if args.check:
        return 0 if out['ok'] else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
