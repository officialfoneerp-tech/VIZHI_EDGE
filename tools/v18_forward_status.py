#!/usr/bin/env python3
"""V18 forward paper-book status snapshot (read-only).

Reads the three isolated C2 books (original, funding tailwind, short-only), the
staging dashboard paper books and the C2 service state without modifying
anything, and writes a status JSON + markdown table for
FORWARD_PAPER_TRADING_STATUS.md.

    .venv/bin/python tools/v18_forward_status.py \
        --json research/external_tech/evidence/v18/forward_status.json \
        --md research/external_tech/evidence/v18/forward_status.md
"""
import argparse
import json
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path('/home/ubuntu/edge-v18')
BOOKS = {
    'c2_original': ('/home/ubuntu/c2-paper', 'vizhi-c2-paper', 'original'),
    'c2_funding_tailwind': ('/home/ubuntu/c2-ft-paper', 'vizhi-c2-ft-paper',
                            'funding_tailwind'),
    'c2_short_only': ('/home/ubuntu/c2-short-paper', 'vizhi-c2-short-paper',
                      'funding_short_only'),
}
DB = '/home/ubuntu/edge-staging/data/staging.db'


def _sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True,
                          text=True).stdout.strip()


def _book(name, path, unit, variant):
    d = Path(path)
    out = {'dir': path, 'unit': unit, 'variant': variant,
           'active': _sh(f'systemctl is-active {unit}') == 'active',
           'enabled': _sh(f'systemctl is-enabled {unit}') == 'enabled'}
    if not (d / 'state.json').exists():
        out['missing'] = True
        return out
    s = json.loads((d / 'state.json').read_text())
    h = json.loads((d / 'health.json').read_text()) if (d / 'health.json').exists() else {}
    closed = s.get('closed', [])
    complete = [t for t in closed if t.get('funding_complete', True)]
    pnl = [float(t['net_pnl']) for t in complete]
    wins = [x for x in pnl if x > 0]
    losses = [-x for x in pnl if x < 0]
    events = []
    if (d / 'events.jsonl').exists():
        for line in (d / 'events.jsonl').read_text().splitlines():
            if line.strip():
                try:
                    events.append(json.loads(line))
                except ValueError:
                    pass
    filtered = [e for e in events if e.get('kind') == 'filtered']
    out.update({
        'created': s.get('created'), 'start_equity': s.get('start_equity'),
        'equity': s.get('equity'), 'cash': s.get('cash'),
        'return_pct': round((float(s.get('equity', 1000)) / 1000 - 1) * 100, 3),
        'max_drawdown_pct': s.get('max_dd_pct'),
        'cycles': s.get('cycles'), 'open_positions': len(s.get('positions', [])),
        'open': [{'pair': p['pair'], 'side': p['side'],
                  'entry': p['entry']} for p in s.get('positions', [])],
        'closed_trades': len(closed), 'complete_trades': len(complete),
        'funding_unresolved': h.get('funding_unresolved'),
        'win_rate_pct': round(len(wins) / len(pnl) * 100, 1) if pnl else None,
        'net_pnl': round(sum(pnl), 2) if pnl else 0.0,
        'profit_factor': round(sum(wins) / sum(losses), 3) if losses and sum(losses) > 0 else None,
        'filtered_signals': len(filtered),
        'filtered_reasons': [f.get('reason') for f in filtered[-5:]],
        'health_status': h.get('status'), 'last_update': h.get('updated'),
        'rule': s.get('rule'),
    })
    return out


def _staging_books():
    try:
        con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
        books = {}
        for r in con.execute(
                "SELECT user_id, strategy, COUNT(*) n, MIN(entry_time) first_entry "
                "FROM trades WHERE is_paper=1 AND status='OPEN' GROUP BY 1,2"):
            books[f"{r['user_id']}/{r['strategy']}"] = {
                'open': r['n'], 'first_entry': r['first_entry']}
        closed = {}
        for r in con.execute(
                "SELECT user_id, strategy, COUNT(*) n, ROUND(SUM(pnl),4) pnl "
                "FROM trades WHERE is_paper=1 AND status!='OPEN' GROUP BY 1,2"):
            closed[f"{r['user_id']}/{r['strategy']}"] = {
                'closed': r['n'], 'realised_pnl': r['pnl']}
        hb = con.execute("SELECT value FROM bot_state WHERE key='last_heartbeat'"
                         ).fetchone()
        con.close()
        return {'open': books, 'closed': closed,
                'heartbeat': hb['value'] if hb else None}
    except Exception as exc:                          # noqa: BLE001
        return {'error': f'{type(exc).__name__}: {str(exc)[:120]}'}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    ap.add_argument('--md', required=True)
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    out = {'generated_utc': now.isoformat(),
           'c2_books': {name: _book(name, *spec) for name, unit_variant in BOOKS.items()
                        for spec in [unit_variant]},
           'staging_paper_books': _staging_books(),
           'services': {u: _sh(f'systemctl is-active {u}') for u in (
               'vizhi-staging-engine', 'vizhi-staging-web', 'vizhi-c2-paper',
               'vizhi-c2-ft-paper', 'vizhi-c2-short-paper',
               'vizhi-stability-monitor', 'vizhi-collector')}}
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    lines = ['### Forward paper books (snapshot ' + now.strftime('%Y-%m-%d %H:%MZ') + ')',
             '',
             '| Book | Unit | Rule variant | Active | Start | Equity | Return % | Open | Closed | PF | Filtered signals | Cycles |',
             '|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name, b in out['c2_books'].items():
        lines.append('| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |'.format(
            name, b.get('unit'), b.get('variant'), 'yes' if b.get('active') else 'NO',
            b.get('start_equity'), b.get('equity'), b.get('return_pct'),
            b.get('open_positions'), b.get('closed_trades'),
            b.get('profit_factor'), b.get('filtered_signals'), b.get('cycles')))
    lines += ['', 'Staging paper books: ' +
              json.dumps(out['staging_paper_books'], default=str), '']
    Path(args.md).write_text('\n'.join(lines) + '\n')
    print('\n'.join(lines[:6]))
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())
