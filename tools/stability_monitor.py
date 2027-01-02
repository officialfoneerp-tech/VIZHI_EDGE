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

V16 adds the identity and durability the 24-hour audit found missing:

* monitor identity survives a process restart: the cumulative sample number,
  run id, previous pid and host boot id live in `monitor_state.json`, so a
  restart is detected and reported instead of resetting the window;
* a service interruption is detected from the unit's `InvocationID` and
  `ExecMainStartTimestampMonotonic`, which a `NRestarts` counter reset cannot
  hide;
* every sample records financial reconciliation, funding mark quality,
  account isolation, resource use and collector continuity;
* samples are also appended to a date-partitioned `samples/` directory that is
  never rotated, so evidence rotation can never remove an acceptance record.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import staging_verify as sv  # noqa: E402

LOG = sv.BOT_LOG
DEFAULT_OUTDIR = os.path.join(ROOT, 'research/external_tech/evidence/stability')
HEARTBEAT = 'monitor_heartbeat.json'
STATE = 'monitor_state.json'
TRACKED_SERVICES = ('vizhi-staging-engine', 'vizhi-staging-web',
                    'vizhi-c2-paper')
COLLECTOR_SCRIPT = 'paper_report_collector.py'


def now_utc():
    return datetime.now(timezone.utc)


def process_stats(name):
    try:
        p = subprocess.run(['systemctl', 'show', '-p', 'MainPID', name],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        return {'pid': 0, 'error': f'{type(exc).__name__}: {exc}'}
    try:
        pid = int((p.stdout.strip().split('=')[-1] or 0) or 0)
    except (ValueError, AttributeError):
        pid = 0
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


def boot_id():
    try:
        with open('/proc/sys/kernel/random/boot_id', encoding='utf-8') as fh:
            return fh.read().strip()
    except OSError:
        return None


def unit_identity(name):
    """PID, invocation and start time — the identity a restart changes.

    `NRestarts` is a counter that resets with the unit's accounting; the
    invocation id changes on every start, so comparing it (and the main PID)
    detects an interruption even when the counter reads zero.
    """
    try:
        p = subprocess.run(['systemctl', 'show', name, '-p', 'MainPID',
                            '-p', 'InvocationID', '-p', 'NRestarts',
                            '-p', 'ExecMainStartTimestampMonotonic'],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        return {'pid': 0, 'invocation_id': None, 'n_restarts': 0,
                'start_monotonic': 0,
                'error': f'{type(exc).__name__}: {exc}'}
    out = {}
    for line in (p.stdout or '').splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            out[key] = value
    def _int(key):
        try:
            return int(out.get(key) or 0)
        except ValueError:
            return 0
    return {'pid': _int('MainPID'), 'invocation_id': out.get('InvocationID'),
            'n_restarts': _int('NRestarts'),
            'start_monotonic': _int('ExecMainStartTimestampMonotonic'),
            'error': None}


def service_identities(names=TRACKED_SERVICES):
    return {name: unit_identity(name) for name in names}


def merge_service_identities(previous, probed):
    """Keep the last known identity when a probe fails.

    A timed-out `systemctl show` is unknown, not a zero PID. Preserving the
    prior identity prevents a false `service_restart` finding and still lets
    the next successful probe detect a restart that happened during the
    outage.
    """
    out = {}
    for name, current in (probed or {}).items():
        prior = (previous or {}).get(name) if isinstance(previous, dict) else None
        if (isinstance(current, dict) and current.get('error')
                and isinstance(prior, dict) and prior
                and not prior.get('error')):
            merged = dict(prior)
            merged['probe_error'] = current.get('error')
            out[name] = merged
        else:
            out[name] = current
    return out


def read_state(path):
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json_atomic(path, payload):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = f'{path}.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(payload, fh, default=str)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def restart_findings(previous, identity, boot, pid):
    """What changed since the previous sample, independent of NRestarts."""
    out = {'monitor_restart': False, 'host_reboot': False,
           'service_restarts': [], 'previous_pid': previous.get('pid'),
           'previous_run_id': previous.get('run_id')}
    if not previous:
        return out
    if previous.get('pid') and int(previous['pid']) != int(pid):
        out['monitor_restart'] = True
    if previous.get('boot_id') and boot and previous['boot_id'] != boot:
        out['host_reboot'] = True
    before = previous.get('services') or {}
    for name, now in (identity or {}).items():
        if not isinstance(now, dict) or now.get('error') or now.get('probe_error'):
            continue
        if not (now.get('pid') or now.get('invocation_id')):
            continue
        was = before.get(name) or {}
        if not was or was.get('error'):
            continue
        changed_pid = bool(was.get('pid')) and was.get('pid') != now.get('pid')
        changed_inv = bool(was.get('invocation_id')) and now.get(
            'invocation_id') and was['invocation_id'] != now['invocation_id']
        if changed_pid or changed_inv:
            out['service_restarts'].append({
                'unit': name, 'old_pid': was.get('pid'),
                'new_pid': now.get('pid'),
                'old_invocation': was.get('invocation_id'),
                'new_invocation': now.get('invocation_id')})
    return out


def collector_state():
    """Collector continuity: one long-lived process, runs exiting 0."""
    pids = []
    try:
        ps = subprocess.run(['ps', '-eo', 'pid=,args='], capture_output=True,
                            text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        return {'pids': [], 'running': False,
                'error': f'{type(exc).__name__}: {exc}'}
    for line in (ps or '').splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or COLLECTOR_SCRIPT not in parts[1]:
            continue
        exe = parts[1].split(None, 1)[0]
        if exe.endswith('bash') or exe.endswith('sh'):
            continue
        try:
            pids.append(int(parts[0]))
        except ValueError:
            pass
    return {'pids': pids, 'running': bool(pids)}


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
                        if r['status'] not in ('complete', 'not_applicable',
                                               'no_settlement')]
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


def previous_sample(path):
    """The most recent sample across every evidence file (rotations included)."""
    paths = []
    if os.path.isdir(path):
        paths += sorted(f for f in (os.path.join(path, n) for n in
                                    os.listdir(path))
                        if f.endswith('.jsonl') or '.jsonl.' in f)
        daily = os.path.join(path, 'samples')
        if os.path.isdir(daily):
            for root, _, files in os.walk(daily):
                paths += [os.path.join(root, f) for f in sorted(files)
                          if '.jsonl' in f]
    else:
        paths = [path]
    best = None
    for candidate in paths:
        try:
            with open(candidate, 'rb') as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - 40000))
                lines = [ln for ln in fh.read().decode('utf-8', 'replace')
                         .splitlines() if ln.strip()]
        except OSError:
            continue
        for line in reversed(lines):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            stamp = record.get('ts')
            if stamp and (best is None or str(stamp) > str(best.get('ts'))):
                best = record
            break
    return best


def daily_path(outdir, when):
    return os.path.join(outdir, 'samples',
                        f"monitor-{when.strftime('%Y-%m-%d')}.jsonl")


def append_sample(outdir, record, max_bytes, keep):
    """Append to the rotating live file and to the never-rotated day file.

    Rotation must never be able to delete an acceptance record: the day file
    is the durable copy the report reads, and it is not rotated at all.
    """
    errors = []
    live = os.path.join(outdir, 'monitor.jsonl')
    rotate(live, max_bytes, keep)
    for target in (live, daily_path(outdir, now_utc())):
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, 'a', encoding='utf-8') as fh:
                fh.write(json.dumps(record, default=str) + '\n')
        except OSError as exc:
            errors.append(f'{target}: {exc}')
    return errors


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


def sample(db, dashboard, since_text, identity=None, boot=None,
           collector=None):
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
    checks = v.get('checks') or {}

    def _ok(name):
        value = checks.get(name)
        return value.get('ok') if isinstance(value, dict) else value

    def _quality(value):
        # `paper_funding_reconciliation` reports the venue's quality *record*
        # ({"quality": "exact", ...}); the old helper compared the record with
        # the string "exact" and mislabelled every exact book as not exact.
        if isinstance(value, dict):
            return value.get('quality')
        return value

    funding_fin = checks.get('funding_financial') or {}
    marks = {book: _quality((rec or {}).get('mark_quality'))
             for book, rec in (funding_fin.get('books') or {}).items()}
    settlement_books = {}
    for book, rec in (funding_fin.get('books') or {}).items():
        rec = rec or {}
        settlement_books[book] = {
            'mark_quality': _quality(rec.get('mark_quality')),
            'coverage': rec.get('coverage'),
            'coverage_state': rec.get('coverage_state'),
            'reconciled': rec.get('reconciled'),
            'pending_count': rec.get('pending_count'),
            'pending_initial': rec.get('pending_initial'),
            'pending': (rec.get('pending') or [])[:5],
            'pending_unresolved': rec.get('pending_unresolved'),
            'oldest_pending_age_s': rec.get('oldest_pending_age_s'),
            'settled_after_s': rec.get('settled_after_s'),
            'settle_attempts': len(rec.get('settle_attempts') or []),
            'settlement_deadline_s': rec.get('settlement_deadline_s'),
            'last_settlement_ms': rec.get('last_settlement_ms'),
            'next_boundary_ms': rec.get('next_boundary_ms'),
            'missing_count': rec.get('missing'),
        }
    obs = checks.get('funding_observability') or {}
    return {'ts': now_utc().isoformat(),
            'ok': v['ok'], 'critical': v['critical'],
            'heartbeat_age_s': checks['heartbeat']['age_s'],
            'services': checks['services'],
            'service_identity': (identity if identity is not None
                                 else service_identities()),
            'boot_id': boot if boot is not None else boot_id(),
            'writers': len(checks['writers']),
            'paper_only': _ok('paper_only'),
            'status_docs': checks['customer_heartbeat'],
            'evaluations': checks['strategy_evaluations'],
            'funding': checks['funding_ledger'],
            'coverage': _ok('funding_coverage'),
            # Both questions, separately: the venue's own evidence freshness
            # (`funding_evidence`) and the durable evidence ledger
            # (`funding_observability`). The old sample mislabelled the
            # ledger as the freshness check.
            'funding_evidence': checks.get('funding_evidence'),
            'funding_observability': checks.get('funding_observability'),
            # V16: the financial questions a stability window must answer,
            # recorded on every sample rather than only at the end.
            'financial': {
                'funding_financial_ok': funding_fin.get('ok'),
                'mark_quality': marks,
                'mark_quality_not_exact': sorted(
                    book for book, quality in marks.items()
                    if quality not in (None, 'exact')),
                'position_recovery': checks.get('position_recovery'),
                'account_isolation': checks.get('account_isolation'),
                'fees': checks.get('fees'),
                'heartbeat_ok': _ok('heartbeat'),
                'verified_zero_books': {
                    book: (rec or {}).get('verified_zero')
                    for book, rec in (obs.get('books') or {}).items()},
                # V16.3: per-book settlement timing, pending obligations and
                # reconciliation evidence (including the retry trail).
                'books': settlement_books,
            },
            'collector': (collector if collector is not None
                          else collector_state()),
            'dashboard': checks.get('dashboard', {}).get('ok'),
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
    state_path = os.path.join(args.outdir, STATE)
    state = read_state(state_path)
    run_id = uuid.uuid4().hex
    run_started = now_utc().isoformat()
    boot = boot_id()
    cumulative = int(state.get('samples') or 0)
    n = 0
    while True:
        started = time.time()
        n += 1
        gap_s, missed = None, 0
        prev = previous_sample(args.outdir)
        last_stamp = max(filter(None, [(prev or {}).get('ts'),
                                       state.get('last_ts')]), default=None)
        if last_stamp:
            try:
                last_ts = datetime.fromisoformat(str(last_stamp))
                gap_s = round((now_utc() - last_ts).total_seconds(), 1)
                missed = max(0, int(gap_s // args.interval) - 1)
            except (TypeError, ValueError):
                gap_s = None
        probed = service_identities()
        identity = merge_service_identities(state.get('services'), probed)
        # Compare against the previous record *before* overwriting it: a
        # restart is only visible in the transition.
        findings = restart_findings(state, identity, boot, os.getpid())
        collector = collector_state()
        try:
            s = sample(args.staging_db, args.dashboard, since,
                       identity=identity, boot=boot, collector=collector)
        except Exception as e:                   # noqa: BLE001 - reported
            s = {'ts': now_utc().isoformat(), 'ok': False,
                 'error': f'{type(e).__name__}: {e}'}
        cumulative += 1
        s['sample_no'] = cumulative
        s['run_sample_no'] = n
        s['interval_s'] = args.interval
        s['gap_s'] = gap_s
        s['missed_samples'] = missed
        s['monitor'] = {
            'pid': os.getpid(), 'run_id': run_id,
            'run_started_utc': run_started,
            'cumulative_samples': cumulative,
            'restart_detected': bool(findings.get('monitor_restart')),
            'previous_pid': findings.get('previous_pid'),
            'previous_run_id': findings.get('previous_run_id'),
            'boot_id': boot,
            'host_reboot': bool(findings.get('host_reboot')),
        }
        extra = []
        if gap_s is not None and gap_s > gap_limit:
            s['monitor_gap'] = True
            extra.append('monitor_gap')
        if findings.get('monitor_restart'):
            extra.append('monitor_restart')
        if findings.get('host_reboot'):
            extra.append('host_reboot')
        if findings.get('service_restarts'):
            # A service that changed PID/invocation was interrupted, no
            # matter what its NRestarts counter says.
            s['service_restarts'] = findings['service_restarts']
            extra.append('service_restart')
        if extra:
            s['ok'] = False
            s['critical'] = sorted(set(list(s.get('critical') or [])
                                       + extra))
        errors = append_sample(args.outdir, s, args.max_bytes, args.keep)
        rotate(os.path.join(args.outdir, 'ALERTS.log'), args.max_bytes, args.keep)
        for error in errors:
            print(f'evidence write failed: {error}', file=sys.stderr)
        if not s.get('ok'):
            restarted = [r['unit'] for r in
                         (findings.get('service_restarts') or [])]
            _alert(alerts, f"{s['ts']} ALERT critical={s.get('critical')} "
                           f"error={s.get('error')} "
                           f"heartbeat={s.get('heartbeat_age_s')} "
                           f"gap_s={gap_s} missed={missed} "
                           f"restarts={restarted}")
        state = {
            'schema': 1, 'run_id': run_id, 'pid': os.getpid(),
            'boot_id': boot,
            'first_ts': state.get('first_ts') or s['ts'],
            'last_ts': s['ts'], 'samples': cumulative,
            'last_ok': s.get('ok'), 'critical': s.get('critical'),
            'interval_s': args.interval, 'services': identity,
            'collector': collector,
        }
        write_json_atomic(state_path, state)
        write_heartbeat(hb_path, {
            'ts': s['ts'], 'ok': s.get('ok'), 'samples': cumulative,
            'interval_s': args.interval, 'critical': s.get('critical'),
            'gap_s': gap_s, 'missed_samples': missed,
            'pid': os.getpid(), 'run_id': run_id,
            'restart_detected': bool(findings.get('monitor_restart')),
            'service_restarts': [r['unit'] for r in
                                 findings.get('service_restarts') or []],
        })
        print(f"[{cumulative}] ok={s.get('ok')} hb={s.get('heartbeat_age_s')} "
              f"gap={gap_s} disk={s.get('disk', {}).get('used_pct')}%"
              f"{' restart' if findings.get('monitor_restart') else ''}")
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
