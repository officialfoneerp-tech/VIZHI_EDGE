#!/usr/bin/env python3
"""V16 correction evidence: funding classification, restart RCA, safety drills.

Read-only with respect to VIZHI services, the staging database and the live
checkouts. It:

1. re-classifies the three V15 funding windows against the venues' own
   declared schedules (public, keyless endpoints), plus a settled control;
2. extracts the 2026-12-10 06:27Z interruption evidence from the systemd
   journal, apt history/dpkg log, boot identity and the C2/staging logs;
3. runs the deployment rollback drill on a disposable worktree and the
   database-recovery drill on a disposable copy of the staging DB.

Usage:
  tools/v16_verify_corrections.py --out research/external_tech/evidence/v16/
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import core.funding_schedule as fs  # noqa: E402
from core.funding_provider import (BINANCE_USDM, GATE_USDT,  # noqa: E402
                                   get_provider)
from tools import deploy_preflight as dp  # noqa: E402
from tools import deploy_rehearsal as dr  # noqa: E402

STAGING_DB = '/home/ubuntu/edge-staging/data/staging.db'
LIVE_CHECKOUT = '/home/ubuntu/edge'
INCIDENT = ('2026-12-10 06:20:00', '2026-12-10 06:40:00')


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def iso_to_ms(text):
    return int(datetime.fromisoformat(text.replace('Z', '+00:00'))
               .timestamp() * 1000)


# --------------------------------------------------------------- funding ----
FUNDING_CASES = [
    # (label, venue, pair, entry/until of the failing V15 sample)
    ('TUT before its first settlement', BINANCE_USDM, 'TUT/USDT',
     '2026-12-09T22:00:55.332012+00:00', '2026-12-09T22:12:23.225978+00:00'),
    ('ZK before its first settlement', BINANCE_USDM, 'ZK/USDT',
     '2026-12-09T22:00:55.360740+00:00', '2026-12-09T22:12:23.225978+00:00'),
    ('XAU before its first settlement', BINANCE_USDM, 'XAU/USDT',
     '2026-12-10T20:00:07.144498+00:00', '2026-12-10T20:12:39.742690+00:00'),
    ('TUT after 00:00 settlement (control)', BINANCE_USDM, 'TUT/USDT',
     '2026-12-09T22:00:55.332012+00:00', '2026-12-10T00:12:23.225978+00:00'),
]


def funding_probe():
    service = fs.FundingScheduleService(cache_path=None, persist=False)
    out = {'venue_schedules': {}, 'windows': [], 'ok': None}
    for venue, symbol in ((BINANCE_USDM, 'BTC/USDT'),
                          (BINANCE_USDM, 'TUT/USDT'),
                          (BINANCE_USDM, 'ZK/USDT'),
                          (BINANCE_USDM, 'XAU/USDT'),
                          (GATE_USDT, 'BTC/USDT')):
        sched, err = service.declared_schedule(venue, symbol)
        # Ask each venue directly too: this is two independent answers, never
        # a fallback from one venue to the other.
        direct = {}
        try:
            direct = get_provider(venue).schedule(symbol)
            direct = {k: direct.get(k) for k in
                      ('next_boundary_ms', 'interval_ms', 'source')}
        except Exception as exc:                 # noqa: BLE001 - reported
            direct = {'error': f'{type(exc).__name__}: {exc}'}
        out['venue_schedules'][f'{venue}:{symbol}'] = {
            'service': sched, 'error': err, 'direct_provider': direct}
    for label, venue, pair, since, until in FUNDING_CASES:
        verdict = service.verify_window(venue, pair, iso_to_ms(since),
                                        iso_to_ms(until))
        out['windows'].append({
            'label': label, 'venue': venue, 'pair': pair,
            'since': since, 'until': until,
            'status': verdict.get('status'),
            'reason': verdict.get('reason'),
            'interval_ms': verdict.get('interval_ms'),
            'next_boundary_ms': verdict.get('next_boundary_ms'),
            'schedule_source': verdict.get('schedule_source'),
            'settlements_in_window': len(verdict.get('settlements') or [])})
    expected = ['no_settlement', 'no_settlement', 'no_settlement', 'settled']
    out['ok'] = ([w['status'] for w in out['windows']] == expected
                 and all(v.get('service') for v in
                         out['venue_schedules'].values()))
    return out


# --------------------------------------------------------------- restart ----
def _journal(start, end, *extra):
    return run(['journalctl', '--since', start, '--until', end, '--no-pager',
                *extra]).stdout


def restart_evidence():
    start, end = INCIDENT
    boot_id = None
    try:
        boot_id = open('/proc/sys/kernel/random/boot_id',
                       encoding='utf-8').read().strip()
    except OSError:
        pass
    uptime_s = None
    try:
        uptime_s = float(open('/proc/uptime').read().split()[0])
    except (OSError, ValueError):
        pass
    boot_utc = None
    if uptime_s is not None:
        boot_utc = datetime.fromtimestamp(
            datetime.now(timezone.utc).timestamp() - uptime_s,
            tz=timezone.utc).isoformat()
    kernel = _journal(start, end, '-k')
    full = _journal(start, end)
    oom = [ln for ln in kernel.splitlines()
           if re.search(r'out of memory|oom-kill|Killed process', ln, re.I)]
    reexec = [ln for ln in full.splitlines() if 'Reexecuting' in ln]
    stops = {}
    starts = {}
    for ln in full.splitlines():
        m = re.match(r'^(\w+ \d+ \d\d:\d\d:\d\d) .*systemd\[1\]: '
                     r'(Stopping|Started) (.+?)\.service', ln)
        if not m:
            continue
        stamp, verb, unit = m.groups()
        (stops if verb == 'Stopping' else starts).setdefault(unit, stamp)
    apt = {}
    try:
        text = Path('/var/log/apt/history.log').read_text(errors='replace')
        blocks = text.split('Start-Date: ')
        for block in blocks:
            if not block.startswith('2026-12-10  06:2'):
                continue
            head = block.splitlines()[0]
            upgrades = next((ln for ln in block.splitlines()
                             if ln.startswith('Upgrade: ')), '')
            apt.setdefault('upgrades', []).append(
                {'start': head.split()[0] + ' ' + head.split()[1],
                 'upgrade': upgrades[:400]})
    except OSError:
        apt['error'] = 'apt history unreadable'
    c2_state = {}
    try:
        c2_state = json.loads(Path('/home/ubuntu/c2-paper/state.json').read_text())
    except (OSError, ValueError):
        pass
    c2_lines = [ln for ln in _journal(start, end, '-u', 'vizhi-c2-paper')
                .splitlines() if '"status"' in ln]
    c2_cycles = []
    for ln in c2_lines:
        try:
            payload = json.loads(ln[ln.index('{'):])
        except ValueError:
            continue
        c2_cycles.append({'pid': payload.get('pid'),
                          'updated': payload.get('updated'),
                          'equity': payload.get('equity'),
                          'cash': payload.get('cash'),
                          'open_positions': payload.get('open_positions'),
                          'cycles': payload.get('cycles'),
                          'error': payload.get('error')})
    staging = _journal(start, end, '-u', 'vizhi-staging-engine')
    hydration = [ln.split(']: ', 1)[-1] for ln in staging.splitlines()
                 if any(k in ln for k in ('Hydrating zone fills',
                                          'cooldowns rebuilt',
                                          'runtime started'))]
    mdb = [ln for ln in full.splitlines()
           if 'mariadbd' in ln and ('Normal shutdown' in ln
                                    or 'ready for connections' in ln)]
    monitor = [ln for ln in full.splitlines()
               if 'vizhi-stability-monitor' in ln and 'Stopping' in ln]
    libc = None
    try:
        text = Path('/var/lib/dpkg/info/libc6:arm64.postinst').read_text(
            errors='replace')
        libc = {'restarts_services': 'invoke-rc.d ${service} $idlopt'
                in text,
                'daemon_reexec': 'daemon-reexec' in text}
    except OSError:
        pass
    rebooted = None
    if boot_utc:
        rebooted = (datetime.fromisoformat(boot_utc)
                    > datetime.fromisoformat(start).replace(
                        tzinfo=timezone.utc))
    monitor_samples = []
    try:
        evidence = Path('/home/ubuntu/edge/research/external_tech/evidence/'
                        'stability_v14')
        for path in sorted(evidence.glob('monitor.jsonl*')):
            for line in path.read_text(errors='replace').splitlines():
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if str(record.get('ts', '')).startswith('2026-12-10T06:27'):
                    monitor_samples.append({
                        'file': path.name, 'ts': record.get('ts'),
                        'sample_no': record.get('sample_no'),
                        'ok': record.get('ok'),
                        'critical': record.get('critical'),
                        'pid': (record.get('monitor') or {}).get('pid')})
    except OSError:
        pass
    return {
        'incident_window_utc': list(INCIDENT),
        'host': {'boot_id': boot_id, 'uptime_s': round(uptime_s or 0, 1),
                 'boot_utc_estimate': boot_utc},
        'rebooted': rebooted,
        'monitor_samples_at_restart': monitor_samples,
        'oom_kills': oom,
        'systemd_reexec_lines': reexec,
        'service_stops': stops,
        'service_starts': starts,
        'apt_upgrades_started': apt.get('upgrades', []),
        'libc_postinst': libc,
        'mariadb_lines': mdb,
        'monitor_stop_lines': monitor,
        'c2_status_lines': c2_cycles,
        'c2_state_now': {k: c2_state.get(k) for k in
                         ('cycles', 'equity', 'cash', 'start_equity')},
        'staging_recovery_lines': hydration,
    }


# ----------------------------------------------------------------- drills ---
def safety_drills():
    work = tempfile.mkdtemp(prefix='v16-drills-', dir='/tmp/opencode')
    head = run(['git', '-C', LIVE_CHECKOUT, 'rev-parse', 'HEAD']).stdout.strip()
    out = {'workdir': work, 'live_checkout': LIVE_CHECKOUT, 'head': head}
    if not os.path.exists(STAGING_DB):
        out['error'] = 'staging DB not found'
        out['ok'] = False
        return out
    backup = os.path.join(work, 'staging-backup.db')
    out['backup'] = dp.backup(STAGING_DB, backup)
    out['db_recovery'] = dr.database_recovery_drill(backup, work)
    out['rollback_drill'] = dr.rollback_drill(LIVE_CHECKOUT, head, work)
    out['financial_fingerprint'] = dr.financial_fingerprint(backup)
    out['ok'] = bool(out['db_recovery']['ok']
                     and out['rollback_drill']['ok'])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(
        ROOT / 'research/external_tech/evidence/v16'))
    ap.add_argument('--skip-network', action='store_true')
    ap.add_argument('--skip-drills', action='store_true')
    args = ap.parse_args()
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    report = {'generated_utc': datetime.now(timezone.utc).isoformat(),
              'host': os.uname().nodename}
    if not args.skip_network:
        report['funding'] = funding_probe()
    report['restart'] = restart_evidence()
    if not args.skip_drills:
        report['drills'] = safety_drills()
    report['ok'] = (report.get('funding', {}).get('ok', True)
                    and report.get('drills', {}).get('ok', True))
    text = json.dumps(report, indent=2, default=str)
    (outdir / 'v16_correction_evidence.json').write_text(text + '\n')
    print(json.dumps({'ok': report['ok'],
                      'funding': {w['label']: w['status'] for w in
                                  report.get('funding', {}).get('windows', [])},
                      'restart_reexec': len(report['restart'][
                          'systemd_reexec_lines']),
                      'restart_stopped_units': len(report['restart'][
                          'service_stops']),
                      'drills_ok': report.get('drills', {}).get('ok'),
                      'evidence': str(outdir / 'v16_correction_evidence.json')},
                     indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
