#!/usr/bin/env python3
"""V19 read-only monitor for every paper book (isolated JSON + staging DB).

Tracks accepted and rejected signals, open positions, closed trades, realised
and unrealised/open funding P&L, cycles/health and systemd state. Writes only
the requested JSON/Markdown evidence files. No service or state is modified.

    /usr/bin/python3 tools/v19_forward_monitor.py \
      --json research/external_tech/evidence/v19/forward_status.json \
      --md research/external_tech/evidence/v19/forward_status.md
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = '/home/ubuntu/edge-staging/data/staging.db'
BOOKS = {
    'c2_original': {
        'dir': '/home/ubuntu/c2-paper', 'unit': 'vizhi-c2-paper',
        'variant': 'original',
        'rule': 'C2 trend_pullback frozen (EMA20 pullback, 1.5 ATR stop, 3R/30 bars)'},
    'c2_funding_tailwind': {
        'dir': '/home/ubuntu/c2-ft-paper', 'unit': 'vizhi-c2-ft-paper',
        'variant': 'funding_tailwind',
        'rule': 'C2 frozen + funding tailwind (carry>=+0.00005 at entry)'},
    'c2_short_only': {
        'dir': '/home/ubuntu/c2-short-paper', 'unit': 'vizhi-c2-short-paper',
        'variant': 'funding_short_only',
        'rule': 'C2 frozen + SHORT-only funding tailwind (carry>=+0.00005)'},
    'vol_funding_tailwind': {
        'dir': '/home/ubuntu/vol-fund-paper', 'unit': 'vizhi-vol-fund-paper',
        'variant': 'vol_funding',
        'rule': ('Volatility Expansion 4H + funding tailwind (ATR rank cross 0.70, '
                 'EMA200, carry>=+0.00005, 1.5 ATR stop, 3R, 20 bars, 0.5% risk)')},
}
SERVICES = ['vizhi-staging-engine', 'vizhi-staging-web', 'vizhi-c2-paper',
            'vizhi-c2-ft-paper', 'vizhi-c2-short-paper',
            'vizhi-vol-fund-paper', 'vizhi-stability-monitor',
            'vizhi-collector', 'vizhi-v16-1-report.timer']


def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True,
                          text=True).stdout.strip()


def _read_events(path):
    p = Path(path) / 'events.jsonl'
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def json_book(name, spec):
    d = Path(spec['dir'])
    out = {'name': name, 'dir': str(d), 'unit': spec['unit'],
           'variant': spec['variant'],
           'active': sh(f'systemctl is-active {spec["unit"]}') == 'active',
           'enabled': sh(f'systemctl is-enabled {spec["unit"]}') == 'enabled',
           'present': (d / 'state.json').exists()}
    if not out['present']:
        out.update({'status': 'not_started', 'open_positions': 0,
                    'closed_trades': 0, 'accepted_signals': 0,
                    'rejected_signals': 0, 'equity': None,
                    'realised_pnl': 0.0, 'unrealised_pnl': 0.0,
                    'open_funding_accrued': 0.0})
        return out
    s = json.loads((d / 'state.json').read_text())
    h = json.loads((d / 'health.json').read_text()) if (d / 'health.json').exists() else {}
    mode = oct(os.stat(d / 'state.json').st_mode & 0o777)
    ev = _read_events(d)
    kinds = Counter(e.get('kind') for e in ev)
    filtered = [e for e in ev if e.get('kind') == 'filtered']
    missed = [e for e in ev if e.get('kind') == 'missed']
    opened = [e for e in ev if e.get('kind') == 'open']
    closed = s.get('closed', [])
    complete = [t for t in closed if t.get('funding_complete', True)]
    pnl = [float(t.get('net_pnl', 0.0)) for t in complete]
    wins = [x for x in pnl if x > 0]
    losses = [-x for x in pnl if x < 0]
    start = float(s.get('start_equity', 1000.0))
    equity = float(s.get('equity', start))
    cash = float(s.get('cash', start))
    open_pos = s.get('positions', [])
    open_funding = sum(float(p.get('funding', 0.0)) for p in open_pos)
    realised = sum(pnl)
    unrealised = equity - cash
    out.update({
        'status': 'running' if out['active'] else 'stopped',
        'created': s.get('created'), 'rule': s.get('rule', spec['rule']),
        'start_equity': start, 'equity': round(equity, 4),
        'cash': round(cash, 4),
        'return_pct': round((equity / start - 1) * 100, 4) if start else None,
        'max_drawdown_pct': s.get('max_dd_pct'),
        'cycles': s.get('cycles'),
        'last_bar': max((s.get('last_bar') or {}).values(), default=None),
        'health_status': h.get('status'), 'health_updated': h.get('updated'),
        'health_error': h.get('error'), 'state_mode': mode,
        'open_positions': len(open_pos),
        'open': [{'pair': p.get('pair'), 'side': p.get('side'),
                  'entry': p.get('entry'), 'stop': p.get('stop'),
                  'target': p.get('target'), 'qty': p.get('qty'),
                  'notional': p.get('notional'),
                  'risk_dollars': p.get('risk_dollars'),
                  'entry_bar': p.get('entry_bar'),
                  'funding': round(float(p.get('funding', 0.0)), 6),
                  'entry_funding_rate': p.get('funding_rate_entry'),
                  'carry_entry': p.get('carry_entry')}
                 for p in open_pos],
        'closed_trades': len(closed), 'complete_trades': len(complete),
        'funding_unresolved': h.get('funding_unresolved',
                                    len(closed) - len(complete)),
        'win_rate_pct': round(len(wins) / len(pnl) * 100, 1) if pnl else None,
        'profit_factor': round(sum(wins) / sum(losses), 3)
        if losses and sum(losses) > 0 else None,
        'realised_pnl': round(realised, 4),
        'unrealised_pnl': round(unrealised, 4),
        'open_funding_accrued': round(open_funding, 4),
        'open_total_mtm_pnl': round(unrealised + open_funding, 4),
        'accepted_signals': len(opened),
        'rejected_signals': len(filtered) + len(missed),
        'signals': {
            'filtered': len(filtered),
            'missed': len(missed),
            'reasons': dict(Counter(
                (e.get('reason') or e.get('kind')) for e in filtered + missed)),
            'last_filtered': filtered[-5:],
            'last_missed': missed[-5:],
        },
        'event_kinds': dict(kinds),
        'closed_recent': closed[-5:],
    })
    return out


def staging_books():
    try:
        con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
        open_rows = [dict(r) for r in con.execute(
            "SELECT id,user_id,strategy,pair,side,amount,entry_price,stop_loss,"
            "take_profit,status,entry_time,exchange,is_paper FROM trades "
            "WHERE is_paper=1 AND status IN ('OPEN','PENDING') ORDER BY id")]
        closed_rows = [dict(r) for r in con.execute(
            "SELECT user_id,strategy,COUNT(*) n,ROUND(SUM(COALESCE(pnl,0)),4) pnl,"
            "SUM(CASE WHEN COALESCE(pnl,0)>0 THEN 1 ELSE 0 END) wins,"
            "ROUND(SUM(COALESCE(fees,0)),4) fees FROM trades "
            "WHERE is_paper=1 AND status='CLOSED' GROUP BY user_id,strategy")]
        sig_rows = [dict(r) for r in con.execute(
            "SELECT user_id,strategy,signal_status,COUNT(*) n FROM signal_events "
            "GROUP BY user_id,strategy,signal_status")]
        reasons = [dict(r) for r in con.execute(
            "SELECT user_id,strategy,rejection_reason,COUNT(*) n FROM signal_events "
            "WHERE signal_status='REJECTED' GROUP BY user_id,strategy,rejection_reason")]
        hb = con.execute("SELECT value FROM bot_state WHERE key='last_heartbeat'"
                         ).fetchone()
        meta = con.execute("SELECT value FROM bot_state WHERE key='pairs_meta'"
                           ).fetchone()
        con.close()
        return {
            'open': open_rows,
            'closed': closed_rows,
            'signal_counts': sig_rows,
            'rejected_reasons': reasons,
            'realised_pnl_total': round(sum(float(x['pnl'] or 0) for x in closed_rows), 4),
            'unrealised_pnl': None,
            'unrealised_reason': 'staging DB stores no live mark; no mark feed is used by this read-only monitor',
            'heartbeat': hb['value'] if hb else None,
            'pairs_meta': json.loads(meta['value']) if meta and meta['value'] else None,
        }
    except Exception as exc:                          # noqa: BLE001
        return {'error': f'{type(exc).__name__}: {str(exc)[:160]}'}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    ap.add_argument('--md', required=True)
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    books = {name: json_book(name, spec) for name, spec in BOOKS.items()}
    out = {
        'tool': 'tools/v19_forward_monitor.py',
        'generated_utc': now.isoformat(),
        'json_books': books,
        'staging_paper_books': staging_books(),
        'services': {u: sh(f'systemctl is-active {u}') for u in SERVICES},
    }
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    lines = [f'### V19 paper books (snapshot {now.strftime("%Y-%m-%d %H:%MZ")})', '',
             '| Book | Unit | Status | Cycles | Equity | Return % | Realised | Unrealised | Open | Closed | PF | Accepted | Rejected |',
             '|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name, b in books.items():
        lines.append(
            f"| {name} | {b['unit']} | {b['status']} | {b.get('cycles') or '—'} | "
            f"{b.get('equity') if b.get('equity') is not None else '—'} | "
            f"{b.get('return_pct') if b.get('return_pct') is not None else '—'} | "
            f"{b.get('realised_pnl', 0.0):+.4f} | {b.get('unrealised_pnl', 0.0):+.4f} | "
            f"{b.get('open_positions', 0)} | {b.get('closed_trades', 0)} | "
            f"{b.get('profit_factor') if b.get('profit_factor') is not None else '—'} | "
            f"{b.get('accepted_signals', 0)} | {b.get('rejected_signals', 0)} |")
    lines += ['', 'Staging paper books (DB read-only): ' +
              json.dumps(out['staging_paper_books'], default=str), '',
              'Services: ' + json.dumps(out['services'], default=str)]
    Path(args.md).write_text('\n'.join(lines) + '\n')
    print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
