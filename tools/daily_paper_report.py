#!/usr/bin/env python3
"""Daily paper-trading performance report (read-only).

Covers every paper book that exists: staging accounts by strategy (Adaptive,
Supply & Demand, Gold/Oil, ...) and the independent C2 engine. Writes Markdown
and JSON; no service is touched and no order is placed.
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database.db_handler import DBHandler  # noqa: E402


def books(db_path):
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute(
            'SELECT user_id, strategy_mode AS strategy FROM user_settings '
            'WHERE paper_mode = 1 '
            'UNION SELECT DISTINCT user_id, strategy FROM trades '
            'WHERE is_paper = 1 '
            'UNION SELECT DISTINCT user_id, strategy FROM paper_funding')]
    except sqlite3.Error:
        return []
    finally:
        con.close()
    seen, out = set(), []
    for r in rows:
        key = (r['user_id'], r['strategy'])
        if key not in seen and r['strategy']:
            seen.add(key)
            out.append(r)
    return out


def closed_pnl(db_path, uid, strategy, since_iso):
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    try:
        row = con.execute(
            'SELECT COUNT(*) n, COALESCE(SUM(pnl),0) pnl FROM trades '
            'WHERE user_id=? AND strategy=? AND is_paper=1 AND status="CLOSED" '
            'AND exit_time >= ?', (uid, strategy, since_iso)).fetchone()
        return {'closed_today': row[0], 'pnl_today': round(float(row[1]), 4)}
    finally:
        con.close()


def report(staging_db, c2_state, now=None, start_equity=1000.0):
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
    dh = DBHandler(f'sqlite:///{staging_db}')
    out = {'generated_utc': now.isoformat(), 'window_hours': 24,
           'books': []}
    try:
        for b in books(staging_db):
            uid, strat = b['user_id'], b['strategy']
            eq = float(dh.paper_momentum_equity(uid, start_equity, strategy=strat,
                                                include_funding=True))
            pnl = closed_pnl(staging_db, uid, strat, since)
            con = sqlite3.connect(f'file:{staging_db}?mode=ro', uri=True)
            try:
                op = con.execute(
                    "SELECT COUNT(*) FROM trades WHERE user_id=? AND strategy=? "
                    "AND is_paper=1 AND status='OPEN'", (uid, strat)).fetchone()[0]
            finally:
                con.close()
            out['books'].append({'source': 'staging', 'user_id': uid,
                                 'strategy': strat, 'equity': round(eq, 4),
                                 'open_positions': op, **pnl})
    finally:
        dh.Session.remove()
    if os.path.exists(c2_state):
        st = json.load(open(c2_state))
        closed = list(st.get('closed') or [])
        gross_win = sum(float(t.get('net_pnl') or 0) for t in closed
                        if float(t.get('net_pnl') or 0) > 0)
        gross_loss = -sum(float(t.get('net_pnl') or 0) for t in closed
                          if float(t.get('net_pnl') or 0) < 0)
        fees = sum(float(t.get('cost') or 0) for t in closed)
        funding = sum(float(t.get('funding') or 0) for t in closed)
        out['books'].append({
            'source': 'c2', 'strategy': 'c2_trend_pullback',
            'equity': st.get('equity'),
            'start_equity': st.get('start_equity'),
            'open_positions': len(st.get('positions') or []),
            'closed_trades': len(closed),
            'win_rate_pct': (round(100 * sum(
                1 for t in closed if float(t.get('net_pnl') or 0) > 0)
                / len(closed), 1) if closed else None),
            'realized_pnl': round(sum(float(t.get('net_pnl') or 0)
                                      for t in closed), 4),
            'fees': round(fees, 4) if closed else None,
            'funding': round(funding, 4) if closed else None,
            'profit_factor': (round(gross_win / gross_loss, 3)
                              if gross_loss > 0 else None),
            'unrealized': round(float(st.get('equity') or 0)
                                - float(st.get('cash') or 0), 4),
            'cash': st.get('cash'),
            'max_dd_pct': st.get('max_dd_pct'),
            'note': None if closed else
                    'no closed C2 trades yet: fees/funding not realized'})
    return out


def markdown(rep):
    lines = [f"# Paper trading report — {rep['generated_utc'][:10]}",
             '', f"Window: last {rep['window_hours']}h", '',
             '| Source | Account | Strategy | Equity | Open | Closed | Win % | Realised | Fees | Funding |',
             '|---|---|---|---|---|---|---|---|---|---|']
    for b in rep['books']:
        closed = b.get('closed_today', b.get('closed_trades', '-'))
        pnl = b.get('pnl_today', b.get('realized_pnl', '-'))
        lines.append(
            f"| {b['source']} | {b.get('user_id', '-')} | {b['strategy']} | "
            f"{b.get('equity')} | {b.get('open_positions')} | {closed} | "
            f"{b.get('win_rate_pct', '-')} | {pnl} | {b.get('fees', '-')} | "
            f"{b.get('funding', '-')} |")
    lines += ['', 'Paper only. No real-money orders.']
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--staging-db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--c2-state', default='/home/ubuntu/c2-paper/state.json')
    ap.add_argument('--start-equity', type=float, default=1000.0)
    ap.add_argument('--outdir', default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'research/external_tech/evidence/reports'))
    args = ap.parse_args()
    if not args.staging_db:
        ap.error('set STAGING_DB or --staging-db')
    rep = report(args.staging_db, args.c2_state,
                  start_equity=args.start_equity)
    os.makedirs(args.outdir, exist_ok=True)
    day = rep['generated_utc'][:10]
    with open(os.path.join(args.outdir, f'paper_report_{day}.json'), 'w') as fh:
        json.dump(rep, fh, indent=2)
    md = markdown(rep)
    with open(os.path.join(args.outdir, f'paper_report_{day}.md'), 'w') as fh:
        fh.write(md)
    print(md)


if __name__ == '__main__':
    main()
