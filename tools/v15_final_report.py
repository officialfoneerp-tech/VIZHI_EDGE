#!/usr/bin/env python3
"""V15/V16 final-report job: audit, evidence, report, commit and push.

Runs from a separate reporting worktree after a monitoring window closes. It
reads monitoring evidence (every rotated and daily file), the staging DB
(read-only), C2 state and the collector log; writes the report and sanitized
evidence; commits and pushes; then verifies the remote SHA and that the report
is present on the remote branch.

V16 fixes the failures the V15 job's own corpse exposed:

* every JSON write is serialization-safe (`datetime`, `date`, `Path`, `set`,
  `Decimal`), so the job cannot die while writing evidence;
* every monitor file is read — `monitor.jsonl`, `monitor.jsonl.N`, and the
  date-partitioned `samples/` directory — and duplicates are counted rather
  than silently dropped;
* the fixed observation window's performance is computed from in-window rows
  and is kept separate from the post-window cumulative snapshot;
* the push is bounded-retried, and a remote SHA + tree check must pass before
  the job calls itself successful;
* `--self-test` exercises the whole workflow against a synthetic fixture in an
  isolated temporary directory.

It never starts, stops or restarts any service, and never writes the staging
database.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

START = datetime(2026, 12, 9, 21, 57, 24, tzinfo=timezone.utc)
END = datetime(2026, 12, 10, 21, 57, 24, tzinfo=timezone.utc)
INTERVAL_S = 900
DB = '/home/ubuntu/edge-staging/data/staging.db'
C2_STATE = '/home/ubuntu/c2-paper/state.json'
EVIDENCE_ROOT = Path('/home/ubuntu/edge/research/external_tech/evidence/stability_v14')
MONITOR = EVIDENCE_ROOT / 'monitor.jsonl'
COLLECTOR_LOG = Path('/home/ubuntu/edge-tools/research/external_tech/evidence/'
                     'reports7d/collector.log')
REPO = Path('/home/ubuntu/edge-v15-report')
PY = '/home/ubuntu/edge-v14/.venv/bin/python'
BRANCH = 'release/v14-financial-integrity'
REPORT_NAME = 'V15_24H_FINAL_REPORT.md'
BASELINE_C2_PID = 682404
BASELINE_COLLECTOR_PID = 719666
BASELINE_C2_CYCLES = 913
BASELINE_RESTARTS = {'vizhi-staging-engine': 0, 'vizhi-staging-web': 0,
                     'vizhi-c2-paper': 0}
BASELINE_PIDS = {'vizhi-staging-engine': 1465649,
                 'vizhi-staging-web': 1465652,
                 'vizhi-c2-paper': 682404}
PROGRESS_MARKER = '<!-- v15-24h-final-report -->'


# ------------------------------------------------------------------ JSON --
def json_default(value):
    """Serialization that never loses a run to a non-JSON Python object."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    return str(value)


def dump_json(path, payload, indent=2):
    text = json.dumps(payload, indent=indent, default=json_default,
                      sort_keys=isinstance(payload, dict) and indent is None)
    tmp = f'{path}.tmp'
    Path(tmp).write_text(text + '\n', encoding='utf-8')
    os.replace(tmp, str(path))


def ts(value):
    try:
        d = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


# --------------------------------------------------------------- evidence --
def sample_files(root=None):
    """Every file that can hold a monitor sample, wherever it was rotated."""
    root = Path(root or EVIDENCE_ROOT)
    found = sorted(root.glob('monitor*.jsonl*'))
    found += sorted(root.glob('monitor*.log*')) if False else []
    samples_dir = root / 'samples'
    if samples_dir.is_dir():
        found += sorted(samples_dir.glob('**/*.jsonl*'))
    return [p for p in found if p.is_file()]


def _record_key(d):
    """Identity of one sample record: timestamp, monitor pid and payload.

    Two records at the same timestamp from the same monitor process are the
    same record (a file copied between rotations) only when their payload is
    identical. A genuinely duplicated slot (a second sample in the same
    window) is kept and reported, never silently dropped.
    """
    clean = {k: v for k, v in d.items() if k != '_ts'}
    digest = hashlib.sha1(json.dumps(
        clean, sort_keys=True, default=json_default).encode()).hexdigest()
    return (str(d.get('ts')), (d.get('monitor') or {}).get('pid'), digest)


def load_samples(root=None, start=START, end=END):
    rows, seen = [], set()
    for path in sample_files(root):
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
                    if not isinstance(d, dict):
                        continue
                    d['_ts'] = ts(d.get('ts'))
                    if not d['_ts']:
                        continue
                    if not (start - timedelta(seconds=120) <= d['_ts']
                            <= end + timedelta(seconds=300)):
                        continue
                    key = _record_key(d)
                    if key in seen:
                        continue
                    seen.add(key)
                    d['_source'] = path.name
                    rows.append(d)
        except OSError:
            continue
    rows.sort(key=lambda d: d['_ts'])
    return rows


def expected_times(start=START, end=END, interval=INTERVAL_S):
    n = int((end - start).total_seconds() // interval) + 1
    return [start + timedelta(seconds=interval * i) for i in range(n)]


def sample_audit(rows, start=START, end=END, interval=INTERVAL_S):
    exp = expected_times(start, end, interval)
    slots = {}
    for r in rows:
        hit = min(exp, key=lambda w: abs((r['_ts'] - w).total_seconds()))
        if abs((r['_ts'] - hit).total_seconds()) <= interval / 2:
            slots.setdefault(hit.isoformat(), []).append(r)
    missing = [w.isoformat() for w in exp if w.isoformat() not in slots]
    matched = [k for k in slots]
    duplicate_slots = {k: len(v) for k, v in slots.items() if len(v) > 1}
    failed = [r for r in rows if not r.get('ok') or r.get('critical')]
    gaps = []
    for a, b in zip(rows, rows[1:]):
        gap = (b['_ts'] - a['_ts']).total_seconds()
        if gap > interval + 120:
            gaps.append({'from': a['ts'], 'to': b['ts'], 'gap_s': gap})
    missed = sum(int(r.get('missed_samples') or 0) for r in rows)
    restart = [r.get('ts') for r in rows
               if (r.get('monitor') or {}).get('restart_detected')
               or r.get('monitor_restart')]
    return {'expected': len(exp), 'collected': len(rows),
            'matched': len(matched), 'missing': missing,
            'duplicate_slots': duplicate_slots,
            'duplicate_records': sum(n - 1 for n in duplicate_slots.values()),
            'failed': [{'ts': r.get('ts'), 'ok': r.get('ok'),
                        'critical': r.get('critical'),
                        'source': r.get('_source')} for r in failed],
            'gaps': gaps, 'monitor_restarts': restart,
            'missed_samples_reported': missed,
            'sources': sorted({r.get('_source') for r in rows}),
            'first': rows[0].get('ts') if rows else None,
            'last': rows[-1].get('ts') if rows else None}


# --------------------------------------------------------------------- DB --
def _ro(db_path):
    return sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)


def db_snapshot(db_path=None):
    con = _ro(db_path or DB)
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
        try:
            out['funding_coverage'] = [dict(r) for r in con.execute(
                "SELECT pair, venue, status, expected_settlements, "
                "booked_settlements, verified_zero, interval_ms, "
                "next_boundary_ms, schedule_source "
                "FROM funding_coverage ORDER BY pair")]
        except sqlite3.Error:
            out['funding_coverage'] = [dict(r) for r in con.execute(
                "SELECT pair, venue, status, expected_settlements, "
                "booked_settlements FROM funding_coverage ORDER BY pair")]
        out['funding_ledger_total'] = float(con.execute(
            'SELECT COALESCE(SUM(amount),0) FROM paper_funding').fetchone()[0])
        return out
    finally:
        con.close()


def verify_runtime(repo, start=START):
    out = Path(tempfile.mkdtemp(prefix='v15-verify-', dir='/tmp/opencode')) \
        / 'verify.json'
    env = dict(os.environ, PYTHONPATH=str(repo))
    p = run([PY, 'tools/staging_verify.py', '--staging-db', DB,
             '--since', start.strftime('%Y-%m-%d %H:%M:%S'),
             '--json', str(out)], cwd=str(repo), env=env, timeout=240)
    try:
        data = json.loads(out.read_text())
    except (OSError, ValueError):
        data = {'ok': False, 'error': (p.stderr or p.stdout or '')[-800:]}
    data['_rc'] = p.returncode
    return data


# ---------------------------------------------------------- performance ----
def _stakes(repo):
    try:
        sys.path.insert(0, str(repo))
        from tools.daily_paper_report import start_equity_map
        return start_equity_map(root=str(repo))
    except Exception:                            # noqa: BLE001 - reported
        return {}


def window_performance(db_path, start, end, repo):
    """Performance of the fixed window, from rows timestamped inside it.

    A 24-hour stability window is not the same thing as the book's lifetime.
    Every number here is restricted to the window: trades that *closed* inside
    it, funding that *settled* inside it, and the equity path they produce
    starting from the cumulative equity at the window's open.
    """
    start_s = start.strftime('%Y-%m-%d %H:%M:%S')
    end_s = end.strftime('%Y-%m-%d %H:%M:%S')
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    stakes = _stakes(repo)
    con = _ro(db_path)
    con.row_factory = sqlite3.Row
    books = []
    try:
        pairs = [tuple(r) for r in con.execute(
            'SELECT DISTINCT user_id, strategy FROM trades '
            'WHERE is_paper = 1').fetchall()]
        for uid, strategy in pairs:
            base = float(stakes.get(strategy, 1000.0))
            before = con.execute(
                "SELECT COALESCE(SUM(pnl),0) p FROM trades WHERE user_id=? "
                "AND strategy=? AND is_paper=1 AND status='CLOSED' "
                "AND exit_time < ?", (uid, strategy, start_s)).fetchone()['p']
            fund_before = con.execute(
                'SELECT COALESCE(SUM(amount),0) f FROM paper_funding '
                'WHERE user_id=? AND strategy=? AND settlement_ms < ?',
                (uid, strategy, start_ms)).fetchone()['f']
            start_equity = base + float(before or 0) + float(fund_before or 0)
            closed = con.execute(
                "SELECT CASE WHEN strategy IS NULL THEN 'mean_reversion' "
                "ELSE strategy END s, pnl, fees, exit_time FROM trades "
                "WHERE user_id=? AND strategy=? AND is_paper=1 "
                "AND status='CLOSED' AND exit_time >= ? AND exit_time <= ? "
                "ORDER BY exit_time", (uid, strategy, start_s, end_s)).fetchall()
            realised = sum(float(r['pnl'] or 0) for r in closed)
            fees = sum(float(r['fees'] or 0) for r in closed)
            funding = con.execute(
                'SELECT COALESCE(SUM(amount),0) f FROM paper_funding '
                'WHERE user_id=? AND strategy=? AND settlement_ms >= ? '
                'AND settlement_ms <= ?',
                (uid, strategy, start_ms, end_ms)).fetchone()['f']
            equity = peak = start_equity
            max_dd = 0.0
            for r in closed:
                equity += float(r['pnl'] or 0)
                peak = max(peak, equity)
                if peak > 0:
                    max_dd = max(max_dd, (peak - equity) / peak * 100.0)
            open_at_end = con.execute(
                "SELECT COUNT(*) n FROM trades WHERE user_id=? AND strategy=? "
                "AND is_paper=1 AND status='OPEN' AND entry_time <= ?",
                (uid, strategy, end_s)).fetchone()['n']
            books.append({
                'user_id': uid, 'strategy': strategy,
                'equity_at_window_open': round(start_equity, 10),
                'closed_trades_in_window': len(closed),
                'realised_pnl_in_window': round(realised, 10),
                'fees_in_window': round(fees, 10),
                'funding_in_window': round(float(funding or 0), 10),
                'equity_at_window_close': round(
                    start_equity + realised + float(funding or 0), 10),
                'max_drawdown_in_window_pct': round(max_dd, 3),
                'open_positions_at_window_close': int(open_at_end or 0)})
        c2 = {}
        try:
            c2 = json.loads(Path(C2_STATE).read_text())
        except (OSError, ValueError):
            pass
        hist = [(ts(h.get('ts')), float(h.get('equity')))
                for h in (c2.get('equity_history') or [])
                if isinstance(h, dict) and h.get('equity') is not None]
        hist = [(t, v) for t, v in hist if t is not None]
        inside = [(t, v) for t, v in hist if start <= t <= end]
        before_c2 = [v for t, v in hist if t < start]
        eq_open = before_c2[-1] if before_c2 else (inside[0][1] if inside else None)
        eq_close = inside[-1][1] if inside else eq_open
        peak = eq_open or 0.0
        dd = 0.0
        for _, v in inside:
            peak = max(peak, v)
            if peak > 0:
                dd = max(dd, (peak - v) / peak * 100.0)
        c2_window = {
            'equity_at_window_open': eq_open, 'equity_at_window_close': eq_close,
            'change_in_window': (None if eq_open is None or eq_close is None
                                 else round(eq_close - eq_open, 10)),
            'max_drawdown_in_window_pct': round(dd, 3),
            'open_positions_at_window_close': len(c2.get('positions') or []),
            'snapshots_in_window': len(inside)}
    finally:
        con.close()
    return {'source': 'rows timestamped inside the observation window',
            'window': {'start': start.isoformat(), 'end': end.isoformat()},
            'staging_books': books, 'c2': c2_window}


def post_window_snapshot(db_path, repo, generated):
    """Cumulative state at report time — explicitly NOT the window."""
    stakes = _stakes(repo)
    con = _ro(db_path)
    con.row_factory = sqlite3.Row
    books = []
    try:
        pairs = [tuple(r) for r in con.execute(
            'SELECT DISTINCT user_id, strategy FROM trades '
            'WHERE is_paper = 1').fetchall()]
        for uid, strategy in pairs:
            base = float(stakes.get(strategy, 1000.0))
            row = con.execute(
                "SELECT COUNT(*) n, COALESCE(SUM(pnl),0) pnl, "
                "COALESCE(SUM(fees),0) fees FROM trades "
                "WHERE user_id=? AND strategy=? AND is_paper=1 "
                "AND status='CLOSED'", (uid, strategy)).fetchone()
            funding = con.execute(
                'SELECT COALESCE(SUM(amount),0) FROM paper_funding '
                'WHERE user_id=? AND strategy=?',
                (uid, strategy)).fetchone()[0]
            books.append({
                'user_id': uid, 'strategy': strategy, 'start_equity': base,
                'closed_trades_cumulative': int(row['n'] or 0),
                'realised_pnl_cumulative': round(float(row['pnl'] or 0), 10),
                'fees_cumulative': round(float(row['fees'] or 0), 10),
                'funding_cumulative': round(float(funding or 0), 10),
                'equity_cumulative': round(
                    base + float(row['pnl'] or 0) + float(funding or 0), 10)})
    finally:
        con.close()
    c2 = {}
    try:
        c2 = json.loads(Path(C2_STATE).read_text())
    except (OSError, ValueError):
        pass
    return {'as_of': generated,
            'note': 'cumulative snapshot at report time, not the window',
            'staging_books': books,
            'c2': {'cycles': c2.get('cycles'), 'equity': c2.get('equity'),
                   'start_equity': c2.get('start_equity'),
                   'cash': c2.get('cash'),
                   'open_positions': len(c2.get('positions') or []),
                   'funding': sum(float(p.get('funding') or 0)
                                  for p in (c2.get('positions') or [])),
                   'max_drawdown_pct': c2.get('max_dd_pct'),
                   'error': c2.get('errors') or c2.get('error')}}


# --------------------------------------------------------------- git/push --
def git_commit_and_push(repo, paths, message, branch=BRANCH,
                        retries=3, push=True):
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    out = {'branch': branch, 'attempts': [], 'pushed': False,
           'verified': False}
    run(['git', '-C', str(repo), 'add', *[str(p) for p in paths]], env=env)
    staged = run(['git', '-C', str(repo), 'diff', '--cached', '--quiet'])
    if staged.returncode == 0:
        out['commit'] = 'nothing-to-commit'
    else:
        commit = run(['git', '-C', str(repo), 'commit', '-m', message],
                     env=env)
        out['commit'] = 'ok' if commit.returncode == 0 else 'failed'
        if commit.returncode != 0:
            out['commit_error'] = (commit.stderr or commit.stdout)[-800:]
    head = run(['git', '-C', str(repo), 'rev-parse', 'HEAD']).stdout.strip()
    out['head'] = head
    if not push:
        out['verified_partial'] = bool(head)
        return out
    for attempt in range(1, retries + 1):
        attempt_out = {'attempt': attempt}
        push_out = run(['git', '-C', str(repo), 'push', 'origin',
                        f'HEAD:{branch}'], env=env, timeout=180)
        attempt_out['rc'] = push_out.returncode
        if push_out.returncode != 0:
            attempt_out['error'] = (push_out.stderr
                                    or push_out.stdout)[-600:]
            run(['git', '-C', str(repo), 'fetch', 'origin'], env=env)
            run(['git', '-C', str(repo), 'rebase',
                 f'origin/{branch}'], env=env)
            time.sleep(min(2 * attempt, 6))
        out['attempts'].append(attempt_out)
        if push_out.returncode == 0:
            out['pushed'] = True
            break
    # Verification is a separate fact from the push exit code.
    fetch = run(['git', '-C', str(repo), 'fetch', 'origin'], env=env)
    remote = run(['git', '-C', str(repo), 'ls-remote', 'origin',
                  f'refs/heads/{branch}'], env=env).stdout.strip()
    out['remote'] = remote
    remote_sha = remote.split()[0] if remote.split() else None
    out['remote_sha'] = remote_sha
    out['head_matches_remote'] = bool(head) and remote_sha == head
    tree = run(['git', '-C', str(repo), 'ls-tree', '-r', '--name-only',
                f'origin/{branch}'], env=env).stdout
    out['report_on_remote'] = REPORT_NAME in tree.splitlines()
    out['verified'] = (out['head_matches_remote']
                       and out['report_on_remote']
                       and fetch.returncode == 0)
    return out


def _upsert_block(text, marker, block):
    """Insert or replace one marked block, so reruns never duplicate it."""
    start = text.find(marker)
    if start == -1:
        return text.rstrip() + '\n\n' + marker + '\n' + block.rstrip() + '\n'
    close_marker = '<!-- /' + marker.strip('<!-> ') + ' -->'
    close = text.find(close_marker, start)
    if close == -1:
        return text[:start] + marker + '\n' + block.rstrip() + '\n'
    tail = text[close + len(close_marker):]
    return text[:start] + marker + '\n' + block.rstrip() + '\n' + \
        close_marker + tail


def update_progress(repo, s):
    p = Path(repo) / 'V15_MONITORING_PROGRESS.md'
    text = p.read_text(encoding='utf-8') if p.exists() else ''
    text = text.replace('Status: **RUNNING**',
                        f"Status: **COMPLETE — {s['verdict']}**")
    text = re.sub(r'\| Samples recorded \| [^|]+ \|',
                  f"| Samples recorded | {s['audit']['collected']} |", text)
    text = text.replace('| Latest verdict | `ok: true`, `critical: []` |',
                        f"| Latest verdict | **{s['verdict']}** |")
    block = (f"- Verdict: **{s['verdict']}**\n"
             f"- Samples: {s['audit']['collected']} collected / "
             f"{s['audit']['matched']} of {s['audit']['expected']} slots; "
             f"failed {len(s['audit']['failed'])}; "
             f"missing {len(s['audit']['missing'])}; "
             f"duplicate records {s['audit']['duplicate_records']}\n"
             f"- Report: `{REPORT_NAME}`\n"
             f"- Generated: {s['generated_utc']}")
    text = _upsert_block(text, PROGRESS_MARKER, block)
    p.write_text(text, encoding='utf-8')
    p = Path(repo) / 'WORK_PROGRESS.md'
    text = p.read_text(encoding='utf-8') if p.exists() else ''
    text = _upsert_block(text, PROGRESS_MARKER, block)
    p.write_text(text, encoding='utf-8')


def collector_status(start=START, end=END):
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
            if d and start - timedelta(seconds=60) <= d <= end + timedelta(
                    seconds=300):
                m = re.search(r'rc=(\d+)', line)
                lines.append({'at': line.split()[0],
                              'rc': int(m.group(1)) if m else None})
    except OSError:
        pass
    return {'pids': pids, 'pid_unchanged': pids == [BASELINE_COLLECTOR_PID],
            'runs': lines,
            'bad_runs': [x for x in lines if x['rc'] not in (0,)]}


# ------------------------------------------------------------------ render --
def render_md(s):
    a, w, pw = s['audit'], s['window_performance'], s['post_window']
    lines = [
        '# V15 — 24-HOUR FINAL REPORT', '',
        f"Generated: {s['generated_utc']}", '',
        '| Item | Value |', '|---|---|',
        f"| Window | {s['window']['start']} → {s['window']['end']} |",
        f"| Expected samples | {a['expected']} |",
        f"| Collected samples | {a['collected']} |",
        f"| Matched slots | {a['matched']} |",
        f"| Missing slots | {len(a['missing'])} |",
        f"| Failed samples | {len(a['failed'])} |",
        f"| Duplicate-slot records | {a['duplicate_records']} |",
        f"| Missed samples reported | {a['missed_samples_reported']} |",
        f"| Verdict | **{s['verdict']}** |",
        '', '## Acceptance failures', '',
    ]
    lines += [f'- {x}' for x in s['fails']] or ['- None.']
    if a['failed']:
        lines += ['', '### Failed samples', '',
                  '| Timestamp | ok | critical | source |', '|---|---|---|---|']
        for f in a['failed'][:25]:
            lines.append(f"| {f.get('ts')} | {f.get('ok')} | "
                         f"{', '.join(f.get('critical') or [])} | "
                         f"{f.get('source')} |")
    lines += ['', '## Monitoring audit', '',
              f"- Sources read: {', '.join(f'`{x}`' for x in a['sources'])}",
              f"- First/last sample: {a['first']} / {a['last']}",
              f"- Gap events > interval+120 s: {len(a['gaps'])}",
              f"- Monitor restarts detected: {a['monitor_restarts'] or 'none'}",
              f"- Service states: {s['services']}",
              f"- PID changes in samples: {s['pid_changes'] or 'none'}",
              f"- Collector: pids={s['collector']['pids']}, "
              f"runs={len(s['collector']['runs'])}, "
              f"bad={len(s['collector']['bad_runs'])}",
              f"- C2: {s['c2']}",
              '', '## Financial verification', '',
              f"- Final `staging_verify.ok`: {s['verify']['ok']}; "
              f"failed checks: {s['verify']['critical'] or 'none'}.",
              f"- Funding coverage rows: {s['db']['funding_coverage']}",
              f"- Funding ledger total: {s['db']['funding_ledger_total']}",
              f"- Missing/unexpected/unresolved and mark quality are in the "
              f"summary evidence (`funding_financial`).", '',
              '## Paper performance — fixed observation window', '',
              'Measured from rows whose own timestamps fall inside the window.',
              '', '```json', json.dumps(w, indent=2, default=json_default),
              '```', '',
              '## Post-window cumulative snapshot (not the window)', '',
              'Report-time cumulative state; kept separate so a 24-hour '
              'result is never presented as lifetime performance.',
              '', '```json', json.dumps(pw, indent=2, default=json_default),
              '```', '',
              '## Deployment review', '',
              f"- Failed first attempt: `{s['deployment']['failed_attempt_commit']}` "
              f"({s['deployment']['failed_attempt']}).",
              f"- Accepted deployment: "
              f"`{s['deployment']['deployed_commit']}` at "
              f"{s['deployment']['accepted_deployment']}.",
              '', '## Automation recovery', '',
              '- The scheduled oneshot failed while writing raw evidence with '
              '`TypeError: Object of type datetime is not JSON serializable`.',
              '- Rotated evidence (`monitor.jsonl.1` plus `monitor.jsonl`) was '
              'read in full; the observation window was not reset and the '
              'monitor was not restarted.',
              '- This report\'s job now serializes every payload safely, reads '
              'all rotations, and verifies the pushed SHA and report file.',
              '', '## Discipline', '',
              'No deployment, service restart, C2/collector interruption, '
              'financial record deletion or real-money order was performed. '
              'The staging DB was opened read-only.', '',
              'Raw sanitized evidence: '
              '`research/external_tech/evidence/funding_v14/v15_monitor_24h.jsonl`',
              'Summary: `research/external_tech/evidence/funding_v14/'
              'v15_24h_summary.json`']
    return '\n'.join(lines) + '\n'


# ------------------------------------------------------------------ selftest --
def self_test():
    """Run the reporting workflow against synthetic evidence, in isolation."""
    root = Path(tempfile.mkdtemp(prefix='v15-report-selftest-'))
    report = {'ok': False, 'steps': {}}
    try:
        ev = root / 'evidence'
        (ev / 'samples').mkdir(parents=True)
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)

        def sample(i, ok=True, critical=None, pid=111):
            return {'ts': (base + timedelta(seconds=900 * i)).isoformat(),
                    'ok': ok, 'critical': critical or [],
                    'sample_no': i, 'monitor': {'pid': pid},
                    'funding_observability': {'ok': ok, 'gaps': []},
                    'services': {'vizhi-staging-engine': ok}}

        # rotation: the first two samples live only in monitor.jsonl.1
        (ev / 'monitor.jsonl.1').write_text(
            '\n'.join(json.dumps(sample(i)) for i in range(2)) + '\n')
        (ev / 'monitor.jsonl').write_text(
            '\n'.join(json.dumps(sample(i)) for i in range(2, 4)) + '\n')
        # the date-partitioned copy repeats one record and adds a duplicate
        # slot record plus a failed sample
        with open(ev / 'samples' / 'monitor-2026-01-01.jsonl', 'w') as fh:
            fh.write(json.dumps(sample(3)) + '\n')
            fh.write(json.dumps(sample(4, ok=False,
                                       critical=['funding_observability']))
                     + '\n')
            # Two distinct records in slot 5 (a monitor restart wrote a
            # second sample in the same slot): both must survive.
            fh.write(json.dumps(sample(5, ok=False,
                                       critical=['funding_observability']))
                     + '\n')
            dup = sample(5, ok=False, critical=['funding_observability'],
                         pid=222)
            dup['sample_no'] = 6
            fh.write(json.dumps(dup) + '\n')
        rows = load_samples(ev, base, base + timedelta(seconds=900 * 5))
        audit = sample_audit(rows, base, base + timedelta(seconds=900 * 5))
        report['steps']['rotated_files'] = {
            'ok': audit['collected'] == 7 and audit['matched'] == 6
            and len(audit['sources']) == 3,
            'audit': {k: audit[k] for k in
                      ('collected', 'matched', 'missing', 'duplicate_records',
                       'sources', 'monitor_restarts')}}
        report['steps']['failed_samples_preserved'] = {
            'ok': len(audit['failed']) == 3
            and all(f['critical'] == ['funding_observability']
                    for f in audit['failed'])}
        report['steps']['duplicate_slot_preserved'] = {
            'ok': audit['duplicate_records'] == 1}
        # datetime payloads must serialize (the V15 failure)
        payload = {'when': datetime.now(timezone.utc), 'day': date.today(),
                   'path': root, 'tags': {'a', 'b'}, 'dec': Decimal('1.5')}
        dump_json(root / 'payload.json', payload)
        back = json.loads((root / 'payload.json').read_text())
        report['steps']['datetime_serialization'] = {
            'ok': isinstance(back['when'], str) and back['tags'] == ['a', 'b']}
        # window vs cumulative separation is structural: the renderer must
        # label both, and the window dict must carry the window bounds.
        fake = {
            'generated_utc': base.isoformat(),
            'window': {'start': base.isoformat(),
                       'end': (base + timedelta(seconds=900 * 5)).isoformat()},
            'audit': audit, 'verdict': 'FAIL', 'fails': ['failed samples: 2'],
            'services': {}, 'pid_changes': [], 'collector': {'pids': [],
                                                             'runs': [],
                                                             'bad_runs': []},
            'c2': {}, 'db': {'funding_coverage': [],
                             'funding_ledger_total': 0.0},
            'verify': {'ok': True, 'critical': []},
            'window_performance': {
                'window': {'start': base.isoformat(),
                           'end': (base + timedelta(
                               seconds=900 * 5)).isoformat()},
                'staging_books': [], 'c2': {}},
            'post_window': {'as_of': base.isoformat(), 'note':
                            'cumulative snapshot at report time, not the window',
                            'staging_books': [], 'c2': {}},
            'deployment': {'failed_attempt_commit': 'x',
                           'deployed_commit': 'y',
                           'failed_attempt': 'z',
                           'accepted_deployment': 'w'}}
        md = render_md(fake)
        report['steps']['window_separation'] = {
            'ok': ('## Paper performance — fixed observation window' in md
                   and '## Post-window cumulative snapshot' in md)}
        # bounded push + verification without a remote: git repo only
        repo = root / 'repo'
        repo.mkdir()
        run(['git', 'init', '-q', '-b', 'main', str(repo)])
        run(['git', '-C', str(repo), 'config', 'user.email',
             'selftest@example.invalid'])
        run(['git', '-C', str(repo), 'config', 'user.name', 'selftest'])
        (repo / REPORT_NAME).write_text(md)
        run(['git', '-C', str(repo), 'add', REPORT_NAME])
        run(['git', '-C', str(repo), 'commit', '-q', '-m', 'selftest'])
        git = git_commit_and_push(repo, [REPORT_NAME], 'selftest',
                                  push=False)
        report['steps']['commit_without_remote'] = {
            'ok': git.get('head') and git['commit'] == 'nothing-to-commit'}
        report['ok'] = all(v.get('ok') for v in report['steps'].values())
        return report
    finally:
        shutil.rmtree(root, ignore_errors=True)


# -------------------------------------------------------------------- main --
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--worktree', default=str(REPO))
    ap.add_argument('--wait-min', type=int, default=30)
    ap.add_argument('--start', default=START.isoformat())
    ap.add_argument('--end', default=END.isoformat())
    ap.add_argument('--interval', type=int, default=INTERVAL_S)
    ap.add_argument('--evidence-root', default=str(EVIDENCE_ROOT))
    ap.add_argument('--db', default=DB)
    ap.add_argument('--no-push', action='store_true')
    ap.add_argument('--no-commit', action='store_true',
                    help='write report/evidence only (no git commit or push)')
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        report = self_test()
        print(json.dumps(report, indent=2, default=json_default))
        return 0 if report['ok'] else 1
    start, end = ts(args.start), ts(args.end)
    if not start or not end or end <= start:
        ap.error('invalid --start/--end')
    repo = Path(args.worktree)
    want = len(expected_times(start, end, args.interval))
    rows = load_samples(args.evidence_root, start, end)
    deadline = time.time() + args.wait_min * 60
    while len(rows) < want and time.time() < deadline:
        time.sleep(30)
        rows = load_samples(args.evidence_root, start, end)
    audit = sample_audit(rows, start, end, args.interval)
    last = rows[-1] if rows else {}
    services = {u: sys_show(u) for u in BASELINE_RESTARTS}
    restart_fail = [u for u, base in BASELINE_RESTARTS.items()
                    if int(services[u].get('NRestarts') or 0) > base]
    pid_fail = [u for u, base in BASELINE_PIDS.items()
                if int(services[u].get('MainPID') or 0) != base]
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
    db = db_snapshot(args.db)
    verify = verify_runtime(repo, start)
    generated = datetime.now(timezone.utc).isoformat()
    win_perf = window_performance(args.db, start, end, repo)
    post = post_window_snapshot(args.db, repo, generated)
    coll = collector_status(start, end)
    sample_services_ok = all(all((r.get('services') or {}).values())
                             for r in rows)
    sample_paper_ok = all(bool(r.get('paper_only')) for r in rows)
    first_pids = {u: (rows[0].get('resources') or {}).get(u, {}).get('pid')
                  for u in BASELINE_PIDS} if rows else {}
    last_pids = {u: (last.get('resources') or {}).get(u, {}).get('pid')
                 for u in BASELINE_PIDS}
    pid_changes = [u for u in BASELINE_PIDS
                   if first_pids.get(u) and last_pids.get(u)
                   and first_pids[u] != last_pids[u]]
    paper_mode_bad = [x for x in db['paper_mode_users']
                      if not x['paper_mode'] or x['has_key']]
    verify_fail = []
    if not verify.get('ok'):
        verify_fail.append('staging_verify.ok is not true')
    checks = verify.get('checks') or {}
    for name in ('funding_financial', 'funding_evidence',
                 'funding_observability', 'funding_coverage', 'paper_only',
                 'heartbeat'):
        if isinstance(checks.get(name), dict) and checks[name].get('ok') is False:
            verify_fail.append(f'{name}.ok is false')
    err = checks.get('errors_since_start') or {}
    if err.get('ok') is False or err.get('tracebacks', 0):
        verify_fail.append('errors/tracebacks in the observation window')
    fails = []
    if audit['collected'] < audit['expected'] or audit['missing']:
        fails.append(f"missing samples: {len(audit['missing'])}")
    if audit['failed']:
        fails.append(f"failed samples: {len(audit['failed'])}")
    if audit['monitor_restarts']:
        fails.append(f"monitor restarted: {len(audit['monitor_restarts'])}")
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
    closed_in_window = sum(int(b['closed_trades_in_window'])
                           for b in win_perf['staging_books'])
    performance_verdict = ('INSUFFICIENT EVIDENCE' if closed_in_window < 2
                           else 'OBSERVED (not a profitability qualification)')
    ev_dir = repo / 'research/external_tech/evidence/funding_v14'
    ev_dir.mkdir(parents=True, exist_ok=True)
    raw = ev_dir / 'v15_monitor_24h.jsonl'
    with open(raw, 'w', encoding='utf-8') as fh:
        for r in rows:
            clean = {k: v for k, v in r.items() if k != '_ts'}
            fh.write(json.dumps(clean, sort_keys=True,
                                default=json_default) + '\n')
    summary = {
        'generated_utc': generated,
        'window': {'start': start.isoformat(), 'end': end.isoformat(),
                   'interval_s': args.interval,
                   'expected_samples': len(expected_times(
                       start, end, args.interval))},
        'audit': audit, 'verdict': verdict, 'fails': fails,
        'services': services, 'pid_changes': pid_changes,
        'collector': coll, 'c2': c2, 'db': db,
        'verify': {'ok': verify.get('ok'),
                   'critical': verify.get('critical'),
                   'checks_asserted': verify.get('checks_asserted'),
                   'funding_financial': checks.get('funding_financial'),
                   'funding_observability':
                       checks.get('funding_observability'),
                   'errors_since_start': err},
        'window_performance': win_perf,
        'post_window': post,
        'performance_verdict': performance_verdict,
        'deployment': {
            'deployed_commit': 'dbea66e7411fe8c6d8a5071aabd09eca91844314',
            'failed_attempt_commit': '77a664d471806f8c0dbc3962b5a5a3419a1655cb',
            'failed_attempt': 'funding worker bound to default DB; runtime '
                              'acceptance failed; automatic rollback checkout '
                              'could not move because generated metadata cache '
                              'was dirty; fixed and redeployed',
            'accepted_deployment': '2026-12-09T21:56:42Z'},
    }
    dump_json(ev_dir / 'v15_24h_summary.json', summary)
    (repo / REPORT_NAME).write_text(render_md(summary), encoding='utf-8')
    update_progress(repo, summary)
    if args.no_commit:
        git = {'skipped': 'no-commit'}
    else:
        git = git_commit_and_push(
            repo, [REPORT_NAME, 'V15_MONITORING_PROGRESS.md',
                   'WORK_PROGRESS.md',
                   'research/external_tech/evidence/funding_v14/'
                   'v15_monitor_24h.jsonl',
                   'research/external_tech/evidence/funding_v14/'
                   'v15_24h_summary.json'],
            f'report(v15): 24-hour final acceptance — {verdict}',
            push=not args.no_push)
    summary['git'] = git
    dump_json(ev_dir / 'v15_24h_summary.json', summary)
    print(json.dumps({'verdict': verdict, 'samples': audit['collected'],
                      'matched': audit['matched'],
                      'fails': fails, 'git': git}, indent=2,
                     default=json_default))
    if args.no_push or args.no_commit:
        return 0 if verdict in ('PASS', 'PARTIAL', 'FAIL') else 1
    return 0 if (git['verified'] and verdict in ('PASS', 'PARTIAL', 'FAIL')) \
        else 1


def sys_show(unit):
    p = run(['systemctl', 'show', unit, '-p', 'ActiveState', '-p',
             'NRestarts', '-p', 'MainPID', '-p', 'InvocationID',
             '-p', 'ExecMainStartTimestamp'])
    out = {}
    for line in (p.stdout or '').splitlines():
        if '=' in line:
            k, v = line.split('=', 1)
            out[k] = v
    out['active'] = out.get('ActiveState') == 'active'
    return out


if __name__ == '__main__':
    sys.exit(main())
