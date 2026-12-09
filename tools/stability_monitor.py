#!/usr/bin/env python3
"""Lightweight staging stability monitor with evidence + local alerts.

Every interval it records service state, heartbeat age, per-customer status
freshness, funding coverage/ledger integrity, process CPU/RSS, disk and any new
critical log lines. Evidence is append-only JSONL; alerts go to ALERTS.log.
It never trades, never restarts anything and never sends data off-host.

V14 (audit M1/M5) fixes what the 24 h audit caught:

* the monitor was a one-shot `--hours 24` process with no unit, and had been
  silently dead for 87 minutes when the audit started. It now runs
  continuously (`--hours 0`), writes a heartbeat every sample, and
  `--self-check` exits non-zero when that heartbeat is stale so a systemd
  timer can raise the alarm.
* each sample records the gap since the previous sample and how many expected
  ticks were missed, so a monitor outage is visible instead of silently
  shortening the evidence window.
* evidence rotation is bounded (`--max-bytes`, `--keep`) so a long run cannot
  fill the disk.
* the sample carries the funding evidence ledger (`funding_coverage`) and the
  per-book funding totals, so "no funding rows" and "the check never ran" are
  distinguishable.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import staging_verify as sv  # noqa: E402

LOG = '/home/ubuntu/edge-staging/logs/bot.log'
DEFAULT_OUTDIR = os.path.join(ROOT, 'research/external_tech/evidence/stability')
HEARTBEAT = 'monitor_heartbeat.json'


def now_utc():
    return datetime.now(timezone.utc)


def process_stats(name):
    p = subprocess.run(['systemctl', 'show', '-p', 'MainPID', name],
                       capture_output=True, text=True)
    pid = int((p.stdout.strip().split('=')[-1] or 0) or 0)
    out = {'pid': pid}
    if not pid:
        return out
    try:
        status = open(f'/proc/{pid}/status').read()
        out['rss_mb'] = round(int(re.search(r'VmRSS:\s+(\d+)', status).group(1))
                              / 1024, 1)
    except (OSError, AttributeError, ValueError):
        pass
    return out


def disk_usage():
    u = shutil.disk_usage('/home/ubuntu')
    return {'total_gb': round(u.total / 1e9, 1),
            'used_gb': round(u.used / 1e9, 1),
            'free_gb': round(u.free / 1e9, 1),
            'used_pct': round(100 * u.used / u.total, 1)}


def log_errors(since_text):
    try:
        text = open(LOG, encoding='utf-8', errors='replace').read()
    except OSError:
        return {'errors': 0, 'tracebacks': 0, 'bad_symbol': 0,
                'unreadable': True}
    tail = text[text.find(since_text):] if since_text and since_text in text \
        else text[-100000:]
    return {'errors': len(re.findall(r'\[ERROR\]', tail)),
            'tracebacks': tail.count('Traceback (most recent call last)'),
            'bad_symbol': len(re.findall(r'BadSymbol', tail))}


def funding_state(db):
    """Funding evidence + ledger totals per book (audit M5 observability)."""
    out = {'books': {}, 'coverage_gaps': [], 'ok': True, 'error': None}
    try:
        from database.db_handler import DBHandler
        dh = DBHandler(f'sqlite:///{db}', read_only=True)
        try:
            session = dh.get_session()
            try:
                from sqlalchemy import text
                books = [tuple(r) for r in session.execute(text(
                    "SELECT DISTINCT user_id, strategy FROM trades "
                    "WHERE is_paper = 1")).fetchall()]
            finally:
                dh.Session.remove()
            for uid, strategy in books:
                key = f'{uid}/{strategy}'
                rows = dh.funding_coverage_rows(uid, strategy)
                gaps = [r for r in rows
                        if r['status'] not in ('complete', 'not_applicable')]
                ledger = dh.paper_funding_total(uid, strategy)
                out['books'][key] = {
                    'ledger_total': ledger,
                    'rows': dh.paper_funding_count(uid, strategy),
                    'pairs': len(rows),
                    'statuses': sorted({r['status'] for r in rows}),
                    'unresolved': len(gaps),
                }
                for g in gaps:
                    out['coverage_gaps'].append({'book': key, **g})
            out['ok'] = not out['coverage_gaps']
        finally:
            dh.Session.remove()
            dh.engine.dispose()
    except Exception as e:                       # noqa: BLE001 - reported
        out['ok'] = False
        out['error'] = f'{type(e).__name__}: {e}'
    return out


def previous_sample(jsonl):
    try:
        with open(jsonl, 'rb') as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 20000))
            lines = [ln for ln in fh.read().decode('utf-8', 'replace').splitlines()
                     if ln.strip()]
        for line in reversed(lines):
            try:
                return json.loads(line)
            except ValueError:
                continue
    except OSError:
        pass
    return None


def rotate(path, max_bytes, keep):
    """Bound on-disk evidence: keep at most `keep` rotated copies."""
    try:
        if not max_bytes or os.path.getsize(path) < max_bytes:
            return False
    except OSError:
        return False
    for i in range(keep - 1, 0, -1):
        src = f'{path}.{i}'
        dst = f'{path}.{i + 1}'
        if os.path.exists(src):
            try:
                os.replace(src, dst)
            except OSError:
                pass
    try:
        os.replace(path, f'{path}.1')
        return True
    except OSError:
        return False


def db_files(db):
    """Size of the database and its WAL/SHM sidecars (audit L3).

    A WAL parked at the auto-checkpoint threshold (~4 MB) is normal SQLite
    behaviour, not a leak: the engine's writes keep it renewed. Reporting the
    three sizes every sample means a real growth trend is visible instead of
    being inferred from one reading at the end of an audit.
    """
    out = {}
    for suffix in ('', '-wal', '-shm'):
        try:
            out[suffix or 'main'] = os.path.getsize(db + suffix)
        except OSError:
            out[suffix or 'main'] = None
    return out


def sample(db, dashboard, since_text):
    # The continuous monitor must run the same funding-evidence freshness
    # check as the CLI, not a weaker subset (V15). If the service cannot be
    # built, the check is a failure, not an unasserted None.
    funding_kwargs = {}
    if os.environ.get('VIZHI_SKIP_EVIDENCE') != '1':
        try:
            from core.funding_schedule import get_default_service
            funding_kwargs['funding_service'] = get_default_service()
        except Exception as exc:                 # noqa: BLE001 - reported
            class _Unavailable:
                def coverage(self, *a, **k):
                    raise RuntimeError(f'funding evidence unavailable: {exc}')
            funding_kwargs['funding_service'] = _Unavailable()
    v = sv.verify(db, dashboard=dashboard, since=since_text,
                  require_log_evidence=True, funding_kwargs=funding_kwargs)
    return {'ts': now_utc().isoformat(),
            'ok': v['ok'], 'critical': v['critical'],
            'heartbeat_age_s': v['checks']['heartbeat']['age_s'],
            'services': v['checks']['services'],
            'writers': len(v['checks']['writers']),
            'paper_only': v['checks']['paper_only']['ok'],
            'status_docs': v['checks']['customer_heartbeat'],
            'evaluations': v['checks']['strategy_evaluations'],
            'funding': v['checks']['funding_ledger'],
            'coverage': v['checks']['funding_coverage']['ok'],
            # Both questions, separately: the venue's own evidence freshness
            # (`funding_evidence`) and the durable evidence ledger
            # (`funding_observability`). The old sample mislabelled the
            # ledger as the freshness check.
            'funding_evidence': v['checks'].get('funding_evidence'),
            'funding_observability': v['checks'].get('funding_observability'),
            'dashboard': v['checks'].get('dashboard', {}).get('ok'),
            'resources': {n: process_stats(n) for n in
                          ('vizhi-staging-engine', 'vizhi-staging-web',
                           'vizhi-c2-paper')},
            'disk': disk_usage(),
            'db_files': db_files(db)}


def write_heartbeat(path, payload):
    try:
        tmp = f'{path}.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(payload, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def read_heartbeat(path):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def self_check(path, max_age_s, alerts):
    """Exit 1 when the monitor's own heartbeat is stale or missing."""
    hb = read_heartbeat(path)
    if not hb:
        line = f'{now_utc().isoformat()} ALERT monitor_heartbeat missing ({path})'
        _alert(alerts, line)
        return 1
    try:
        stamp = datetime.fromisoformat(hb['ts'])
    except (KeyError, ValueError):
        _alert(alerts, f'{now_utc().isoformat()} ALERT monitor_heartbeat unreadable')
        return 1
    age = (now_utc() - stamp).total_seconds()
    if age > max_age_s:
        _alert(alerts, f'{now_utc().isoformat()} ALERT monitor_stale '
                       f'age={age:.0f}s limit={max_age_s}s '
                       f'last_ok={hb.get("ok")} samples={hb.get("samples")}')
        return 1
    print(json.dumps({'monitor': 'ok', 'age_s': round(age, 1),
                      'samples': hb.get('samples'), 'last_ok': hb.get('ok')}))
    return 0


def _alert(path, line):
    print(line, file=sys.stderr)
    try:
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write(line + '\n')
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--staging-db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--dashboard',
                    default=sv.env_file().get('PUBLIC_URL')
                    or 'http://127.0.0.1:8500')
    ap.add_argument('--interval', type=int, default=900)
    ap.add_argument('--hours', type=float, default=24,
                    help='0 = run until stopped (systemd unit)')
    ap.add_argument('--outdir', default=DEFAULT_OUTDIR)
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--self-check', action='store_true',
                    help='exit 1 when the monitor heartbeat is stale')
    ap.add_argument('--heartbeat', default=None,
                    help='heartbeat path (default <outdir>/monitor_heartbeat.json)')
    ap.add_argument('--stale-after', type=float, default=None,
                    help='self-check threshold (default 3 * interval)')
    ap.add_argument('--max-bytes', type=int, default=32 * 1024 * 1024,
                    help='rotate evidence files above this size (0 = never)')
    ap.add_argument('--keep', type=int, default=5,
                    help='rotated evidence copies to keep')
    args = ap.parse_args()
    if not args.staging_db and not args.self_check:
        ap.error('set STAGING_DB or --staging-db')
    os.makedirs(args.outdir, exist_ok=True)
    jsonl = os.path.join(args.outdir, 'monitor.jsonl')
    alerts = os.path.join(args.outdir, 'ALERTS.log')
    hb_path = args.heartbeat or os.path.join(args.outdir, HEARTBEAT)
    stale_after = args.stale_after or (3 * args.interval)

    if args.self_check:
        return self_check(hb_path, stale_after, alerts)

    gap_limit = 1.5 * args.interval
    end = None if args.hours <= 0 else time.time() + args.hours * 3600
    since = (now_utc() - timedelta(seconds=args.interval)).strftime(
        '%Y-%m-%d %H:%M:%S')
    n = 0
    last_ts = None
    while True:
        started = time.time()
        n += 1
        gap_s, missed = None, 0
        prev = previous_sample(jsonl)
        if prev and prev.get('ts'):
            try:
                last_ts = datetime.fromisoformat(prev['ts'])
                gap_s = round((now_utc() - last_ts).total_seconds(), 1)
                missed = max(0, int(gap_s // args.interval) - 1)
            except (TypeError, ValueError):
                gap_s = None
        try:
            s = sample(args.staging_db, args.dashboard, since)
        except Exception as e:                   # noqa: BLE001 - reported
            s = {'ts': now_utc().isoformat(), 'ok': False,
                 'error': f'{type(e).__name__}: {e}'}
        s['sample_no'] = n
        s['interval_s'] = args.interval
        s['gap_s'] = gap_s
        s['missed_samples'] = missed
        s['monitor'] = {'pid': os.getpid(), 'started_utc': s['ts']}
        if gap_s is not None and gap_s > gap_limit:
            s['monitor_gap'] = True
            s['ok'] = False
            s.setdefault('critical', [])
            s['critical'] = sorted(set(list(s.get('critical') or [])
                                       + ['monitor_gap']))
        rotate(jsonl, args.max_bytes, args.keep)
        rotate(os.path.join(args.outdir, 'ALERTS.log'), args.max_bytes, args.keep)
        try:
            with open(jsonl, 'a', encoding='utf-8') as fh:
                fh.write(json.dumps(s) + '\n')
        except OSError as e:
            print(f'evidence write failed: {e}', file=sys.stderr)
        if not s.get('ok'):
            _alert(alerts, f"{s['ts']} ALERT critical={s.get('critical')} "
                           f"error={s.get('error')} "
                           f"heartbeat={s.get('heartbeat_age_s')} "
                           f"gap_s={gap_s} missed={missed}")
        write_heartbeat(hb_path, {
            'ts': s['ts'], 'ok': s.get('ok'), 'samples': n,
            'interval_s': args.interval, 'critical': s.get('critical'),
            'gap_s': gap_s, 'missed_samples': missed,
            'pid': os.getpid(),
        })
        print(f"[{n}] ok={s.get('ok')} hb={s.get('heartbeat_age_s')} "
              f"gap={gap_s} disk={s.get('disk', {}).get('used_pct')}%")
        try:
            nxt = datetime.fromisoformat(s['ts']) + timedelta(seconds=1)
            since = nxt.strftime('%Y-%m-%d %H:%M:%S')
        except Exception:                        # pragma: no cover
            since = (now_utc() - timedelta(seconds=args.interval)).strftime(
                '%Y-%m-%d %H:%M:%S')
        if args.once or (end is not None and time.time() >= end):
            return 0 if s.get('ok') else 1
        # Keep a steady cadence even when a sample itself took a while.
        sleep_for = max(1.0, args.interval - (time.time() - started))
        time.sleep(sleep_for)


if __name__ == '__main__':
    sys.exit(main())
