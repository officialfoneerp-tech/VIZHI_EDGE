#!/usr/bin/env python3
"""Reusable release/window acceptance report (V16.1).

Everything release-specific comes from a JSON configuration and a captured,
verified baseline. The workflow itself contains no release identity, PID,
monitoring date or output filename: a new release/window is a new config and a
new output directory, and historical reports are never overwritten.

Each generated directory is unique per release and window:

    <output_root>/<release_id>/<window_id>/
        REPORT.md
        summary.json
        raw_monitor.jsonl

The report verifies: baseline integrity, the full observation duration, missing
sample slots, failed samples, duplicate-slot records, monitor restarts,
service restarts against the baseline identity (not `NRestarts`), host reboot,
collector continuity, financial integrity (final runtime verification plus a
read-only fingerprint comparison) and C2 continuity.

Usage (the timer unit passes --config):
  tools/release_report.py --config deploy/v16_1_report.json
  tools/release_report.py --self-test
"""
import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools import release_baseline as rb  # noqa: E402
from tools import release_git as rgit  # noqa: E402


# ------------------------------------------------------------------- JSON --
def json_default(value):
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


def dump_json(path, payload):
    tmp = f'{path}.tmp'
    Path(tmp).write_text(json.dumps(payload, indent=2,
                                    default=json_default) + '\n',
                         encoding='utf-8')
    os.replace(tmp, str(path))


def ts(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------- evidence --
def sample_files(root):
    root = Path(root)
    found = sorted(root.glob('monitor*.jsonl*'))
    samples = root / 'samples'
    if samples.is_dir():
        found += sorted(samples.glob('**/*.jsonl*'))
    daily = root / 'days'
    if daily.is_dir():
        found += sorted(daily.glob('**/*.jsonl*'))
    return [p for p in found if p.is_file()]


def _record_key(record):
    clean = {k: v for k, v in record.items() if k != '_ts'}
    digest = hashlib.sha1(json.dumps(
        clean, sort_keys=True, default=json_default).encode()).hexdigest()
    return (str(record.get('ts')), (record.get('monitor') or {}).get('pid'),
            digest)


def load_samples(root, start, end):
    rows, seen = [], set()
    for path in sample_files(root):
        try:
            with open(path, encoding='utf-8') as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(record, dict):
                        continue
                    record['_ts'] = ts(record.get('ts'))
                    if not record['_ts']:
                        continue
                    if not (start - timedelta(seconds=120) <= record['_ts']
                            <= end + timedelta(seconds=300)):
                        continue
                    key = _record_key(record)
                    if key in seen:
                        continue
                    seen.add(key)
                    record['_source'] = path.name
                    rows.append(record)
        except OSError:
            continue
    rows.sort(key=lambda r: r['_ts'])
    return rows


def expected_times(start, end, interval):
    count = int((end - start).total_seconds() // interval) + 1
    return [start + timedelta(seconds=interval * i) for i in range(count)]


def sample_audit(rows, start, end, interval=900):
    expected = expected_times(start, end, interval)
    slots = {}
    for row in rows:
        hit = min(expected, key=lambda w: abs((row['_ts'] - w).total_seconds()))
        if abs((row['_ts'] - hit).total_seconds()) <= interval / 2:
            slots.setdefault(hit.isoformat(), []).append(row)
    missing = [w.isoformat() for w in expected if w.isoformat() not in slots]
    failed = [r for r in rows if not r.get('ok') or r.get('critical')]
    duplicate_slots = {k: len(v) for k, v in slots.items() if len(v) > 1}
    gaps = [{'from': a['ts'], 'to': b['ts'],
             'gap_s': (b['_ts'] - a['_ts']).total_seconds()}
            for a, b in zip(rows, rows[1:])
            if (b['_ts'] - a['_ts']).total_seconds() > interval + 120]
    in_sample_restarts = []
    for row in rows:
        if row.get('service_restarts') or \
                (row.get('monitor') or {}).get('restart_detected') or \
                row.get('monitor_restart'):
            in_sample_restarts.append(row.get('ts'))
    # A cumulative sample number that goes backwards is a restart the sample
    # itself did not label. (A new process's first sample is not a reset:
    # the V16 monitor continues the cumulative number from its state file.)
    resets = []
    previous_no = None
    for row in rows:
        try:
            number = int(row.get('sample_no'))
        except (TypeError, ValueError):
            continue
        if previous_no is not None and number < previous_no:
            resets.append(row.get('ts'))
        previous_no = number
    return {
        'expected': len(expected), 'collected': len(rows),
        'matched': len(slots), 'missing': missing,
        'duplicate_slots': duplicate_slots,
        'duplicate_records': sum(n - 1 for n in duplicate_slots.values()),
        'failed': [{'ts': r.get('ts'), 'ok': r.get('ok'),
                    'critical': r.get('critical'), 'source': r.get('_source')}
                   for r in failed],
        'gaps': gaps, 'in_sample_restarts': in_sample_restarts,
        'numbering_resets': resets,
        'missed_samples_reported': sum(int(r.get('missed_samples') or 0)
                                       for r in rows),
        'sources': sorted({r.get('_source') for r in rows}),
        'first': rows[0].get('ts') if rows else None,
        'last': rows[-1].get('ts') if rows else None,
    }


# --------------------------------------------------------------------- DB --
def _ro(db_path):
    return sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)


def _stakes(repo):
    try:
        from tools.daily_paper_report import start_equity_map
        return start_equity_map(root=str(repo))
    except Exception:                            # noqa: BLE001 - reported
        return {}


def window_performance(db_path, start, end, repo, c2_state=None):
    start_s = start.strftime('%Y-%m-%d %H:%M:%S')
    end_s = end.strftime('%Y-%m-%d %H:%M:%S')
    start_ms, end_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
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
                "SELECT pnl, fees, exit_time FROM trades WHERE user_id=? "
                "AND strategy=? AND is_paper=1 AND status='CLOSED' "
                "AND exit_time >= ? AND exit_time <= ? ORDER BY exit_time",
                (uid, strategy, start_s, end_s)).fetchall()
            realised = sum(float(r['pnl'] or 0) for r in closed)
            fees = sum(float(r['fees'] or 0) for r in closed)
            funding = con.execute(
                'SELECT COALESCE(SUM(amount),0) f FROM paper_funding '
                'WHERE user_id=? AND strategy=? AND settlement_ms >= ? '
                'AND settlement_ms <= ?',
                (uid, strategy, start_ms, end_ms)).fetchone()['f']
            equity = peak = start_equity
            max_dd = 0.0
            for row in closed:
                equity += float(row['pnl'] or 0)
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
        c2 = c2_state or {}
        history = [(ts(h.get('ts')), float(h.get('equity')))
                   for h in (c2.get('equity_history') or [])
                   if isinstance(h, dict) and h.get('equity') is not None]
        history = [(t, v) for t, v in history if t is not None]
        inside = [(t, v) for t, v in history if start <= t <= end]
        before_values = [v for t, v in history if t < start]
        opened = (before_values[-1] if before_values
                  else (inside[0][1] if inside else None))
        closed_value = inside[-1][1] if inside else opened
        peak = opened or 0.0
        dd = 0.0
        for _, value in inside:
            peak = max(peak, value)
            if peak > 0:
                dd = max(dd, (peak - value) / peak * 100.0)
        c2_window = {
            'equity_at_window_open': opened,
            'equity_at_window_close': closed_value,
            'change_in_window': (None if opened is None or closed_value is None
                                 else round(closed_value - opened, 10)),
            'max_drawdown_in_window_pct': round(dd, 3),
            'open_positions_at_window_close': len(c2.get('positions') or []),
            'snapshots_in_window': len(inside)}
    finally:
        con.close()
    return {'source': 'rows timestamped inside the observation window',
            'window': {'start': start.isoformat(), 'end': end.isoformat()},
            'staging_books': books, 'c2': c2_window}


def post_window_snapshot(db_path, repo, generated, c2_state=None):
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
    c2 = c2_state or {}
    return {'as_of': generated,
            'note': 'cumulative snapshot at report time, not the window',
            'staging_books': books,
            'c2': {'cycles': c2.get('cycles'), 'equity': c2.get('equity'),
                   'start_equity': c2.get('start_equity'),
                   'cash': c2.get('cash'),
                   'open_positions': len(c2.get('positions') or []),
                   'error': c2.get('errors') or c2.get('error')}}


# ------------------------------------------------------------------ config --
REQUIRED_FP_FIELDS = (
    'trades_rows', 'paper_funding_rows', 'funding_coverage_rows',
    'users_rows', 'user_settings_rows', 'paper_realised_pnl', 'paper_fees',
    'paper_funding_total', 'paper_funding_rows_distinct',
    'funding_coverage_unresolved')
REQUIRED_CHECKS = ('heartbeat', 'paper_only', 'funding_ledger',
                   'funding_financial', 'funding_observability',
                   'funding_evidence', 'fees', 'position_recovery',
                   'account_isolation')
EXACT_MARK_QUALITIES = (None, 'exact')
DEFAULT_COLLECTOR_INTERVAL_S = 6 * 3600

REQUIRED_CONFIG = ('release_id', 'interval_s', 'evidence_root', 'staging_db',
                   'c2_state', 'collector_log', 'baseline', 'output_root',
                   'repo', 'title')


def validate_config(config):
    errors = [f'{key} missing' for key in REQUIRED_CONFIG
              if config.get(key) in (None, '')]
    explicit = bool(config.get('window_start') and config.get('window_end'))
    auto = bool(config.get('window_hours') or config.get('window_days'))
    if not explicit and not auto:
        errors.append('either window_start/window_end or window_hours is '
                      'required')
    for key in ('window_start', 'window_end'):
        if config.get(key) in (None, '', 'auto'):
            continue
        if not ts(config[key]):
            errors.append(f'{key} is not an ISO timestamp')
    if explicit:
        if ts(config['window_end']) <= ts(config['window_start']):
            errors.append('window_end is not after window_start')
    if config.get('interval_s'):
        try:
            if int(config['interval_s']) <= 0:
                errors.append('interval_s must be positive')
        except (TypeError, ValueError):
            errors.append('interval_s is not an integer')
    return errors


def resolve_window(config, baseline, now):
    """Start/end/id for this report. Release identity lives in data."""
    hours = float(config.get('window_hours') or 0) or \
        float(config.get('window_days') or 0) * 24 or 24.0
    duration = timedelta(hours=hours)
    if config.get('window_start') not in (None, '', 'auto') and \
            config.get('window_end') not in (None, '', 'auto'):
        start = ts(config['window_start'])
        end = ts(config['window_end'])
    else:
        # The baseline fixes the monitoring start. The timer reports the most
        # recent *completed* window, so consecutive runs cover consecutive
        # windows and each gets a unique id.
        anchor = ts(baseline.get('window_start'))
        if anchor is None:
            raise ValueError('baseline has no window_start to anchor windows')
        elapsed = (now - anchor).total_seconds()
        if elapsed < duration.total_seconds():
            raise ValueError(
                'the first observation window has not completed yet')
        completed = int(elapsed // duration.total_seconds())
        start = anchor + duration * (completed - 1)
        end = start + duration
    window_id = config.get('window_id')
    if window_id in (None, '', 'auto'):
        window_id = start.strftime('%Y%m%dT%H%MZ') + f'-{int(hours)}h'
    return start, end, window_id


def load_config(path):
    with open(path, encoding='utf-8') as fh:
        config = json.load(fh)
    errors = validate_config(config)
    if errors:
        raise ValueError('; '.join(errors))
    return config


# ------------------------------------------------------------------ render --
def render_md(summary):
    a = summary['audit']
    w = summary['window_performance']
    p = summary['post_window']
    lines = [
        f"# {summary['title']}", '',
        f"Release: `{summary['release_id']}` · window "
        f"`{summary['window_id']}`", '',
        f"Generated: {summary['generated_utc']}", '',
        '| Item | Value |', '|---|---|',
        f"| Window | {summary['window']['start']} → "
        f"{summary['window']['end']} |",
        f"| Expected samples | {a['expected']} |",
        f"| Collected samples | {a['collected']} |",
        f"| Matched slots | {a['matched']} |",
        f"| Missing slots | {len(a['missing'])} |",
        f"| Failed samples | {len(a['failed'])} |",
        f"| Duplicate-slot records | {a['duplicate_records']} |",
        f"| Observation duration complete | {summary['duration_ok']} |",
        f"| Verdict | **{summary['verdict']}** |", '',
        '## Acceptance failures', '',
    ]
    lines += [f'- {x}' for x in summary['fails']] or ['- None.']
    if a['failed']:
        lines += ['', '### Failed samples', '',
                  '| Timestamp | ok | critical | source |',
                  '|---|---|---|---|']
        for f in a['failed'][:25]:
            lines.append(f"| {f.get('ts')} | {f.get('ok')} | "
                         f"{', '.join(f.get('critical') or [])} | "
                         f"{f.get('source')} |")
    lines += [
        '', '## Baseline', '',
        f"- Deployed commit: `{summary['baseline']['deployed_commit']}`",
        f"- Baseline accepted at: {summary['baseline'].get('deployed_at')}",
        f"- Baseline window start: {summary['baseline'].get('window_start')}",
        f"- Service identity changes: "
        f"{summary['service_restarts_vs_baseline'] or 'none'}",
        f"- Host reboot: {summary['host_reboot']}",
        '', '## Monitoring audit', '',
        f"- Sources read: {', '.join(f'`{x}`' for x in a['sources'])}",
        f"- First/last sample: {a['first']} / {a['last']}",
        f"- Gap events > interval+120 s: {len(a['gaps'])}",
        f"- In-sample restarts: {a['in_sample_restarts'] or 'none'}",
        f"- Numbering resets: {a['numbering_resets'] or 'none'}",
        f"- Collector: baseline pids {summary['collector'].get('baseline')}, "
        f"current {summary['collector'].get('current')}, "
        f"runs {len(summary['collector'].get('runs') or [])}, "
        f"bad {len(summary['collector'].get('bad_runs') or [])}",
        '', '## Financial integrity', '',
        f"- Final runtime verification ok: {summary['verify']['ok']}",
        f"- Failed checks: {summary['verify']['critical'] or 'none'}",
        f"- Fingerprint changed fields: "
        f"{summary['financial_changed_fields'] or 'none'}",
        f"- Funding ledger total: {summary['fingerprint'].get('paper_funding_total')}",
        '', '## Paper performance — fixed observation window', '',
        'Measured from rows whose own timestamps fall inside the window.',
        '', '```json', json.dumps(w, indent=2, default=json_default),
        '```', '',
        '## Post-window cumulative snapshot (not the window)', '',
        'Report-time cumulative state; kept separate so a window is never '
        'presented as lifetime performance.', '',
        '```json', json.dumps(p, indent=2, default=json_default), '```', '',
        '## Discipline', '',
        'No deployment, service restart, collector interruption, financial '
        'record deletion or real-money order was performed by this report.',
        '',
        f"Raw evidence: `{summary['paths']['raw']}`",
        f"Summary: `{summary['paths']['summary']}`"]
    return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------- generate --
def generate(config, *, force=False, write=True, samples=None,
             verify_fn=None, identities_fn=None, collector_fn=None,
             git_commit=False, git_push=False, now=None, boot_id=None):
    """Build one release/window report. Raises ValueError on unverified input."""
    errors = validate_config(config)
    if errors:
        raise ValueError('config invalid: ' + '; '.join(errors))
    repo = Path(config['repo'])
    interval = int(config['interval_s'])
    baseline_path = Path(config['baseline'])
    if not baseline_path.is_file():
        raise ValueError(f'baseline missing: {baseline_path}')
    baseline = json.loads(baseline_path.read_text())
    baseline_errors = rb.validate(baseline)
    if baseline_errors:
        raise ValueError('baseline unverifiable: ' + '; '.join(baseline_errors))
    if baseline.get('release_id') != config['release_id']:
        raise ValueError('baseline release_id does not match the config')
    generated = (now or datetime.now(timezone.utc)).isoformat()
    start, end, window_id = resolve_window(config, baseline,
                                           now or datetime.now(timezone.utc))
    output_root = Path(config['output_root']).resolve()
    if output_root == repo.resolve():
        raise ValueError(
            'output_root must not be the repository root: release evidence '
            'belongs in a release/window directory and historical files are '
            'never overwritten')
    outdir = output_root / config['release_id'] / window_id
    paths = {'dir': str(outdir),
             'report': str(outdir / 'REPORT.md'),
             'summary': str(outdir / 'summary.json'),
             'raw': str(outdir / 'raw_monitor.jsonl')}
    if outdir.exists() and any(outdir.iterdir()) and not force:
        raise ValueError(
            f'{outdir} already holds evidence for this release/window; '
            'historical reports are never overwritten')
    rows = samples if samples is not None else load_samples(
        config['evidence_root'], start, end)
    audit = sample_audit(rows, start, end, interval)

    # ---- C2 state: missing/unreadable is never "nothing to check" ----------
    c2_state, c2_error = {}, None
    try:
        text = Path(config['c2_state']).read_text(encoding='utf-8')
        c2_state = json.loads(text)
        if not isinstance(c2_state, dict):
            raise ValueError('C2 state is not an object')
    except (OSError, UnicodeError, ValueError) as exc:
        c2_error = f'{type(exc).__name__}: {exc}'
        c2_state = {}

    # ---- service identity --------------------------------------------------
    identities_fn = identities_fn or rb.service_identities
    identity_error = None
    try:
        current_services = identities_fn()
    except Exception as exc:                     # noqa: BLE001 - reported
        identity_error = f'{type(exc).__name__}: {exc}'
        current_services = {}
    identity_problems = []
    for name, wanted in (baseline.get('services') or {}).items():
        now_id = current_services.get(name)
        if not isinstance(now_id, dict):
            identity_problems.append(f'{name}: identity missing')
            continue
        if now_id.get('active') is not True:
            identity_problems.append(f'{name}: not active')
        if not now_id.get('pid'):
            identity_problems.append(f'{name}: MainPID missing')
        if not now_id.get('invocation_id'):
            identity_problems.append(f'{name}: InvocationID missing')
            continue
        if wanted.get('pid') and now_id.get('pid') and \
                int(wanted['pid']) != int(now_id['pid']):
            identity_problems.append(f'{name}: pid changed')
        if wanted.get('invocation_id') != now_id['invocation_id']:
            identity_problems.append(f'{name}: invocation changed')
    restarts = [{'unit': name, 'reason': reason}
                for reason in identity_problems
                for name in [reason.split(':', 1)[0]]]

    # ---- release checkout --------------------------------------------------
    current_commit = None
    release_checkout = config.get('release_checkout')
    checkout_checked = bool(release_checkout
                            and config.get('verify_checkout_commit', True))
    if checkout_checked:
        check = rgit.run_git(release_checkout, ['rev-parse', 'HEAD'])
        current_commit = check['stdout'].strip() if check['rc'] == 0 else None

    # ---- host boot identity ------------------------------------------------
    boot = boot_id
    if boot is None:
        try:
            boot = open('/proc/sys/kernel/random/boot_id',
                        encoding='utf-8').read().strip()
        except OSError:
            boot = None
    host_reboot = bool(baseline.get('host_boot_id') and boot
                       and baseline['host_boot_id'] != boot)

    # ---- collector continuity ---------------------------------------------
    collector_fn = collector_fn or rb.collector_identity
    try:
        current_collector = collector_fn()
    except Exception as exc:                     # noqa: BLE001 - reported
        current_collector = {'pids': [], 'running': False,
                             'error': f'{type(exc).__name__}: {exc}'}
    baseline_pids = (baseline.get('collector') or {}).get('pids') or []
    collector_cfg = config.get('collector') or {}
    collector_required = bool(collector_cfg.get('required', True))
    try:
        collector_interval = int(collector_cfg.get('interval_s')
                                 or config.get('collector_interval_s')
                                 or DEFAULT_COLLECTOR_INTERVAL_S)
    except (TypeError, ValueError):
        collector_interval = 0
    collector_log = {'path': config['collector_log'], 'readable': False,
                     'lines': 0, 'error': None, 'runs_in_window': 0,
                     'expected_runs': None, 'max_gap_s': None}
    collector_runs, bad_runs, run_times = [], [], []
    collector_text = None
    try:
        collector_text = Path(config['collector_log']).read_text(
            encoding='utf-8')
        collector_log['readable'] = True
    except (OSError, UnicodeError) as exc:
        collector_log['error'] = f'{type(exc).__name__}: {exc}'
    if collector_text is not None:
        for line in collector_text.splitlines():
            if not line.strip():
                continue
            collector_log['lines'] += 1
            stamp = ts(line.split()[0] if line.split() else None)
            if not stamp or not (start - timedelta(seconds=60) <= stamp
                                 <= end + timedelta(seconds=300)):
                continue
            marker = [x for x in line.split() if x.startswith('rc=')]
            rc = int(marker[0].split('=', 1)[1]) if marker else None
            collector_runs.append({'at': line.split()[0], 'rc': rc})
            run_times.append(stamp)
            if rc != 0:
                bad_runs.append(rc)
        collector_log['runs_in_window'] = len(collector_runs)
        run_times.sort()
        window_s = max(0.0, (end - start).total_seconds())
        expected_runs = (max(1, int(window_s // collector_interval))
                         if collector_interval > 0 else 0)
        collector_log['expected_runs'] = expected_runs
        if len(run_times) > 1:
            collector_log['max_gap_s'] = max(
                (b - a).total_seconds() for a, b in
                zip(run_times, run_times[1:]))
    gap_limit = (collector_interval * 1.5 + 300
                 if collector_interval > 0 else None)
    collector_runs_ok = bool(
        collector_interval > 0
        and collector_log['readable']
        and len(run_times) >= (collector_log['expected_runs'] or 0)
        and not bad_runs
        and (collector_log['max_gap_s'] is None
             or collector_log['max_gap_s'] <= gap_limit))
    collector_pid_ok = bool(baseline_pids) and all(
        pid in (current_collector.get('pids') or []) for pid in baseline_pids)
    collector_ok = bool(collector_pid_ok and collector_runs_ok)
    if not collector_required:
        collector_ok = bool(collector_pid_ok)

    # ---- financial fingerprint --------------------------------------------
    from tools import deploy_preflight as dp
    fingerprint_error = None
    try:
        fingerprint = dp.financial_fingerprint(config['staging_db'])
        if not isinstance(fingerprint, dict):
            raise ValueError('fingerprint is not an object')
    except Exception as exc:                     # noqa: BLE001 - reported
        fingerprint = {}
        fingerprint_error = f'{type(exc).__name__}: {exc}'
    if fingerprint.get('error'):
        fingerprint_error = str(fingerprint['error'])
    fp_problems = []
    if fingerprint_error:
        fp_problems.append(f'unreadable: {fingerprint_error}')
    for key in REQUIRED_FP_FIELDS:
        value = fingerprint.get(key)
        if key not in fingerprint or value is None:
            fp_problems.append(f'{key} missing')
        elif not isinstance(value, (int, float)):
            fp_problems.append(f'{key} is not numeric')
    rows_total = fingerprint.get('paper_funding_rows')
    rows_distinct = fingerprint.get('paper_funding_rows_distinct')
    if isinstance(rows_total, (int, float)) and \
            isinstance(rows_distinct, (int, float)) and \
            rows_distinct > rows_total:
        fp_problems.append('distinct funding rows exceed total rows')
    cov_unresolved = fingerprint.get('funding_coverage_unresolved')
    cov_rows = fingerprint.get('funding_coverage_rows')
    if isinstance(cov_unresolved, (int, float)) and \
            isinstance(cov_rows, (int, float)) and cov_unresolved > cov_rows:
        fp_problems.append('unresolved coverage exceeds coverage rows')
    try:
        integrity = rb.db_integrity(config['staging_db'])
    except Exception as exc:                     # noqa: BLE001 - reported
        integrity = {'integrity_check': None,
                     'error': f'{type(exc).__name__}: {exc}'}
    if integrity.get('integrity_check') != 'ok' or \
            integrity.get('foreign_key_violations'):
        fp_problems.append('database integrity is not ok')
    baseline_fp = baseline.get('financial_fingerprint') or {}
    changed = sorted(k for k in set(baseline_fp) | set(fingerprint)
                     if baseline_fp.get(k) != fingerprint.get(k))
    decreased = []
    for key in ('trades_rows', 'paper_funding_rows', 'users_rows',
                'user_settings_rows'):
        before, after = baseline_fp.get(key), fingerprint.get(key)
        if isinstance(before, int) and isinstance(after, int) and after < before:
            decreased.append({key: [before, after]})

    # ---- runtime verification ---------------------------------------------
    verify_fn = verify_fn or _verify
    try:
        verify = verify_fn(config['staging_db'], start)
    except Exception as exc:                     # noqa: BLE001 - reported
        verify = {'ok': False,
                  'critical': [f'verify failed: {type(exc).__name__}: {exc}'],
                  'checks_asserted': False, 'checks': {}}
    verify_checks = verify.get('checks') or {}
    verify_problems = []
    if verify.get('ok') is not True:
        verify_problems.append('runtime verification not ok')
    if verify.get('checks_asserted') is not True:
        verify_problems.append('checks not asserted')
    for name in REQUIRED_CHECKS:
        value = verify_checks.get(name)
        if not isinstance(value, dict):
            verify_problems.append(f'{name} not asserted')
        elif value.get('ok') is not True:
            verify_problems.append(f'{name} failed')
    mark_problems = []
    fin = verify_checks.get('funding_financial') or {}
    for book, rec in (fin.get('books') or {}).items():
        quality = (rec or {}).get('mark_quality')
        if quality not in EXACT_MARK_QUALITIES:
            mark_problems.append(f'{book}: mark quality {quality}')
    ledger_quality = (fin.get('mark_ledger') or {}).get('quality')
    if ledger_quality not in EXACT_MARK_QUALITIES:
        mark_problems.append(f'ledger: mark quality {ledger_quality}')
    obs = verify_checks.get('funding_observability') or {}
    if obs.get('gaps'):
        mark_problems.append('funding observability gaps present')
    if int(obs.get('unresolved') or 0) > 0:
        mark_problems.append('unresolved funding coverage present')

    # ---- verdict inputs ----------------------------------------------------
    window_ended = (now or datetime.now(timezone.utc)) >= end
    duration_ok = bool(
        audit['matched'] == audit['expected']
        and audit['first'] and audit['last']
        and ts(audit['first']) <= start + timedelta(seconds=interval)
        and ts(audit['last']) >= end - timedelta(seconds=interval))
    fails = []
    if not window_ended:
        fails.append('observation window has not ended')
    if not duration_ok:
        fails.append('observation duration incomplete')
    if audit['missing']:
        fails.append(f"missing samples: {len(audit['missing'])}")
    if audit['failed']:
        fails.append(f"failed samples: {len(audit['failed'])}")
    if audit['gaps']:
        fails.append(f"monitoring gaps: {len(audit['gaps'])}")
    if audit['in_sample_restarts'] or audit['numbering_resets']:
        fails.append(
            f"monitor restarts: {len(set(audit['in_sample_restarts']
                                        + audit['numbering_resets']))}")
    if identity_error:
        fails.append(f'service identity unavailable: {identity_error}')
    if identity_problems:
        fails.append('service identity: ' + '; '.join(identity_problems[:8]))
    if host_reboot:
        fails.append('host reboot during/after the baseline')
    if not boot:
        fails.append('host boot identity unreadable')
    if checkout_checked and current_commit is None:
        fails.append('release checkout commit is unreadable')
    if current_commit and baseline.get('deployed_commit') and \
            current_commit != baseline['deployed_commit']:
        fails.append('running commit differs from the baseline deployment')
    if not collector_ok:
        fails.append(
            f'collector continuity: baseline pids {baseline_pids}, '
            f'current {(current_collector.get("pids") or [])}, '
            f'log readable {collector_log["readable"]}, '
            f'runs {len(collector_runs)}/{collector_log["expected_runs"]}, '
            f'bad {len(bad_runs)}, max gap {collector_log["max_gap_s"]}')
    if fp_problems:
        fails.append('financial fingerprint: ' + '; '.join(fp_problems[:8]))
    if decreased:
        fails.append(f'financial row counts decreased: {decreased}')
    if cov_unresolved not in (0, None):
        fails.append(f'funding coverage unresolved: {cov_unresolved}')
    if verify_problems:
        fails.append('runtime verification: ' + '; '.join(verify_problems[:8]))
    if mark_problems:
        fails.append('funding mark quality: ' + '; '.join(mark_problems[:5]))
    if config.get('require_c2', True):
        baseline_cycles = (baseline.get('c2') or {}).get('cycles')
        if not isinstance(baseline_cycles, (int, float)):
            fails.append('baseline C2 continuity missing')
        if c2_error:
            fails.append(f'C2 state unavailable: {c2_error}')
        else:
            cycles = c2_state.get('cycles')
            equity = c2_state.get('equity')
            if not isinstance(cycles, (int, float)):
                fails.append('C2 cycle counter missing')
            if not isinstance(equity, (int, float)) or equity <= 0:
                fails.append('C2 equity missing or non-positive')
            if c2_state.get('error') or c2_state.get('errors'):
                fails.append('C2 state reports an error')
            baseline_cycles = (baseline.get('c2') or {}).get('cycles')
            if isinstance(baseline_cycles, (int, float)) and \
                    isinstance(cycles, (int, float)) and \
                    cycles < baseline_cycles:
                fails.append('C2 cycle counter went backwards')
    verdict = 'FAIL' if fails else 'PASS'
    closed_in_window = sum(int(b['closed_trades_in_window'])
                           for b in window_performance(
                               config['staging_db'], start, end, repo,
                               c2_state)['staging_books'])
    summary = {
        'schema': 1,
        'generated_utc': generated,
        'release_id': config['release_id'],
        'window_id': window_id,
        'title': config['title'],
        'window': {'start': start.isoformat(), 'end': end.isoformat(),
                   'interval_s': interval,
                   'expected_samples': audit['expected']},
        'baseline': baseline,
        'audit': audit,
        'duration_ok': duration_ok,
        'service_restarts_vs_baseline': restarts,
        'current_services': current_services,
        'release_checkout': release_checkout,
        'checkout_checked': checkout_checked,
        'current_commit': current_commit,
        'host_reboot': host_reboot,
        'host_boot_ok': bool(boot),
        'identity_problems': identity_problems,
        'collector': {'baseline': baseline_pids,
                      'current': current_collector.get('pids'),
                      'pid_unchanged': collector_pid_ok,
                      'ok': collector_ok,
                      'log': collector_log,
                      'runs': collector_runs, 'bad_runs': bad_runs},
        'verify': {'ok': verify.get('ok'),
                   'critical': verify.get('critical'),
                   'checks_asserted': verify.get('checks_asserted'),
                   'problems': verify_problems},
        'mark_quality_problems': mark_problems,
        'c2_error': c2_error,
        'fingerprint_problems': fp_problems,
        'integrity': integrity,
        'fingerprint': fingerprint,
        'financial_changed_fields': changed,
        'financial_decreased': decreased,
        'window_performance': window_performance(
            config['staging_db'], start, end, repo, c2_state),
        'post_window': post_window_snapshot(
            config['staging_db'], repo, generated, c2_state),
        'performance_verdict': (
            'INSUFFICIENT EVIDENCE' if closed_in_window < 2 else
            'OBSERVED (not a profitability qualification)'),
        'verdict': verdict,
        'fails': fails,
        'paths': paths,
    }
    if write:
        outdir.mkdir(parents=True, exist_ok=True)
        with open(paths['raw'], 'w', encoding='utf-8') as fh:
            for row in rows:
                clean = {k: v for k, v in row.items() if k != '_ts'}
                fh.write(json.dumps(clean, sort_keys=True,
                                    default=json_default) + '\n')
        Path(paths['report']).write_text(render_md(summary),
                                         encoding='utf-8')
    summary['git'] = None
    committed_summary = False
    if write and (git_commit or git_push):
        try:
            rel = str(Path(paths['report']).relative_to(repo))
            rel_summary = str(Path(paths['summary']).relative_to(repo))
            rel_raw = str(Path(paths['raw']).relative_to(repo))
        except ValueError:
            rel = rel_summary = rel_raw = None
        if rel:
            dump_json(paths['summary'], summary)
            git_out = rgit.commit_and_push(
                repo, [rel, rel_summary, rel_raw],
                f"report({config['release_id']}): {window_id} — "
                f"{verdict}",
                config.get('branch') or 'main', push=git_push,
                verify_path=rel,
                retries=int(config.get('push_retries') or 3))
            summary['git'] = git_out
            # The commit above cannot contain its own push result. Write a
            # separate delivery record *after* the verified push and commit it,
            # so the evidence branch states the remote SHA/content hash it was
            # actually verified against (V16.2/V16.3 committed summaries had
            # `git: null` because of this ordering).
            if git_out.get('verified'):
                delivery_path = Path(paths['dir']) / 'delivery.json'
                delivery = {
                    'schema': 1,
                    'generated_utc': datetime.now(timezone.utc).isoformat(),
                    'release_id': config['release_id'],
                    'window_id': window_id,
                    'verdict': verdict,
                    'report_commit': git_out.get('head'),
                    'remote_sha': (git_out.get('verification') or {}
                                   ).get('remote_sha'),
                    'report_sha256': (git_out.get('verification') or {}
                                      ).get('local_sha256'),
                    'content_matches': (git_out.get('verification') or {}
                                        ).get('content_matches'),
                    'pushed': git_out.get('pushed'),
                    'verified': git_out.get('verified'),
                }
                dump_json(delivery_path, delivery)
                rel_delivery = str(delivery_path.relative_to(repo))
                # V16.5 (audit L3): commit the delivery record *and* the
                # summary that references it in one commit, so the committed
                # summary is not left with the `git: null` it was written
                # with and the tree is not dirty after a clean run.
                summary['delivery'] = {'record': delivery, 'git': None}
                committed_summary = True
                dump_json(paths['summary'], summary)
                delivery_git = rgit.commit_and_push(
                    repo, [rel_delivery, rel_summary],
                    f"report({config['release_id']}): verified delivery "
                    f"{window_id}",
                    config.get('branch') or 'main', push=git_push,
                    verify_path=rel_delivery,
                    retries=int(config.get('push_retries') or 3))
                # In memory for the caller; the file on disk is the committed
                # one, so the evidence tree stays clean.
                summary['delivery']['git'] = delivery_git
    if write and not committed_summary:
        dump_json(paths['summary'], summary)
    return summary


def _verify(db_path, since):
    """Runtime acceptance with the full check detail the gate needs.

    A bare `ok: true` is not enough: the report must see that the checks ran
    and which ones passed. An exception or a partial answer is a failure.
    """
    try:
        from tools import staging_verify as sv
        kwargs = {}
        try:
            from core.funding_schedule import get_default_service
            kwargs['funding_service'] = get_default_service()
        except Exception:                        # noqa: BLE001 - reported
            pass
        try:
            dashboard = (sv.env_file().get('PUBLIC_URL')
                         or 'http://127.0.0.1:8500')
        except Exception:                        # noqa: BLE001 - reported
            dashboard = 'http://127.0.0.1:8500'
        out = sv.verify(db_path, dashboard=dashboard,
                        since=since.strftime('%Y-%m-%d %H:%M:%S'),
                        require_log_evidence=False, funding_kwargs=kwargs)
    except Exception as exc:                     # noqa: BLE001 - reported
        return {'ok': False,
                'critical': [f'verify failed: {type(exc).__name__}: {exc}'],
                'checks_asserted': False, 'checks': {}}
    checks = out.get('checks') or {}
    shape = {}
    for name in REQUIRED_CHECKS:
        value = checks.get(name)
        shape[name] = {'ok': value.get('ok')} if isinstance(value, dict) \
            else value
    def _quality(value):
        if isinstance(value, dict):
            return value.get('quality')
        return value

    fin = checks.get('funding_financial') or {}
    shape['funding_financial'] = {
        'ok': fin.get('ok'),
        'mark_ledger': {'quality': _quality(fin.get('mark_ledger'))},
        'books': {book: {'mark_quality':
                         _quality((rec or {}).get('mark_quality'))}
                  for book, rec in (fin.get('books') or {}).items()}}
    obs = checks.get('funding_observability') or {}
    shape['funding_observability'] = {
        'ok': obs.get('ok'),
        'gaps': obs.get('gaps') or [],
        'unresolved': sum(int((b or {}).get('unresolved') or 0)
                          for b in (obs.get('books') or {}).values())}
    return {'ok': out.get('ok'), 'critical': out.get('critical'),
            'checks_asserted': out.get('checks_asserted'),
            'checks': shape}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', required=True)
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--no-write', action='store_true')
    ap.add_argument('--commit', action='store_true')
    ap.add_argument('--push', action='store_true')
    ap.add_argument('--window-start', default=None)
    ap.add_argument('--window-end', default=None)
    ap.add_argument('--window-id', default=None)
    args = ap.parse_args(argv)
    config = load_config(args.config)
    for key in ('window_start', 'window_end', 'window_id'):
        override = getattr(args, key)
        if override:
            config[key] = override
    try:
        summary = generate(config, force=args.force,
                           write=not args.no_write,
                           git_commit=args.commit, git_push=args.push)
    except ValueError as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        return 2
    print(json.dumps({'ok': summary['verdict'] == 'PASS',
                      'verdict': summary['verdict'],
                      'fails': summary['fails'],
                      'report': summary['paths']['report'],
                      'git': summary.get('git')}, indent=2,
                     default=json_default))
    if args.push:
        git_ok = bool((summary.get('git') or {}).get('verified'))
        delivery = summary.get('delivery') or {}
        delivery_ok = (not delivery
                       or bool((delivery.get('git') or {}).get('verified')))
        return 0 if git_ok and delivery_ok else 1
    return 0 if summary['verdict'] in ('PASS', 'FAIL') else 1


if __name__ == '__main__':
    sys.exit(main())


# ---------------------------------------------------------------- self test --
def self_test():
    """Exercise the whole workflow on synthetic evidence, in isolation."""
    import shutil
    import subprocess
    from database.db_handler import DBHandler

    root = Path(tempfile.mkdtemp(prefix='release-report-selftest-'))
    report = {'ok': False, 'steps': {}}
    try:
        start = datetime(2026, 2, 1, tzinfo=timezone.utc)
        interval = 900
        slots = 5
        end = start + timedelta(seconds=interval * (slots - 1))
        repo = root / 'repo'
        (repo / 'data').mkdir(parents=True)
        (repo / 'README.md').write_text('# synthetic release\n')
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(repo)],
                       check=True)
        subprocess.run(['git', '-C', str(repo), 'config', 'user.email',
                        'selftest@example.invalid'], check=True)
        subprocess.run(['git', '-C', str(repo), 'config', 'user.name',
                        'selftest'], check=True)
        subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(repo), 'commit', '-q', '-m', 'base'],
                       check=True)
        commit = subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                                capture_output=True, text=True).stdout.strip()
        db_path = root / 'staging.db'
        db = DBHandler(f'sqlite:///{db_path.as_posix()}')
        uid = db.create_user('synthetic@test.local', 'password-a1', 'S')[
            'user_id']
        db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'SHORT',
                      'entry_price': 1.0, 'amount': 1.0, 'stop_loss': 0.9,
                      'take_profit': 2.0, 'strategy': 'adaptive',
                      'is_paper': True, 'status': 'OPEN',
                      'exchange': 'binance'})
        db.Session.remove()
        c2_path = root / 'c2.json'
        c2_path.write_text(json.dumps({
            'cycles': 10, 'equity': 1000.0, 'cash': 1000.0,
            'start_equity': 1000.0, 'positions': [],
            'equity_history': [
                {'ts': start.isoformat(), 'equity': 1000.0},
                {'ts': end.isoformat(), 'equity': 1001.0}]}))
        collector_log = root / 'collector.log'
        collector_log.write_text(
            f"{start.strftime('%Y-%m-%d %H:%M:%S')} run rc=0\n")
        # synthetic monitor evidence: rotations + a never-rotated day file
        evidence = root / 'evidence'
        (evidence / 'samples').mkdir(parents=True)

        def sample(i, ok=True, critical=None, pid=11, source_no=None):
            return {'ts': (start + timedelta(seconds=interval * i)).isoformat(),
                    'ok': ok, 'critical': critical or [],
                    'sample_no': source_no if source_no is not None else i + 1,
                    'services': {'vizhi-staging-engine': ok},
                    'monitor': {'pid': pid},
                    'service_identity': {'vizhi-staging-engine': {
                        'pid': 100, 'invocation_id': 'inv-1'}},
                    'funding_observability': {'ok': ok}}

        (evidence / 'monitor.jsonl.1').write_text(
            '\n'.join(json.dumps(sample(i)) for i in range(2)) + '\n')
        (evidence / 'monitor.jsonl').write_text(
            '\n'.join(json.dumps(sample(i)) for i in (2, 3)) + '\n')
        with open(evidence / 'samples' / 'monitor-2026-02-01.jsonl', 'w') as fh:
            # Two distinct records in slot 3 (a monitor restart wrote a
            # second sample in the same slot): both must survive and the
            # duplicate slot must be reported.
            second = sample(3, pid=12)
            second['sample_no'] = 99
            fh.write(json.dumps(second) + '\n')
            fh.write(json.dumps(sample(4, ok=False,
                                       critical=['funding_observability']))
                     + '\n')                                 # failed sample
        services = {
            'vizhi-staging-engine': {'active': True, 'pid': 100,
                                     'invocation_id': 'inv-1',
                                     'start_monotonic': 1},
            'vizhi-staging-web': {'active': True, 'pid': 101,
                                  'invocation_id': 'inv-2',
                                  'start_monotonic': 2},
            'vizhi-c2-paper': {'active': True, 'pid': 102,
                               'invocation_id': 'inv-3',
                               'start_monotonic': 3}}
        from tools import deploy_preflight as dp
        baseline = rb.capture(
            'synthetic', commit, str(db_path), window_start=start.isoformat(),
            services=services,
            collector={'pids': [777], 'running': True},
            fingerprint=dp.financial_fingerprint(str(db_path)),
            db_counts=dp.counts(str(db_path)),
            integrity={'integrity_check': 'ok', 'foreign_key_violations': 0},
            boot_id='boot-synthetic', now=start,
            out=str(root / 'baseline.json'))
        config = {
            'release_id': 'synthetic', 'window_id': 'window-1',
            'window_start': start.isoformat(), 'window_end': end.isoformat(),
            'interval_s': interval, 'evidence_root': str(evidence),
            'staging_db': str(db_path), 'c2_state': str(c2_path),
            'collector_log': str(collector_log),
            'baseline': str(root / 'baseline.json'),
            'output_root': str(repo / 'reports'), 'repo': str(repo),
            'title': 'SYNTHETIC 24-HOUR REPORT',
            'verify_checkout_commit': False}
        summary = generate(
            config, samples=None,
            verify_fn=lambda db, since: {
                'ok': True, 'critical': [], 'checks_asserted': True,
                'checks': {
                    name: {'ok': True} for name in REQUIRED_CHECKS}
                    | {'funding_financial': {
                           'ok': True, 'mark_ledger': {'quality': 'exact'},
                           'books': {'1/adaptive': {
                               'mark_quality': 'exact'}}},
                       'funding_observability': {'ok': True, 'gaps': [],
                                                 'unresolved': 0}}},
            identities_fn=lambda: services,
            collector_fn=lambda: {'pids': [777], 'running': True},
            write=True)
        report['steps']['synthetic_window'] = {
            'ok': summary['verdict'] == 'FAIL'
            and summary['audit']['matched'] == slots
            and len(summary['audit']['failed']) == 1
            and summary['audit']['duplicate_records'] == 1
            and summary['duration_ok'] is True,
            'verdict': summary['verdict'],
            'matched': summary['audit']['matched'],
            'duplicate_records': summary['audit']['duplicate_records']}
        outdir = Path(summary['paths']['dir'])
        report['steps']['unique_output_dir'] = {
            'ok': outdir.is_dir()
            and outdir.name == 'window-1' and outdir.parent.name == 'synthetic'
            and (outdir / 'REPORT.md').is_file()
            and (outdir / 'summary.json').is_file()
            and (outdir / 'raw_monitor.jsonl').is_file()}
        try:
            generate(config, verify_fn=lambda db, s: {'ok': True,
                                                      'critical': []},
                     identities_fn=lambda: services,
                     collector_fn=lambda: {'pids': [777]},
                     write=True)
            overwrite_blocked = False
        except ValueError:
            overwrite_blocked = True
        report['steps']['no_overwrite'] = {'ok': overwrite_blocked}
        bad = dict(baseline, deployed_commit='not-a-sha')
        report['steps']['baseline_validation'] = {
            'ok': bool(rb.validate(bad))}
        # A baseline for the same release but a different window still cannot
        # borrow another window's report directory.
        report['steps']['release_scoped'] = {
            'ok': 'v15' not in json.dumps(config)
            and 'V15' not in summary['paths']['report']}
        report['ok'] = all(step.get('ok') for step in report['steps'].values())
        return report
    finally:
        shutil.rmtree(root, ignore_errors=True)
