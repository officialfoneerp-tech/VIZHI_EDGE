#!/usr/bin/env python3
"""V22 P1-7 observability and drift checks (read-only).

Checks without changing any strategy, state or service:

* frozen-book health and funding-unresolved status;
* parity coverage and drift for every closed mainnet paper trade (indicator,
  signal, ATR distance, funding gate, exit reason/time) against the committed
  parity evidence;
* execution 1m replay coverage and error/ambiguous/gap-through summary;
* dataset coverage for every traded pair from the committed manifest;
* staging feed label (`use_testnet`) and staging open-position mark status;
* service activity.

New closed trades with no parity/replay evidence are raised as non-silent
warnings (drift requires refresh), never silently accepted. Any failed parity
check or missing required dataset coverage is critical and exits non-zero.

    python tools/v22_observability_check.py \
      --json research/external_tech/evidence/v22/observability_check.json \
      --md research/external_tech/evidence/v22/observability_check.md
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / 'research/external_tech/evidence/v22'
SNAP = EVID / 'forward_paper_snapshot.json'
PARITY = EVID / 'forward_parity_v22.json'
REPLAY = EVID / 'forward_trade_replay.json'
MANIFEST = EVID / 'data/dataset_manifest.json'
STAGING_DB = '/home/ubuntu/edge-staging/data/staging.db'
STAGING_CONFIG = Path('/home/ubuntu/edge-staging/config.yaml')
SERVICES = ['vizhi-staging-engine', 'vizhi-staging-web', 'vizhi-c2-paper',
            'vizhi-c2-ft-paper', 'vizhi-c2-short-paper',
            'vizhi-vol-fund-paper', 'vizhi-stability-monitor',
            'vizhi-collector', 'vizhi-v16-1-report.timer']


def _load(path):
    return json.loads(Path(path).read_text()) if Path(path).exists() else {}


def _active(unit):
    return subprocess.run(['systemctl', 'is-active', unit],
                          capture_output=True, text=True).stdout.strip()


def _staging_info():
    out = {'db': STAGING_DB, 'config': str(STAGING_CONFIG)}
    text = STAGING_CONFIG.read_text() if STAGING_CONFIG.exists() else ''
    m = re.search(r'^\s*use_testnet\s*:\s*(true|false)', text, re.M | re.I)
    out['use_testnet'] = (m.group(1).lower() == 'true') if m else None
    out['evidence_class'] = ('staging_ops_testnet_only'
                             if out['use_testnet'] else 'unlabelled_check_config')
    out['strategy_evidence'] = False if out['use_testnet'] else None
    try:
        con = sqlite3.connect(f'file:{STAGING_DB}?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
        rows = [dict(r) for r in con.execute(
            "SELECT id,user_id,strategy,pair,side,entry_price,status "
            "FROM trades WHERE is_paper=1 AND status='OPEN' ORDER BY id")]
        closed = con.execute(
            "SELECT COUNT(*) FROM trades WHERE is_paper=1 AND status='CLOSED'"
        ).fetchone()[0]
        con.close()
        out['open_positions'] = rows
        out['closed_trades'] = int(closed)
        # Staging DB stores no live mark column; reports must label unavailable.
        out['open_marks'] = [{
            'id': r['id'], 'pair': r['pair'], 'strategy': r['strategy'],
            'mark_price': None, 'mark_status': 'unavailable',
            'unavailable_reason': 'staging DB has no live mark column; '
                                  'explicitly unavailable in reports',
        } for r in rows]
        out['mark_status'] = 'unavailable' if rows else 'not_applicable'
    except Exception as exc:                       # noqa: BLE001
        out['error'] = f'{type(exc).__name__}: {exc}'
    return out


def check(snap_path=SNAP, parity_path=PARITY, replay_path=REPLAY,
          manifest_path=MANIFEST):
    snap = _load(snap_path)
    parity = _load(parity_path)
    replay = _load(replay_path)
    manifest = _load(manifest_path)
    critical, warnings, info = [], [], {}

    parity_by_id = {}
    for book, rows in (parity.get('c2') or {}).items():
        if isinstance(rows, list):
            for r in rows:
                parity_by_id[r.get('id')] = (book, r)
    for r in (parity.get('vol') or []):
        parity_by_id[r.get('id')] = ('vol_funding', r)
    replay_by_id = {t.get('id'): t
                    for t in (replay.get('trades') or [])}

    books = {}
    for book, obj in snap.items():
        h = obj.get('health') or {}
        st = obj.get('state') or {}
        closed = obj.get('closed') or []
        missing_parity, missing_replay, drift = [], [], []
        for t in closed:
            tid = t.get('id')
            pr = parity_by_id.get(tid)
            if not pr:
                missing_parity.append(tid)
            else:
                _, row = pr
                bad = []
                if any(v is False for v in (row.get('indicator_match') or {}).values()):
                    bad.append('indicator_mismatch')
                if row.get('signal_side_match') is False:
                    bad.append('signal_side_mismatch')
                if row.get('signal_dist_matches_live_risk0') is False:
                    bad.append('atr_distance_mismatch')
                if row.get('gate_allows_at_entry') is False:
                    bad.append('funding_gate_mismatch')
                sim = row.get('frozen_sim_live_entry') or {}
                if sim and (sim.get('reason_match') is False
                            or sim.get('exit_ms_match') is False):
                    bad.append('exit_drift')
                if bad:
                    drift.append({'id': tid, 'issues': bad})
            rr = replay_by_id.get(tid)
            if not rr:
                missing_replay.append(tid)
            elif rr.get('replay_error'):
                drift.append({'id': tid,
                              'issues': ['replay_error:' + str(rr['replay_error'])]})
        if h.get('status') != 'ok':
            critical.append(f'{book}: health status {h.get("status")!r}')
        if (h.get('funding_unresolved') or 0) > 0:
            critical.append(f"{book}: funding_unresolved={h.get('funding_unresolved')}")
        if drift:
            critical.append(f'{book}: {len(drift)} parity/replay drift item(s)')
        if missing_parity:
            warnings.append(f'{book}: {len(missing_parity)} new closed trade(s) '
                            'without parity evidence (refresh required)')
        if missing_replay:
            warnings.append(f'{book}: {len(missing_replay)} new closed trade(s) '
                            'without 1m replay evidence (refresh required)')
        books[book] = {
            'health_status': h.get('status'),
            'equity': st.get('equity'),
            'closed_trades': len(closed),
            'open_positions': len(st.get('positions') or []),
            'funding_unresolved': h.get('funding_unresolved'),
            'parity_covered': len(closed) - len(missing_parity),
            'replay_covered': len(closed) - len(missing_replay),
            'missing_parity': missing_parity,
            'missing_replay': missing_replay,
            'drift': drift,
        }

    # Filtered funding-headwind events parity (V22 P1-7)
    filtered = {}
    for book, rows in (parity.get('c2_filtered_events') or {}).items():
        bad = [r for r in rows
               if r.get('rate_match') is False or r.get('carry_match') is False
               or r.get('recomputed_allows') is not False]
        filtered[book] = {'events': len(rows), 'drift': len(bad)}
        if bad:
            critical.append(f'{book}: filtered funding event drift ({len(bad)})')

    # Data coverage from manifest vs every traded pair/exit
    max_exit = {}
    for book, obj in snap.items():
        for t in obj.get('closed') or []:
            pair = t.get('pair')
            max_exit[pair] = max(max_exit.get(pair, 0), int(t.get('exit_ms') or 0))
    data = {}
    pairs_manifest = manifest.get('pairs') or {}
    for pair, exit_ms in sorted(max_exit.items()):
        rec = pairs_manifest.get(pair)
        if not rec:
            critical.append(f'data: traded pair missing from manifest: {pair}')
            continue
        b1 = (rec.get('files') or {}).get('binance_1m') or {}
        b4 = (rec.get('files') or {}).get('binance_4h') or {}
        gap = []
        for key, meta in (('binance_1m', b1), ('binance_4h', b4)):
            if not meta:
                gap.append(f'missing_{key}')
                continue
            if meta.get('missing_bars'):
                gap.append(f"{key}_missing_bars={meta['missing_bars']}")
            if meta.get('duplicates'):
                gap.append(f"{key}_duplicates={meta['duplicates']}")
            if meta.get('ohlc_violations'):
                gap.append(f"{key}_ohlc_violations={meta['ohlc_violations']}")
            if (meta.get('last_ms') or 0) < exit_ms:
                gap.append(f'{key}_stale_before_last_exit')
        data[pair] = {'last_1m_ms': b1.get('last_ms'),
                      'last_4h_ms': b4.get('last_ms'),
                      'last_exit_ms': exit_ms, 'gaps': gap}
        if gap:
            critical.append(f'data: {pair}: ' + ', '.join(gap))

    replay_trades = replay.get('trades') or []
    replay_errors = [t.get('id') for t in replay_trades if t.get('replay_error')]
    execution = {
        'trades_replayed': len(replay_trades),
        'errors': len(replay_errors),
        'ambiguous_1m_bars': sum(int(t.get('ambiguous_1m_bars') or 0)
                                 for t in replay_trades),
        'gap_through_stop': sum(1 for t in replay_trades
                                if t.get('gap_through_stop')),
        'mainnet_books_replayed': sum(
            1 for t in replay_trades
            if str(t.get('book', '')).startswith(('c2', 'vol'))),
    }
    if replay_errors:
        critical.append(f'execution replay errors: {len(replay_errors)}')

    staging = _staging_info()
    if staging.get('use_testnet') is True:
        info['staging_label'] = 'staging_ops_testnet_only'
    elif staging.get('use_testnet') is False:
        warnings.append('staging use_testnet is false; verify evidence policy')
    else:
        warnings.append('staging use_testnet could not be read')

    services = {u: _active(u) for u in SERVICES}
    down = [u for u, s in services.items() if s != 'active']
    if down:
        critical.append('services not active: ' + ', '.join(down))

    out = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'read_only': True,
        'ok': not critical,
        'critical': critical,
        'warnings': warnings,
        'books': books,
        'filtered_funding_parity': filtered,
        'data_coverage': data,
        'execution_replay_summary': execution,
        'staging': staging,
        'services': services,
        'info': info,
    }
    return out


def write_markdown(out):
    lines = [
        '# V22 Observability and Drift Check (P1-7)', '',
        f"Generated: {out['generated_utc']}", '',
        f"- **Verdict:** {'PASS' if out['ok'] else 'FAIL'}",
        f"- Critical: {len(out['critical'])}; warnings: {len(out['warnings'])}",
        f"- Staging label: `{(out.get('info') or {}).get('staging_label', '-')}`; "
        f"staging mark status: `{out['staging'].get('mark_status')}`", '',
        '## Frozen books', '',
        '| Book | Health | Equity | Closed | Parity covered | Replay covered | Drift |',
        '|---|---|---:|---:|---:|---:|---:|',
    ]
    for book, b in out['books'].items():
        lines.append(
            f"| {book} | {b['health_status']} | {b['equity']} | "
            f"{b['closed_trades']} | {b['parity_covered']}/{b['closed_trades']} | "
            f"{b['replay_covered']}/{b['closed_trades']} | {len(b['drift'])} |")
    lines += ['', '## Execution replay summary', '',
              f"- Trades replayed: {out['execution_replay_summary']['trades_replayed']}",
              f"- Replay errors: {out['execution_replay_summary']['errors']}",
              f"- Ambiguous 1m bars: {out['execution_replay_summary']['ambiguous_1m_bars']}",
              f"- Gap-through-stop: {out['execution_replay_summary']['gap_through_stop']}",
              '', '## Data coverage', '',
              '| Pair | Last 1m | Last 4h | Last exit | Gaps |',
              '|---|---|---|---|---|']
    for pair, d in out['data_coverage'].items():
        lines.append(f"| {pair} | {d['last_1m_ms']} | {d['last_4h_ms']} | "
                     f"{d['last_exit_ms']} | {', '.join(d['gaps']) or 'none'} |")
    lines += ['', '## Critical', '']
    lines += [f'- {c}' for c in out['critical']] or ['- none']
    lines += ['', '## Warnings', '']
    lines += [f'- {w}' for w in out['warnings']] or ['- none']
    lines += ['', '## Services', '']
    lines += [f'- {u}: {s}' for u, s in out['services'].items()]
    lines += ['', 'Read-only: no strategy, risk, config, paper state or service '
              'was modified. New closed trades without refreshed evidence are '
              'flagged, never silently accepted.']
    return '\n'.join(lines) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=str(EVID / 'observability_check.json'))
    ap.add_argument('--md', default=str(EVID / 'observability_check.md'))
    args = ap.parse_args(argv)
    out = check()
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    Path(args.md).write_text(write_markdown(out))
    print(json.dumps({'ok': out['ok'], 'critical': out['critical'],
                      'warnings': out['warnings'],
                      'books': {k: {'closed': v['closed_trades'],
                                    'parity': v['parity_covered'],
                                    'replay': v['replay_covered']}
                                for k, v in out['books'].items()}}, indent=2))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
