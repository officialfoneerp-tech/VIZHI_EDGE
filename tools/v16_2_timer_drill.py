#!/usr/bin/env python3
"""V16.2 drill: report the first completed 24-hour window automatically.

This does not deploy anything. It captures a *drill* baseline read-only from
the running deployment (systemd identities, collector, boot id, financial
fingerprint, integrity, C2 state), generates synthetic monitor evidence for the
first completed window, and runs the same `release_report` workflow the
prepared timer will run — with `window_id: auto`, `window_hours: 24` and no
explicit window dates.

The baseline and report are written to a temporary directory: the real V16.1
baseline is only captured by an approved deployment, into the configured path.

Usage:
  tools/v16_2_timer_drill.py --out research/external_tech/evidence/v16_2/
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from database.db_handler import DBHandler  # noqa: E402
from tools import deploy_preflight as dp  # noqa: E402
from tools import release_baseline as rb  # noqa: E402
from tools import release_report as rr  # noqa: E402

STAGING_DB = '/home/ubuntu/edge-staging/data/staging.db'
C2_STATE = '/home/ubuntu/c2-paper/state.json'
COLLECTOR_LOG = ('/home/ubuntu/edge-tools/research/external_tech/evidence/'
                 'reports7d/collector.log')
RELEASE_CHECKOUT = '/home/ubuntu/edge'
INTERVAL_S = 900
WINDOW_HOURS = 24


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def synthetic_samples(anchor, count, services, pid=900001):
    rows = []
    for i in range(count):
        rows.append({
            'ts': (anchor + timedelta(seconds=INTERVAL_S * i)).isoformat(),
            'ok': True, 'critical': [], 'sample_no': i + 1,
            'run_sample_no': i + 1,
            'monitor': {'pid': pid, 'run_id': 'timer-drill',
                        'restart_detected': False},
            'service_identity': services,
            'funding_observability': {'ok': True}})
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--workdir', default=None)
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    # The baseline anchors the window; the first window ended 10 minutes ago.
    anchor = (now - timedelta(hours=WINDOW_HOURS, minutes=10)) \
        .replace(second=0, microsecond=0)
    workdir = Path(args.workdir or tempfile.mkdtemp(
        prefix='v162-timer-', dir='/tmp/opencode'))
    workdir.mkdir(parents=True, exist_ok=True)
    evidence_dir = workdir / 'evidence'
    evidence_dir.mkdir(exist_ok=True)
    report = {'drill': 'first completed 24-hour window, prepared timer '
                       'semantics, actual running deployment',
              'started_utc': now.isoformat(), 'ok': False, 'steps': {}}
    try:
        head = _run(['git', '-C', RELEASE_CHECKOUT, 'rev-parse', 'HEAD'])
        commit = head.stdout.strip()
        report['deployment_commit'] = commit
        boot = open('/proc/sys/kernel/random/boot_id',
                    encoding='utf-8').read().strip()
        services = rb.service_identities()
        collector = rb.collector_identity()
        c2_state = json.loads(Path(C2_STATE).read_text())
        # The live database has not received the additive V16 migration (no
        # deployment yet). Rehearse on a consistent, disposable copy with the
        # migration applied: this is exactly what the deployed code will read,
        # and the live database is only ever backed up read-only.
        staging_copy = workdir / 'staging-copy.db'
        dp.backup(STAGING_DB, str(staging_copy))
        DBHandler(f'sqlite:///{staging_copy.as_posix()}')  # additive migration
        report['staging_copy'] = str(staging_copy)
        db_for_report = str(staging_copy)
        baseline_path = workdir / 'baseline.json'
        baseline = rb.capture(
            'v16.1', commit, db_for_report, window_start=anchor.isoformat(),
            checkout=RELEASE_CHECKOUT,
            services=services, collector=collector,
            integrity=rb.db_integrity(db_for_report),
            fingerprint=dp.financial_fingerprint(db_for_report),
            db_counts=dp.counts(db_for_report),
            boot_id=boot, now=anchor,
            c2={'cycles': c2_state.get('cycles'),
                'equity': c2_state.get('equity'),
                'positions': len(c2_state.get('positions') or [])},
            out=str(baseline_path))
        report['steps']['baseline'] = {
            'ok': True, 'path': str(baseline_path),
            'deployed_commit': baseline['deployed_commit'],
            'window_start': baseline['window_start'],
            'services': {name: {'pid': entry.get('pid'),
                                'invocation_id': entry.get('invocation_id'),
                                'active': entry.get('active')}
                         for name, entry in baseline['services'].items()},
            'collector': baseline['collector'],
            'c2_cycles': baseline['c2'].get('cycles'),
        }
        count = int(WINDOW_HOURS * 3600 // INTERVAL_S) + 1
        rows = synthetic_samples(anchor, count, services)
        with open(evidence_dir / 'monitor.jsonl', 'w', encoding='utf-8') as fh:
            for row in rows:
                fh.write(json.dumps(row) + '\n')
        config = {
            'release_id': 'v16.1',
            'window_id': 'auto',
            'window_hours': WINDOW_HOURS,
            'interval_s': INTERVAL_S,
            'title': 'V16.2 TIMER DRILL — 24-HOUR WINDOW',
            'evidence_root': str(evidence_dir),
            'staging_db': db_for_report,
            'c2_state': C2_STATE,
            'collector_log': COLLECTOR_LOG,
            'baseline': str(baseline_path),
            'output_root': str(workdir / 'reports'),
            'repo': str(workdir),
            'release_checkout': RELEASE_CHECKOUT,
            'verify_checkout_commit': True,
            'collector': {'required': True, 'interval_s': 6 * 3600},
            'require_c2': True,
        }
        summary = rr.generate(config, write=True, boot_id=boot)
        report['steps']['window'] = {
            'ok': summary['audit']['matched'] == summary['audit']['expected'],
            'window_id': summary['window_id'],
            'window': summary['window'],
            'expected': summary['audit']['expected'],
            'matched': summary['audit']['matched'],
            'duration_ok': summary['duration_ok'],
            'duplicate_records': summary['audit']['duplicate_records'],
        }
        report['steps']['report'] = {
            'ok': Path(summary['paths']['report']).is_file(),
            'verdict': summary['verdict'],
            'fails': summary['fails'],
            'report': summary['paths']['report'],
            'summary': summary['paths']['summary'],
            'collector_runs': len(summary['collector'].get('runs') or []),
            'collector_expected':
                (summary['collector'].get('log') or {}).get('expected_runs'),
            'collector_ok': summary['collector'].get('ok'),
            'c2_cycles': (summary.get('window_performance') or {})
                              .get('c2', {}).get('snapshots_in_window'),
            'verify_ok': summary['verify']['ok'],
            'verify_problems': summary['verify'].get('problems'),
            'fingerprint_problems': summary.get('fingerprint_problems'),
        }
        report['report_verdict'] = summary['verdict']
        report['ok'] = bool(report['steps']['baseline']['ok']
                            and report['steps']['window']['ok']
                            and report['steps']['report']['ok']
                            and summary['verdict'] == 'PASS')
        return report
    finally:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2,
                                            default=str) + '\n')


if __name__ == '__main__':
    result = main()
    print(json.dumps({'ok': result['ok'],
                      'verdict': result.get('report_verdict'),
                      'window_id': (result['steps'].get('window') or {})
                      .get('window_id'),
                      'fails': (result['steps'].get('report') or {})
                      .get('fails'),
                      'report': (result['steps'].get('report') or {})
                      .get('report')}, indent=2))
    sys.exit(0 if result['ok'] else 1)
