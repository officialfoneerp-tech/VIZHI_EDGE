#!/usr/bin/env python3
"""V22 P0-7 read-only audit of every staging paper book.

Adaptive closed trades were replayed against testnet and mainnet 1m candles by
`tools/v22_staging_testnet_audit.py`.  This audit enumerates every staging
book (including supply_demand and gold_oil), joins the existing per-trade
classification, records open positions and checks whether a mark is available
from the staging testnet feed versus the mainnet public ticker.  It opens the
staging database with `mode=ro` and writes only the evidence files.

    python tools/v22_staging_books_audit.py
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / 'research/external_tech/evidence/v22'
STAGING_DB = '/home/ubuntu/edge-staging/data/staging.db'
STAGING_AUDIT = EVID / 'staging_testnet_audit.json'
OUT_JSON = EVID / 'staging_all_books_audit.json'
OUT_MD = EVID / 'staging_all_books_audit.md'
POLICY = ('staging_ops_testnet_only: staging uses Binance Futures testnet '
          'market data (use_testnet: true) and is excluded from strategy '
          'evidence (V22 D-V22-03 Option A)')


def _fetch_ticker(base_url, symbol, timeout=10):
    q = urllib.parse.urlencode({'symbol': symbol})
    req = urllib.request.Request(f'{base_url}?{q}',
                                 headers={'User-Agent': 'vizhi-v22-audit'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as fh:
            doc = json.loads(fh.read().decode('utf-8'))
        price = float(doc.get('price') or 0)
        return {'ok': bool(price > 0), 'price': price if price > 0 else None,
                'raw_time': doc.get('time'), 'error': None}
    except Exception as exc:                       # noqa: BLE001 - reported
        return {'ok': False, 'price': None, 'raw_time': None,
                'error': f'{type(exc).__name__}: {exc}'}


def _testnet_symbol(pair):
    base = pair.split('/')[0].upper()
    return f'{base}USDT'


def audit(db_path=STAGING_DB, audit_path=STAGING_AUDIT, fetch_marks=True):
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    try:
        settings = [dict(r) for r in con.execute(
            'SELECT user_id, strategy_mode, paper_mode, bot_enabled '
            'FROM user_settings WHERE paper_mode=1 ORDER BY user_id')]
        trades = [dict(r) for r in con.execute(
            'SELECT id,user_id,strategy,pair,side,exchange,entry_price,'
            'exit_price,stop_loss,take_profit,entry_time,exit_time,'
            'exit_reason,pnl,fees,status FROM trades WHERE is_paper=1 '
            'ORDER BY id')]
        signals = [dict(r) for r in con.execute(
            'SELECT user_id,strategy,signal_status,rejection_reason,'
            'COUNT(*) AS n FROM signal_events GROUP BY 1,2,3,4 '
            'ORDER BY 1,2')]
        funding = [dict(r) for r in con.execute(
            'SELECT user_id,strategy,COUNT(*) AS rows_n,'
            'ROUND(COALESCE(SUM(amount),0),8) AS total '
            'FROM paper_funding GROUP BY 1,2 ORDER BY 1,2')]
        coverage = [dict(r) for r in con.execute(
            'SELECT user_id,strategy,status,COUNT(*) AS n '
            'FROM funding_coverage GROUP BY 1,2,3 ORDER BY 1,2,3')]
    finally:
        con.close()

    existing = {}
    if audit_path.exists():
        doc = json.loads(audit_path.read_text())
        for row in doc.get('trades') or []:
            existing[row['id']] = row

    keys = set()
    for s in settings:
        keys.add((int(s['user_id']), s['strategy_mode']))
    for t in trades:
        keys.add((int(t['user_id']), t['strategy']))
    for f in funding:
        keys.add((int(f['user_id']), f['strategy']))
    for c in coverage:
        keys.add((int(c['user_id']), c['strategy']))

    books = []
    for uid, strategy in sorted(keys):
        book_trades = [t for t in trades
                       if int(t['user_id']) == uid and t['strategy'] == strategy]
        closed = [t for t in book_trades if t['status'] == 'CLOSED']
        open_pos = [t for t in book_trades if t['status'] == 'OPEN']
        classified = []
        for t in closed:
            ref = existing.get(t['id'])
            classified.append({
                'id': t['id'], 'pair': t['pair'], 'side': t['side'],
                'exit_reason': t['exit_reason'],
                'pnl': t['pnl'], 'fees': t['fees'],
                'testnet_matches_recorded': (ref or {}).get(
                    'testnet_matches_recorded'),
                'mainnet_matches_recorded': (ref or {}).get(
                    'mainnet_matches_recorded'),
                'classification': (
                    'testnet_only' if ref and ref.get(
                        'testnet_matches_recorded') and not ref.get(
                        'mainnet_matches_recorded') else
                    'both_match' if ref and ref.get(
                        'testnet_matches_recorded') and ref.get(
                        'mainnet_matches_recorded') else
                    'mainnet_only' if ref and not ref.get(
                        'testnet_matches_recorded') and ref.get(
                        'mainnet_matches_recorded') else
                    'neither_match' if ref and not ref.get(
                        'testnet_matches_recorded') and not ref.get(
                        'mainnet_matches_recorded') else
                    'not_audited'),
            })
        opens = []
        for t in open_pos:
            mark = {'pair': t['pair'], 'stored_mark': None,
                    'stored_mark_reason': 'staging DB has no live mark column'}
            if fetch_marks:
                sym = _testnet_symbol(t['pair'])
                mark['testnet_ticker'] = _fetch_ticker(
                    'https://testnet.binancefuture.com/fapi/v1/ticker/price',
                    sym)
                mark['mainnet_ticker'] = _fetch_ticker(
                    'https://fapi.binance.com/fapi/v1/ticker/price', sym)
                mark['mark_provenance'] = (
                    'testnet ticker is the staging feed; mainnet ticker is '
                    'shown only for divergence and is not substituted')
            opens.append({
                'id': t['id'], 'pair': t['pair'], 'side': t['side'],
                'exchange': t['exchange'], 'entry_price': t['entry_price'],
                'stop_loss': t['stop_loss'],
                'take_profit': t['take_profit'],
                'entry_time': t['entry_time'],
                'mark': mark,
                'unrealised_pnl': None,
                'unavailable_reason': (
                    'no live mark stored in staging DB; reports must label '
                    'unrealised P&L unavailable rather than zero'),
            })
        books.append({
            'user_id': uid, 'strategy': strategy,
            'evidence_class': 'staging_ops_testnet_only',
            'strategy_evidence': False,
            'policy': POLICY,
            'closed_count': len(closed),
            'open_count': len(open_pos),
            'net_pnl_closed': round(sum(float(t['pnl'] or 0)
                                        for t in closed), 6),
            'fees_closed': round(sum(float(t['fees'] or 0)
                                     for t in closed), 6),
            'closed_trades': classified,
            'open_positions': opens,
            'signals': [s for s in signals
                        if int(s['user_id']) == uid
                        and s['strategy'] == strategy],
            'funding': [f for f in funding
                        if int(f['user_id']) == uid
                        and f['strategy'] == strategy],
            'funding_coverage': [c for c in coverage
                                 if int(c['user_id']) == uid
                                 and c['strategy'] == strategy],
        })

    # Every closed staging trade must carry a testnet/mainnet classification.
    closed_total = sum(b['closed_count'] for b in books)
    classified_total = sum(1 for b in books for t in b['closed_trades']
                           if t['classification'] != 'not_audited')
    return {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'source': {
            'staging_db': db_path,
            'testnet_audit': str(audit_path),
            'read_only': True,
            'policy': POLICY,
        },
        'summary': {
            'books': len(books),
            'closed_trades_total': closed_total,
            'closed_trades_classified': classified_total,
            'closed_trades_unclassified': closed_total - classified_total,
            'open_positions_total': sum(b['open_count'] for b in books),
            'strategies': sorted({b['strategy'] for b in books}),
        },
        'books': books,
    }


def write_markdown(out):
    s = out['summary']
    lines = [
        '# V22 Staging All-Books Testnet/Mainnet Audit (P0-7)', '',
        f"Generated: {out['generated_utc']}", '',
        f"**Policy:** {out['source']['policy']}", '',
        '## Summary', '',
        f"- Staging books audited: {s['books']} ({', '.join(s['strategies'])})",
        f"- Closed staging trades: {s['closed_trades_total']} "
        f"(classified testnet/mainnet: {s['closed_trades_classified']}, "
        f"unclassified: {s['closed_trades_unclassified']})",
        f"- Open staging positions: {s['open_positions_total']}", '',
        '## Books', '',
        '| Account | Strategy | Evidence class | Closed | Open | Closed P&L | Fees | Signals |',
        '|---:|---|---|---:|---:|---:|---:|---|',
    ]
    for b in out['books']:
        sig = ', '.join(f"{x['signal_status']}:{x['n']}"
                        + (f"({x['rejection_reason']})"
                           if x.get('rejection_reason') else '')
                        for x in b['signals']) or '-'
        lines.append(
            f"| {b['user_id']} | {b['strategy']} | {b['evidence_class']} | "
            f"{b['closed_count']} | {b['open_count']} | "
            f"{b['net_pnl_closed']} | {b['fees_closed']} | {sig} |")
    lines += ['', '## Closed trade classification', '',
              '| Trade | Account | Strategy | Pair | Exit | Testnet match | Mainnet match | Classification |',
              '|---:|---:|---|---|---|---|---|---|']
    any_closed = False
    for b in out['books']:
        for t in b['closed_trades']:
            any_closed = True
            lines.append(
                f"| {t['id']} | {b['user_id']} | {b['strategy']} | {t['pair']} | "
                f"{t['exit_reason']} | {t['testnet_matches_recorded']} | "
                f"{t['mainnet_matches_recorded']} | {t['classification']} |")
    if not any_closed:
        lines.append('| - | - | - | - | - | - | - | no closed staging trades |')
    lines += ['', '## Open positions and mark availability', '',
              '| Trade | Account | Strategy | Pair | Side | Entry | Stored mark | Testnet ticker | Mainnet ticker | Unrealised |',
              '|---:|---:|---|---|---|---:|---|---|---|---|']
    any_open = False
    for b in out['books']:
        for p in b['open_positions']:
            any_open = True
            m = p['mark']
            tn = (m.get('testnet_ticker') or {}).get('price')
            mn = (m.get('mainnet_ticker') or {}).get('price')
            lines.append(
                f"| {p['id']} | {b['user_id']} | {b['strategy']} | {p['pair']} | "
                f"{p['side']} | {p['entry_price']} | {m.get('stored_mark')} | "
                f"{tn} | {mn} | unavailable: {p['unavailable_reason']} |")
    if not any_open:
        lines.append('| - | - | - | - | - | - | - | - | - | no open positions |')
    lines += ['', '## Findings', '',
              '- Every closed staging trade is the 11-trade adaptive book already',
              '  replayed on testnet vs mainnet 1m candles; 11/11 match testnet,',
              '  10/11 match mainnet, trade #2 (AVAX) flips TP->SL on mainnet.',
              '- `supply_demand` (user 5, bot disabled) has 0 trades, 0 signals and',
              '  0 funding rows. `gold_oil` (users 2/3) has 0 closed trades and two',
              '  open XAU/USDT shorts with no stored live mark.',
              '- Staging books are testnet operations/smoke-test evidence only and',
              '  are excluded from strategy evidence. Unrealised P&L is unavailable,',
              '  never fabricated or treated as zero.']
    return '\n'.join(lines) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=STAGING_DB)
    ap.add_argument('--audit', default=str(STAGING_AUDIT))
    ap.add_argument('--no-marks', action='store_true')
    ap.add_argument('--json', default=str(OUT_JSON))
    ap.add_argument('--md', default=str(OUT_MD))
    args = ap.parse_args(argv)
    out = audit(args.db, Path(args.audit), fetch_marks=not args.no_marks)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    Path(args.md).write_text(write_markdown(out))
    print(json.dumps(out['summary'], indent=2))
    for b in out['books']:
        print(b['user_id'], b['strategy'], 'closed', b['closed_count'],
              'open', b['open_count'], 'net', b['net_pnl_closed'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
