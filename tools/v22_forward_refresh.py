#!/usr/bin/env python3
"""V22 P0-8 read-only forward monitoring refresh.

Refreshes, without touching any paper book state or service:

1. `research/external_tech/evidence/v22/forward_paper_snapshot.json` from the
   four mainnet paper book directories (read-only);
2. `research/external_tech/evidence/v19/forward_status.json/.md` via the
   existing read-only `tools/v19_forward_monitor.py`;
3. optionally (`--replay`) the 1m replay, exact parity and funding
   reconciliation audits against the cached public market data, or
   (`--download --replay`) downloads fresh public Binance/Gate data first;
4. a compact refresh status JSON/Markdown under evidence/v22/.

Usage:
    python tools/v22_forward_refresh.py                 # snapshot + status
    python tools/v22_forward_refresh.py --replay        # + replay/parity/audit
    python tools/v22_forward_refresh.py --download --replay
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / 'research/external_tech/evidence/v22'
SNAP_PATH = EVID / 'forward_paper_snapshot.json'
V19_JSON = ROOT / 'research/external_tech/evidence/v19/forward_status.json'
V19_MD = ROOT / 'research/external_tech/evidence/v19/forward_status.md'
STATUS_JSON = EVID / 'forward_refresh_status.json'
STATUS_MD = EVID / 'forward_refresh_status.md'

BOOK_DIRS = {
    'c2_original': '/home/ubuntu/c2-paper',
    'c2_ft': '/home/ubuntu/c2-ft-paper',
    'c2_short': '/home/ubuntu/c2-short-paper',
    'vol_funding': '/home/ubuntu/vol-fund-paper',
}


def _read_json(path, default=None):
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text())
    except Exception:                              # noqa: BLE001
        return default


def _read_events(d):
    p = Path(d) / 'events.jsonl'
    out = []
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def build_snapshot(book_dirs=None):
    """Read-only snapshot of the four mainnet paper books (same schema)."""
    book_dirs = book_dirs or BOOK_DIRS
    snap = {}
    missing = []
    for book, d in book_dirs.items():
        dp = Path(d)
        state = _read_json(dp / 'state.json')
        if state is None:
            missing.append({'book': book, 'dir': d})
            continue
        health = _read_json(dp / 'health.json', {})
        processed = state.get('processed')
        snap[book] = {
            'health': health,
            'state': {k: v for k, v in state.items()
                      if k not in ('equity_history', 'processed')},
            'closed': state.get('closed', []),
            'equity_history': state.get('equity_history', []),
            'events': _read_events(dp),
            'processed_type': type(processed).__name__,
            'processed_len': len(processed) if processed is not None else 0,
        }
    return snap, missing


def _run(cmd, timeout=600):
    t0 = datetime.now(timezone.utc)
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                          timeout=timeout)
    return {
        'cmd': ' '.join(str(x) for x in cmd),
        'returncode': proc.returncode,
        'seconds': round((datetime.now(timezone.utc) - t0).total_seconds(), 2),
        'stdout_tail': proc.stdout[-1500:],
        'stderr_tail': proc.stderr[-1500:],
    }


def refresh(book_dirs=None, replay=False, download=False, run_monitor=True,
            python=None):
    python = python or sys.executable
    now = datetime.now(timezone.utc)
    snap, missing = build_snapshot(book_dirs)
    if missing:
        raise SystemExit(f'cannot read paper book state: {missing}')
    SNAP_PATH.write_text(json.dumps(snap, indent=2, default=str) + '\n')

    commands = []
    if run_monitor:
        commands.append(_run([python, 'tools/v19_forward_monitor.py',
                              '--json', str(V19_JSON), '--md', str(V19_MD)],
                             timeout=120))
    if download:
        commands.append(_run([python, 'tools/v22_download_market_data.py'],
                             timeout=1800))
    if replay:
        for script in ('tools/v22_replay_forward_trades.py',
                       'tools/v22_parity_analysis.py',
                       'tools/v22_data_quality_audit.py'):
            commands.append(_run([python, script], timeout=900))
        commands.append(_run([python, 'tools/v22_staging_books_audit.py'],
                             timeout=120))
    failed = [c for c in commands if c['returncode'] != 0]

    # Coverage summary vs committed evidence
    parity = _read_json(EVID / 'forward_parity_v22.json', {})
    replay_doc = _read_json(EVID / 'forward_trade_replay.json', {})
    replay_ids = {t.get('id') for t in (replay_doc.get('trades') or [])}
    parity_ids = set()
    for book, rows in (parity.get('c2') or {}).items():
        if isinstance(rows, list):
            parity_ids |= {r.get('id') for r in rows}
    for r in (parity.get('vol') or []):
        parity_ids.add(r.get('id'))

    books = {}
    for book, obj in snap.items():
        closed = obj['closed']
        h = obj['health'] or {}
        st = obj['state'] or {}
        books[book] = {
            'health_status': h.get('status'),
            'health_updated': h.get('updated'),
            'equity': st.get('equity'),
            'cash': st.get('cash'),
            'cycles': st.get('cycles'),
            'closed_trades': len(closed),
            'open_positions': len(st.get('positions') or []),
            'funding_unresolved': h.get('funding_unresolved'),
            'max_drawdown_pct': st.get('max_dd_pct'),
            'closed_with_parity_evidence': sum(
                1 for t in closed if t.get('id') in parity_ids),
            'closed_with_replay_evidence': sum(
                1 for t in closed if t.get('id') in replay_ids),
            'closed_ids_missing_parity': [
                t.get('id') for t in closed if t.get('id') not in parity_ids],
            'closed_ids_missing_replay': [
                t.get('id') for t in closed if t.get('id') not in replay_ids],
        }

    out = {
        'generated_utc': now.isoformat(),
        'read_only': True,
        'source': 'mainnet paper state/health/events read-only; staging DB read-only',
        'snapshot_path': str(SNAP_PATH.relative_to(ROOT)),
        'snapshot_sha256': __import__('hashlib').sha256(
            SNAP_PATH.read_bytes()).hexdigest(),
        'books': books,
        'commands': commands,
        'failed_commands': [c['cmd'] for c in failed],
        'ok': not failed,
    }
    STATUS_JSON.write_text(json.dumps(out, indent=2, default=str) + '\n')
    lines = [
        '# V22 Forward Refresh Status (P0-8)', '',
        f"Generated: {out['generated_utc']}", '',
        f"- Read-only refresh: {out['read_only']}",
        f"- Commands run: {len(commands)}; failed: {len(failed)}",
        f"- Snapshot: `{out['snapshot_path']}` (sha256 `{out['snapshot_sha256']}`)", '',
        '| Book | Health | Equity | Cycles | Closed | Open | Funding unresolved | Parity covered | Replay covered |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for book, b in books.items():
        lines.append(
            f"| {book} | {b['health_status']} | {b['equity']} | {b['cycles']} | "
            f"{b['closed_trades']} | {b['open_positions']} | "
            f"{b['funding_unresolved']} | "
            f"{b['closed_with_parity_evidence']}/{b['closed_trades']} | "
            f"{b['closed_with_replay_evidence']}/{b['closed_trades']} |")
    lines += ['', 'New closed trades without refreshed parity/replay evidence are',
              'flagged for the next refresh; no book is promoted and the',
              '100-closed-trade qualification floor is unchanged.']
    if commands:
        lines += ['', '## Commands', '']
        for c in commands:
            lines.append(f"- `{c['cmd']}` rc={c['returncode']} "
                         f"({c['seconds']}s)")
    STATUS_MD.write_text('\n'.join(lines) + '\n')
    print(json.dumps({'ok': out['ok'], 'books': {
        k: {'closed': v['closed_trades'], 'open': v['open_positions'],
            'equity': v['equity'],
            'missing_parity': len(v['closed_ids_missing_parity']),
            'missing_replay': len(v['closed_ids_missing_replay'])}
        for k, v in books.items()}, 'commands': len(commands),
        'failed': out['failed_commands']}, indent=2))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--replay', action='store_true',
                    help='rerun 1m replay, parity, funding audit, staging audit')
    ap.add_argument('--download', action='store_true',
                    help='download fresh public market data before replay')
    ap.add_argument('--no-monitor', action='store_true',
                    help='skip v19_forward_monitor refresh')
    ap.add_argument('--python', default=sys.executable)
    args = ap.parse_args(argv)
    out = refresh(replay=args.replay, download=args.download,
                  run_monitor=not args.no_monitor, python=args.python)
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
