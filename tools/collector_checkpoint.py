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


# The collector schedules on wall-clock intervals and drifts by up to ~2 s
# between runs (measured: 21,600.5-21,601.6 s in the production log). A slot is
# counted as missed only once it is more than this late, so a healthy cycle is
# never reported as a miss (V16.5 round-2 audit N2/N3).
SLOT_TOLERANCE_S = 60.0


def missed_slot_count(gap_s, interval_s, tolerance_s=SLOT_TOLERANCE_S):
    """Scheduled slots that fell due before `now`, tolerating jitter.

    This is the single definition of "missed interval" in the system:
    `checkpoint()` uses it for the count, and `tools/paper_report_collector.py`
    uses it to bound its own slot ledger, so the two cannot disagree.

    Slots are due at last + k*interval; a slot counts once it is more than
    `tolerance_s` late. For a 21,600 s interval:
    21,600 s -> 0, 21,600.5 s -> 0, 46,800 s (13 h) -> 2, 90,688 s -> 4.
    """
    try:
        gap = float(gap_s)
        interval = float(interval_s)
    except (TypeError, ValueError):
        return 0
    if interval <= 0 or gap <= 0:
        return 0
    late = gap - max(0.0, float(tolerance_s))
    if late <= 0:
        return 0
    return int(late // interval)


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
            # One canonical definition, shared with the collector ledger.
            out['missed_intervals'] = missed_slot_count(gap, interval_s)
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
