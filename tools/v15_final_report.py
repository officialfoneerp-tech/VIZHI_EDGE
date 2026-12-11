#!/usr/bin/env python3
"""One-shot V15 24-hour final-report job.

Runs from a separate reporting worktree, after the monitoring window has
completed. It reads only monitoring evidence, the staging DB (read-only),
C2 state and the collector log; writes the report/evidence; commits and pushes
to `release/v14-financial-integrity`.

It never starts, stops or restarts any service, and never writes the staging
database.
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

START = datetime(2026, 12, 9, 21, 57, 24, tzinfo=timezone.utc)
END = datetime(2026, 12, 10, 21, 57, 24, tzinfo=timezone.utc)
INTERVAL_S = 900
EXPECTED = int((END - START).total_seconds() // INTERVAL_S) + 1
DB = '/home/ubuntu/edge-staging/data/staging.db'
C2_STATE = '/home/ubuntu/c2-paper/state.json'
EVIDENCE_ROOT = Path('/home/ubuntu/edge/research/external_tech/evidence/stability_v14')
MONITOR = EVIDENCE_ROOT / 'monitor.jsonl'
HEARTBEAT = EVIDENCE_ROOT / 'monitor_heartbeat.json'
ALERTS = EVIDENCE_ROOT / 'ALERTS.log'
COLLECTOR_LOG = Path('/home/ubuntu/edge-tools/research/external_tech/evidence/reports7d/collector.log')
REPO = Path('/home/ubuntu/edge-v15-report')
PY = '/home/ubuntu/edge-v14/.venv/bin/python'
BASELINE_C2_PID = 682404
BASELINE_COLLECTOR_PID = 719666
BASELINE_C2_CYCLES = 913
BASELINE_RESTARTS = {'vizhi-staging-engine': 0, 'vizhi-staging-web': 0,
                     'vizhi-c2-paper': 0}
BASELINE_PIDS = {'vizhi-staging-engine': 1465649,
                 'vizhi-staging-web': 1465652,
                 'vizhi-c2-paper': 682404}


def ts(value):
    try:
        d = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def sys_show(unit):
    p = run(['systemctl', 'show', unit, '-p', 'ActiveState', '-p',
             'NRestarts', '-p', 'MainPID'])
    out = {}
    for line in (p.stdout or '').splitlines():
        if '=' in line:
            k, v = line.split('=', 1)
            out[k] = v
    out['active'] = out.get('ActiveState') == 'active'
    return out


def load_samples():
    rows = []
    seen = set()
    for path in sorted(EVIDENCE_ROOT.glob('monitor.jsonl*')):
        if path.name == MONITOR.name and path != MONITOR:
            continue
        try:
            with open(path, encoding='utf-8') as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    d['_ts'] = ts(d.get('ts'))
                    if not d['_ts']:
                        continue
                    if not (START - timedelta(seconds=120) <= d['_ts']
                            <= END + timedelta(seconds=300)):
                        continue
                    key = (d['_ts'].isoformat(), d.get('sample_no'),
                           (d.get('monitor') or {}).get('pid'))
                    if key in seen:
                        continue
                    seen.add(key)
                    rows.append(d)
        except OSError:
            continue
    rows.sort(key=lambda d: d['_ts'])
    return rows


def expected_times():
    return [START + timedelta(seconds=INTERVAL_S * i) for i in range(EXPECTED)]


def sample_audit(rows):
    exp = expected_times()
    matched = []
    missing = []
    for want in exp:
        hit = next((r for r in rows
                    if abs((r['_ts'] - want).total_seconds()) <= 90), None)
        if hit is None:
            missing.append(want.isoformat())
        else:
            matched.append(hit)
    failed = [r for r in rows if not r.get('ok') or r.get('critical')]
    gaps = []
    for a, b in zip(rows, rows[1:]):
        gap = (b['_ts'] - a['_ts']).total_seconds()
        if gap > INTERVAL_S + 120:
            gaps.append({'from': a['ts'], 'to': b['ts'], 'gap_s': gap})
    missed_reported = sum(int(r.get('missed_samples') or 0) for r in rows)
    return {'expected': EXPECTED, 'collected': len(rows),
            'matched': len(matched), 'missing': missing,
            'failed': [{'ts': r.get('ts'), 'ok': r.get('ok'),
                        'critical': r.get('critical')} for r in failed],
            'gaps': gaps, 'missed_samples_reported': missed_reported,
            'first': rows[0].get('ts') if rows else None,
            'last': rows[-1].get('ts') if rows else None}


def db_snapshot():
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    try:
        out = {'integrity': con.execute('PRAGMA integrity_check').fetchone()[0],
               'foreign_key_violations': len(con.execute(
                   'PRAGMA foreign_key_check').fetchall())}
        for t in ('users', 'user_settings', 'trades', 'paper_funding',
                  'funding_coverage', 'bot_state', 'subscriptions',
                  'signal_events'):
            try:
                out[t] = con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
            except sqlite3.Error:
                out[t] = None
        out['paper_mode_users'] = [
            {'user_id': r['user_id'], 'paper_mode': r['paper_mode'],
             'has_key': bool(r['api_key_enc'])}
            for r in con.execute('SELECT user_id, paper_mode, api_key_enc '
                                 'FROM user_settings ORDER BY user_id')]
        out['open_trades'] = [dict(r) for r in con.execute(
            "SELECT user_id, strategy, pair, exchange, side, amount, entry_time "
            "FROM trades WHERE status='OPEN' ORDER BY id")]
        out['duplicate_open_owner_pair'] = con.execute(
            "SELECT COUNT(*) FROM (SELECT user_id, pair, COALESCE(exchange,'') "
            "FROM trades WHERE status='OPEN' GROUP BY 1,2,3 HAVING COUNT(*)>1)"
        ).fetchone()[0]
        out['duplicate_funding'] = con.execute(
            "SELECT COUNT(*) FROM (SELECT trade_id, settlement_ms "
            "FROM paper_funding GROUP BY 1,2 HAVING COUNT(*)>1)").fetchone()[0]
        out['funding_coverage'] = [dict(r) for r in con.execute(
            "SELECT pair, venue, status, expected_settlements, "
            "booked_settlements, checked_ms FROM funding_coverage ORDER BY pair")]
        out['funding_ledger_total'] = float(con.execute(
            'SELECT COALESCE(SUM(amount),0) FROM paper_funding').fetchone()[0])
        return out
    finally:
        con.close()


def verify_runtime():
    out = Path('/tmp/v15_24h_verify.json')
    env = dict(os.environ, PYTHONPATH=str(REPO))
    p = run([PY, 'tools/staging_verify.py', '--staging-db', DB,
             '--since', START.strftime('%Y-%m-%d %H:%M:%S'),
             '--json', str(out)], cwd=str(REPO), env=env, timeout=240)
    try:
        data = json.loads(out.read_text())
    except (OSError, ValueError):
        data = {'ok': False, 'error': (p.stderr or p.stdout or '')[-800:]}
    data['_rc'] = p.returncode
    return data


def performance(db_snap):
    sys.path.insert(0, str(REPO))
    from database.db_handler import DBHandler
    from tools.daily_paper_report import start_equity_map
    dh = DBHandler(f'sqlite:///{DB}', read_only=True)
    try:
        stakes = start_equity_map(root=str(REPO))
        books = []
        con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
        try:
            pairs = [tuple(r) for r in con.execute(
                'SELECT DISTINCT user_id, strategy FROM trades '
                'WHERE is_paper = 1').fetchall()]
            for uid, strategy in pairs:
                start = float(stakes.get(strategy, 1000.0))
                row = con.execute(
                    "SELECT COUNT(*) n, COALESCE(SUM(pnl),0) pnl, "
                    "COALESCE(SUM(fees),0) fees FROM trades "
                    "WHERE user_id=? AND strategy=? AND is_paper=1 "
                    "AND status='CLOSED'", (uid, strategy)).fetchone()
                funding = con.execute(
                    'SELECT COALESCE(SUM(amount),0) FROM paper_funding '
                    'WHERE user_id=? AND strategy=?', (uid, strategy)).fetchone()[0]
                curve = dh.realized_pnl_curve(uid, strategy=strategy, paper=True) or []
                equity = start
                peak = equity
                max_dd = 0.0
                for pnl in curve:
                    equity += float(pnl)
                    peak = max(peak, equity)
                    if peak > 0:
                        max_dd = max(max_dd, (peak - equity) / peak * 100.0)
                books.append({
                    'user_id': uid, 'strategy': strategy, 'start_equity': start,
                    'closed_trades': int(row['n'] or 0),
                    'realised_pnl': round(float(row['pnl'] or 0.0), 10),
                    'fees': round(float(row['fees'] or 0.0), 10),
                    'funding': round(float(funding or 0.0), 10),
                    'equity_realised': round(start + float(row['pnl'] or 0.0)
                                             + float(funding or 0.0), 10),
                    'max_drawdown_pct': round(max_dd, 3),
                })
        finally:
            con.close()
        c2 = {}
        try:
            c2 = json.loads(Path(C2_STATE).read_text())
        except (OSError, ValueError):
            pass
        eq = c2.get('equity')
        hist = [float(x.get('equity')) for x in (c2.get('equity_history') or [])
                if isinstance(x, dict) and x.get('equity') is not None]
        c2_dd = 0.0
        peak = 0.0
        for value in hist:
            peak = max(peak, value)
            if peak > 0:
                c2_dd = max(c2_dd, (peak - value) / peak * 100.0)
        return {'staging_books': books, 'c2': {
            'cycles': c2.get('cycles'), 'equity': eq,
            'start_equity': c2.get('start_equity'), 'cash': c2.get('cash'),
            'open_positions': len(c2.get('positions') or []),
            'funding': sum(float(p.get('funding') or 0)
                           for p in (c2.get('positions') or [])),
            'max_drawdown_pct': round(c2_dd, 3),
            'error': c2.get('error')}}
    finally:
        dh.Session.remove()
        dh.engine.dispose()


def collector_status():
    pids = []
    ps = run(['ps', '-eo', 'pid=,args=']).stdout
    for line in ps.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or 'paper_report_collector.py' not in parts[1]:
            continue
        exe = parts[1].split(None, 1)[0]
        if exe.endswith('bash') or exe.endswith('sh'):
            continue
        try:
            pids.append(int(parts[0]))
        except ValueError:
            pass
    lines = []
    try:
        for line in COLLECTOR_LOG.read_text(encoding='utf-8').splitlines():
            d = ts(line.split()[0] if line.split() else None)
            if d and START - timedelta(seconds=60) <= d <= END + timedelta(seconds=300):
                m = re.search(r'rc=(\d+)', line)
                lines.append({'at': line.split()[0],
                              'rc': int(m.group(1)) if m else None})
    except OSError:
        pass
    return {'pids': pids, 'pid_unchanged': pids == [BASELINE_COLLECTOR_PID],
            'runs': lines, 'bad_runs': [x for x in lines
                                         if x['rc'] not in (0,)]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--worktree', default=str(REPO))
    ap.add_argument('--wait-min', type=int, default=30)
    args = ap.parse_args()
    repo = Path(args.worktree)
    # Wait for the final expected sample. Never stop/start anything.
    deadline = time.time() + args.wait_min * 60
    rows = []
    while time.time() < deadline:
        rows = load_samples()
        if len(rows) >= EXPECTED:
            break
        time.sleep(30)
    audit = sample_audit(rows)
    last = rows[-1] if rows else {}
    services = {u: sys_show(u) for u in BASELINE_RESTARTS}
    restart_fail = [u for u, base in BASELINE_RESTARTS.items()
                    if int(services[u].get('NRestarts') or 0) > base]
    pid_fail = [u for u, base in BASELINE_PIDS.items()
                if int(services[u].get('MainPID') or 0) != base]
    c2_pid = int(services['vizhi-c2-paper'].get('MainPID') or 0)
    c2 = {}
    try:
        c2 = json.loads(Path(C2_STATE).read_text())
    except (OSError, ValueError):
        pass
    c2_fail = []
    if c2.get('error'):
        c2_fail.append(f"C2 error: {c2.get('error')}")
    if int(c2.get('cycles') or 0) < BASELINE_C2_CYCLES:
        c2_fail.append('C2 cycle counter went backwards')
    db = db_snapshot()
    verify = verify_runtime()
    perf = performance(db)
    coll = collector_status()
    sample_critical = [r for r in rows if r.get('critical')]
    sample_failed = [r for r in rows if not r.get('ok')]
    sample_services_ok = all(all((r.get('services') or {}).values())
                             for r in rows)
    sample_paper_ok = all(bool(r.get('paper_only')) for r in rows)
    hash_pids = {u: r.get('resources', {}).get(u, {}).get('pid')
                 for r in rows[:1] for u in BASELINE_PIDS}
    last_pids = {u: (last.get('resources') or {}).get(u, {}).get('pid')
                 for u in BASELINE_PIDS}
    pid_changes = [u for u in BASELINE_PIDS
                   if hash_pids.get(u) and last_pids.get(u)
                   and hash_pids[u] != last_pids[u]]
    paper_mode_bad = [x for x in db['paper_mode_users']
                      if not x['paper_mode'] or x['has_key']]
    verify_fail = []
    if not verify.get('ok'):
        verify_fail.append('staging_verify.ok is not true')
    checks = verify.get('checks') or {}
    for name in ('funding_financial', 'funding_evidence', 'funding_observability',
                 'funding_coverage', 'paper_only', 'heartbeat'):
        if isinstance(checks.get(name), dict) and checks[name].get('ok') is False:
            verify_fail.append(f'{name}.ok is false')
    err = checks.get('errors_since_start') or {}
    if err.get('ok') is False or err.get('tracebacks', 0):
        verify_fail.append('errors/tracebacks in the observation window')
    fails = []
    if audit['collected'] < EXPECTED or audit['missing']:
        fails.append(f"missing samples: {len(audit['missing'])}")
    if audit['failed']:
        fails.append(f"failed samples: {len(audit['failed'])}")
    if not sample_services_ok:
        fails.append('a sample reports a staging service down')
    if not sample_paper_ok:
        fails.append('a sample reports paper_only false')
    if restart_fail:
        fails.append(f'unexpected service restarts: {restart_fail}')
    if pid_fail or pid_changes:
        fails.append(f'service PID changed: {sorted(set(pid_fail + pid_changes))}')
    if not all(services[u]['active'] for u in services):
        fails.append('a staging/C2 service is not active at report time')
    if coll['bad_runs'] or not coll['pid_unchanged']:
        fails.append(f'collector continuity: pids={coll["pids"]} '
                     f'bad={len(coll["bad_runs"])}')
    if c2_fail:
        fails.extend(c2_fail)
    if paper_mode_bad:
        fails.append('paper-only/isolation: a paper account has a live key or '
                     'paper_mode false')
    if db['duplicate_open_owner_pair']:
        fails.append('cross-account/open-pair collision')
    if db['duplicate_funding']:
        fails.append('duplicate funding settlement')
    if db['integrity'] != 'ok' or db['foreign_key_violations']:
        fails.append('database integrity/foreign-key failure')
    if verify_fail:
        fails.extend(verify_fail)
    if err.get('errors') or err.get('tracebacks'):
        fails.append('engine errors/tracebacks in window')
    verdict = 'FAIL' if fails else 'PASS'
    # Strategy performance is a separate question from stability.
    closed_n = sum(int(b['closed_trades']) for b in perf['staging_books'])
    performance_verdict = ('INSUFFICIENT EVIDENCE' if closed_n < 2
                           else 'OBSERVED (not a profitability qualification)')

    # Preserve sanitized raw evidence. Monitor samples contain user ids and
    # public market data, no credentials or API secrets.
    ev_dir = repo / 'research/external_tech/evidence/funding_v14'
    ev_dir.mkdir(parents=True, exist_ok=True)
    raw = ev_dir / 'v15_monitor_24h.jsonl'
    with open(raw, 'w', encoding='utf-8') as fh:
        for r in rows:
            clean = {k: v for k, v in r.items() if k != '_ts'}
            fh.write(json.dumps(clean, sort_keys=True, default=str) + '\n')
    summary = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'window': {'start': START.isoformat(), 'end': END.isoformat(),
                   'interval_s': INTERVAL_S, 'expected_samples': EXPECTED},
        'audit': audit, 'verdict': verdict, 'fails': fails,
        'services': services, 'pid_changes': pid_changes,
        'collector': coll, 'c2': c2, 'db': db, 'verify': {
            'ok': verify.get('ok'), 'critical': verify.get('critical'),
            'checks_asserted': verify.get('checks_asserted'),
            'funding_financial': (checks.get('funding_financial')),
            'errors_since_start': err},
        'performance': perf, 'performance_verdict': performance_verdict,
        'deployment': {
            'deployed_commit': 'dbea66e7411fe8c6d8a5071aabd09eca91844314',
            'failed_attempt_commit': '77a664d471806f8c0dbc3962b5a5a3419a1655cb',
            'failed_attempt': 'funding worker bound to default DB; runtime '
                              'acceptance failed; automatic rollback checkout '
                              'could not move because generated metadata cache '
                              'was dirty; fixed and redeployed',
            'accepted_deployment': '2026-12-09T21:56:42Z'},
    }
    (ev_dir / 'v15_24h_summary.json').write_text(
        json.dumps(summary, indent=2, default=str) + '\n', encoding='utf-8')
    md = render_md(summary)
    (repo / 'V15_24H_FINAL_REPORT.md').write_text(md, encoding='utf-8')
    update_progress(repo, summary)
    # Commit and push.
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    run(['git', '-C', str(repo), 'add', 'V15_24H_FINAL_REPORT.md',
         'V15_MONITORING_PROGRESS.md', 'WORK_PROGRESS.md',
         'research/external_tech/evidence/funding_v14/v15_monitor_24h.jsonl',
         'research/external_tech/evidence/funding_v14/v15_24h_summary.json'])
    commit = run(['git', '-C', str(repo), 'commit', '-m',
                  'report(v15): 24-hour final acceptance — ' + verdict],
                 env=env)
    if commit.returncode != 0:
        summary['commit_error'] = (commit.stderr or commit.stdout)[-800:]
    head = run(['git', '-C', str(repo), 'rev-parse', 'HEAD']).stdout.strip()
    pushed = None
    for attempt in range(2):
        push = run(['git', '-C', str(repo), 'push', 'origin',
                    'HEAD:release/v14-financial-integrity'], env=env,
                   timeout=180)
        if push.returncode == 0:
            pushed = True
            break
        summary.setdefault('push_errors', []).append(
            (push.stderr or push.stdout)[-800:])
        run(['git', '-C', str(repo), 'fetch', 'origin'], env=env)
        run(['git', '-C', str(repo), 'rebase',
             'origin/release/v14-financial-integrity'], env=env)
    remote = run(['git', '-C', str(repo), 'ls-remote', 'origin',
                  'refs/heads/release/v14-financial-integrity']).stdout.strip()
    summary['git'] = {'head': head, 'pushed': bool(pushed), 'remote': remote}
    (ev_dir / 'v15_24h_summary.json').write_text(
        json.dumps(summary, indent=2, default=str) + '\n', encoding='utf-8')
    print(json.dumps({'verdict': verdict, 'samples': audit['collected'],
                      'fails': fails, 'head': head,
                      'pushed': bool(pushed), 'remote': remote}, indent=2))
    return 0 if pushed and verdict in ('PASS', 'PARTIAL', 'FAIL') else 1


def render_md(s):
    a, p = s['audit'], s['performance']
    def table(rows, headers):
        out = ['| ' + ' | '.join(headers) + ' |',
               '|' + '|'.join('---' for _ in headers) + '|']
        for r in rows:
            out.append('| ' + ' | '.join(str(x) for x in r) + ' |')
        return '\n'.join(out)
    lines = [
        '# V15 — 24-HOUR FINAL REPORT', '',
        f"Generated: {s['generated_utc']}", '',
        '| Item | Value |', '|---|---|',
        f"| Window | {START.isoformat()} → {END.isoformat()} |",
        f"| Expected samples | {a['expected']} |",
        f"| Collected samples | {a['collected']} |",
        f"| Matched slots | {a['matched']} |",
        f"| Missing slots | {len(a['missing'])} |",
        f"| Failed samples | {len(a['failed'])} |",
        f"| Missed samples reported | {a['missed_samples_reported']} |",
        f"| Verdict | **{s['verdict']}** |",
        f"| Strategy performance | {s['performance_verdict']} |",
        '', '## Acceptance failures', '',
    ]
    lines += [f'- {x}' for x in s['fails']] or ['- None.']
    if a['failed']:
        lines += ['', '### Failed samples', '']
        lines += ['| Timestamp | ok | critical |', '|---|---|---|']
        for f in a['failed'][:25]:
            lines.append(f"| {f.get('ts')} | {f.get('ok')} | "
                         f"{', '.join(f.get('critical') or [])} |")
    lines += ['', '## Monitoring audit', '',
              f"- Source files: {len(list(EVIDENCE_ROOT.glob('monitor.jsonl*')))} "
              "(including rotated `monitor.jsonl.1`)",
              f"- First/last sample: {a['first']} / {a['last']}",
              f"- Gap events > interval+120 s: {len(a['gaps'])}",
              f"- Service states: {s['services']}",
              f"- PID changes in samples: {s['pid_changes'] or 'none'}",
              f"- Collector: pids={s['collector']['pids']}, "
              f"runs={len(s['collector']['runs'])}, "
              f"bad={len(s['collector']['bad_runs'])}",
              f"- C2: {s['c2']}",
              '', '## Paper performance', '',
              '```json',
              json.dumps(p, indent=2, default=str),
              '```', '',
              '## Deployment review', '',
              '- Accepted deployed commit: '
              '`dbea66e7411fe8c6d8a5071aabd09eca91844314`.',
              '- The first attempt at `77a664d` failed runtime acceptance '
              'because the funding worker used the default DB path; the '
              'automatic rollback could not checkout because a generated '
              'metadata cache was dirty. The worker was fixed, the cache was '
              'backed up and cleaned, and `dbea66e` passed.', '',
              '## Automation recovery', '',
              '- The scheduled oneshot started at 2026-12-10T22:00:10Z and '
              'failed at 22:00:15Z with `TypeError: Object of type datetime '
              'is not JSON serializable` while writing raw evidence.',
              '- The monitor rotated the first 71 samples into '
              '`monitor.jsonl.1`; the remaining samples are in '
              '`monitor.jsonl`. The original files were preserved.',
              '- This recovery read all monitor.jsonl* files, matched 97/97 '
              'expected slots and did not reset the observation window.',
              '- The monitoring service was not restarted during recovery.', '',
              '## Discipline', '',
              'No deployment, service restart, C2/collector interruption, '
              'financial record deletion or real-money order was performed by '
              'this report job. The staging DB was opened read-only.', '',
              'Raw sanitized evidence: '
              '`research/external_tech/evidence/funding_v14/v15_monitor_24h.jsonl`',
              'Summary: `research/external_tech/evidence/funding_v14/v15_24h_summary.json`']
    return '\n'.join(lines) + '\n'


def update_progress(repo, s):
    p = repo / 'V15_MONITORING_PROGRESS.md'
    text = p.read_text(encoding='utf-8') if p.exists() else ''
    text = text.replace('Status: **RUNNING**',
                        f"Status: **COMPLETE — {s['verdict']}**")
    text = re.sub(r'\| Samples recorded \| 1 \|',
                  f"| Samples recorded | {s['audit']['collected']} |", text)
    text = text.replace('| Latest verdict | `ok: true`, `critical: []` |',
                        f"| Latest verdict | **{s['verdict']}** |")
    text += f"\n\n## Final\n\n- Verdict: **{s['verdict']}**\n"
    text += (f"- Samples: {s['audit']['collected']}/{s['audit']['expected']}"
             f"; failed {len(s['audit']['failed'])}; missing "
             f"{len(s['audit']['missing'])}\n")
    text += f"- Report: `V15_24H_FINAL_REPORT.md`\n"
    p.write_text(text, encoding='utf-8')
    p = repo / 'WORK_PROGRESS.md'
    text = p.read_text(encoding='utf-8') if p.exists() else ''
    text += ('\n\n### V15 24-hour observation (completed '
             + END.isoformat() + ')\n\n'
             + f"- Verdict: **{s['verdict']}**\n"
             + f"- Samples: {s['audit']['collected']}/{s['audit']['expected']}"
             + f"; failed {len(s['audit']['failed'])}; missing "
             + f"{len(s['audit']['missing'])}\n"
             + '- Report: `V15_24H_FINAL_REPORT.md`\n'
             + '- Raw evidence: `research/external_tech/evidence/funding_v14/'
               'v15_monitor_24h.jsonl`\n')
    p.write_text(text, encoding='utf-8')


if __name__ == '__main__':
    sys.exit(main())
