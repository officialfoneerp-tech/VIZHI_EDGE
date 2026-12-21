#!/usr/bin/env python3
"""Seven-day paper-data collector — restart-safe and gap-aware (V14).

The V13 collector was a 25-line loop with no state: a restart silently moved
the schedule, a missed tick left no trace, and nothing recorded whether the
financial fields in a report were complete. This one keeps a durable state
file next to the evidence and:

* never deletes or rewrites an existing report (append-only evidence);
* records every run, its return code and the slot it belongs to;
* on restart, computes the slots that were missed while it was down and
  logs them as `missed_slots` instead of pretending the window was continuous;
* validates the financial completeness of each report it writes (funding,
  mark-to-market equity, fees, unrealised) and records the verdict;
* records the **deployment boundary** (running commit, database file) with
  every run, so a series that spans the H1/H2 fix is never compared as if the
  numbers meant the same thing on both sides;
* is idempotent: a slot that already produced a report is not re-collected.

Exit code is non-zero only when the *collection itself* fails; a report with
incomplete financial fields is recorded as `partial`, not hidden.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DEFAULT_OUTDIR = os.path.join(ROOT, 'research/external_tech/evidence/reports7d')
STATE_NAME = 'collector_state.json'


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


def parse(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def load_state(path, interval_s, now):
    try:
        with open(path, encoding='utf-8') as fh:
            state = json.load(fh)
        if not isinstance(state, dict):
            raise ValueError('state is not an object')
    except (OSError, ValueError):
        state = {'created_utc': iso(now), 'runs': [], 'missed_slots': [],
                 'interval_s': interval_s, 'history_preserved': True}
    state.setdefault('runs', [])
    state.setdefault('missed_slots', [])
    state.setdefault('interval_s', interval_s)
    return state


def save_state(path, state):
    tmp = f'{path}.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(state, fh, indent=2, default=str)
    os.replace(tmp, path)


try:
    from tools.collector_checkpoint import SLOT_TOLERANCE_S
except Exception:                                    # noqa: BLE001 - standalone
    SLOT_TOLERANCE_S = 60.0


def missed_slots(state, interval_s, now):
    """Slots the collector should have collected but did not.

    Derived from the LAST RUN's timestamp only: past misses are already in the
    state file, so a restart cannot invent them twice.
    """
    runs = [r for r in state.get('runs', []) if r.get('finished_utc')]
    if not runs:
        return []
    last = parse(runs[-1]['finished_utc'])
    if last is None:
        return []
    have = {r.get('slot_utc') for r in runs}
    out = []
    # Same boundary as collector_checkpoint.missed_slot_count(): a slot counts
    # once it is more than the tolerance late, so the ledger and the checkpoint
    # report the same number for the same gap (V16.5 round-2 audit N2).
    slot = last + timedelta(seconds=interval_s)
    while slot <= now - timedelta(seconds=SLOT_TOLERANCE_S):
        key = iso(slot)
        if key not in have:
            out.append(key)
        slot += timedelta(seconds=interval_s)
    return out


def deployment_boundary(checkout):
    commit, branch = None, None
    try:
        commit = subprocess.run(['git', '-C', checkout, 'rev-parse', 'HEAD'],
                                capture_output=True, text=True,
                                timeout=10).stdout.strip() or None
        branch = subprocess.run(['git', '-C', checkout, 'rev-parse',
                                 '--abbrev-ref', 'HEAD'],
                                capture_output=True, text=True,
                                timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        pass
    return {'checkout': checkout, 'commit': commit, 'branch': branch}


def financial_validity(report):
    """What a report can and cannot prove about money (objective, code-level).

    V22 P0-5: a valuation explicitly labelled unavailable (with per-position
    reasons) is not 'complete'. It is listed separately in
    `explicit_unavailable`; unexplained missing fields remain `problems`.
    """
    problems, unavailable, books = [], [], 0
    for b in report.get('books') or []:
        books += 1
        label = f"{b.get('user_id')}/{b.get('strategy')}"
        if b.get('source') != 'staging':
            continue
        if b.get('equity') is None:
            problems.append(f'{label}: missing equity')
        reasons = b.get('unavailable_reasons') or []
        explicit_unavailable = (b.get('valuation') == 'unavailable'
                                and bool(reasons))
        for field in ('funding', 'fees', 'equity_mtm'):
            if field not in b or b.get(field) is None:
                if field == 'equity_mtm' and explicit_unavailable:
                    for r in reasons:
                        unavailable.append({
                            'book': label, 'field': field,
                            'pair': r.get('pair'), 'venue': r.get('venue'),
                            'reason': r.get('reason') or 'mark unavailable'})
                else:
                    problems.append(f'{label}: missing {field}')
        if 'unrealised' in b or 'unrealised_pnl' in b:
            value = b.get('unrealised', b.get('unrealised_pnl'))
        else:
            value = None
            problems.append(f'{label}: missing unrealised')
        if value is None:
            if explicit_unavailable:
                for r in reasons:
                    unavailable.append({
                        'book': label, 'field': 'unrealised_pnl',
                        'pair': r.get('pair'), 'venue': r.get('venue'),
                        'reason': r.get('reason') or 'mark unavailable'})
            elif 'unrealised' in b or 'unrealised_pnl' in b:
                problems.append(f'{label}: missing unrealised')
        state = b.get('funding_evidence_state')
        if state in ('missing', 'stale', 'unreadable'):
            problems.append(f'{label}: funding evidence {state}')
        if b.get('marks_refused'):
            problems.append(f"{label}: {len(b['marks_refused'])} mark(s) refused")
    complete = bool(books) and not problems and not unavailable
    return {'books': books, 'problems': problems[:20],
            'explicit_unavailable': unavailable[:20],
            'explicit_unavailable_count': len(unavailable),
            'complete': complete,
            'status': 'complete' if complete else 'partial',
            'valuation_status': ('complete' if complete else
                                 ('unavailable' if unavailable and not problems
                                  else 'partial'))}


def slot_key(now, interval_s):
    """Which collection slot an instant belongs to (idempotency key)."""
    bucket = int(now.timestamp() // max(1, interval_s))
    return str(bucket)


def already_done(state, key):
    """This slot already produced a successful run (restart guard)."""
    return any(r.get('slot_key') == key and r.get('rc') == 0
               and not r.get('error') for r in state.get('runs', []))


def collect(args, outdir, state):
    tool = os.path.join(ROOT, 'tools', 'daily_paper_report.py')
    now = datetime.now(timezone.utc)
    slot = iso(now)
    run = {'slot_utc': slot, 'slot_key': slot_key(now, args.interval),
           'started_utc': iso(datetime.now(timezone.utc)),
           'boundary': deployment_boundary(ROOT)}
    if already_done(state, run['slot_key']) and not args.force:
        run.update({'finished_utc': iso(datetime.now(timezone.utc)),
                    'rc': 0, 'skipped': 'report for this slot already exists'})
        return run
    cmd = [sys.executable, tool, '--staging-db', args.db, '--outdir', outdir]
    if os.environ.get('VIZHI_NO_MARKS', '') not in ('', '0', 'false'):
        cmd.append('--no-marks')
    proc = subprocess.run(cmd, capture_output=True, text=True)
    run.update({'rc': proc.returncode,
                'finished_utc': iso(datetime.now(timezone.utc))})
    if proc.returncode == 0:
        try:
            name = [f for f in os.listdir(outdir)
                    if f.startswith('paper_report_')
                    and f.endswith('.json')]
            if name:
                with open(os.path.join(outdir, sorted(name)[-1]),
                          encoding='utf-8') as fh:
                    run['financial_validity'] = financial_validity(json.load(fh))
        except (OSError, ValueError) as exc:
            run['financial_validity'] = {'status': 'unknown',
                                         'problems': [str(exc)]}
    else:
        run['error'] = (proc.stdout + proc.stderr)[-800:]
    return run


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--days', type=float, default=7,
                    help='0 = run until stopped (systemd unit)')
    ap.add_argument('--interval', type=int, default=6 * 3600)
    ap.add_argument('--db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--outdir', default=os.environ.get('REPORTS7D_DIR',
                                                       DEFAULT_OUTDIR))
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--force', action='store_true',
                    help='re-collect even when this slot has a report')
    args = ap.parse_args(argv)
    if not args.db:
        ap.error('set STAGING_DB or --db')
    os.makedirs(args.outdir, exist_ok=True)
    state_path = os.path.join(args.outdir, STATE_NAME)
    log_path = os.path.join(args.outdir, 'collector.log')

    def log(line):
        with open(log_path, 'a', encoding='utf-8') as fh:
            fh.write(line + '\n')
        print(line, flush=True)

    state = load_state(state_path, args.interval, datetime.now(timezone.utc))
    missed = missed_slots(state, args.interval, datetime.now(timezone.utc))
    if missed:
        known = {m.get('slot_utc') for m in state['missed_slots']}
        for slot in missed:
            if slot not in known:
                state['missed_slots'].append({'slot_utc': slot,
                                              'detected_utc': iso(
                                                  datetime.now(timezone.utc)),
                                              'reason': 'collector not running'})
        log(f'{iso(datetime.now(timezone.utc))} GAP missed={len(missed)} '
            f'slots (recorded, not back-filled: reports are point-in-time)')
    save_state(state_path, state)

    end = None if args.days <= 0 else time.time() + args.days * 86400
    while True:
        started = time.time()
        try:
            run = collect(args, args.outdir, state)
        except Exception as exc:                 # noqa: BLE001 - reported
            run = {'slot_utc': iso(datetime.now(timezone.utc)),
                   'finished_utc': iso(datetime.now(timezone.utc)), 'rc': 1,
                   'error': f'{type(exc).__name__}: {exc}'}
        state['runs'].append(run)
        state['last_run_utc'] = run['finished_utc']
        save_state(state_path, state)
        validity = (run.get('financial_validity') or {}).get('status', 'n/a')
        log(f"{run['finished_utc']} rc={run['rc']} "
            f"financials={validity}"
            + (f" skipped={run['skipped']}" if run.get('skipped') else '')
            + (f" error={run['error'][:300]}" if run.get('error') else ''))
        if args.once or (end is not None and time.time() >= end):
            return 0 if run.get('rc') == 0 else 1
        time.sleep(max(1.0, args.interval - (time.time() - started)))


if __name__ == '__main__':
    sys.exit(main())
