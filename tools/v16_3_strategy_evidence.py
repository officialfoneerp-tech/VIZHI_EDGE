#!/usr/bin/env python3
"""V16.3 — strategy-wise paper-trading evidence (read-only).

Collects, per strategy/book: signals generated and rejected with exact
reasons, trades opened/closed, win rate, realised and mark-to-market P&L,
fees, funding, drawdown, missed-entry diagnostics and market-data freshness.

The staging database is opened read-only; C2 state is read from its file;
current marks come from the public keyless venue ticker and are timestamped.
"""
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DB = '/home/ubuntu/edge-staging/data/staging.db'
C2 = '/home/ubuntu/c2-paper/state.json'
MONITOR = '/home/ubuntu/edge-staging/evidence/v16-3/stability/monitor.jsonl'
WINDOW_START = '2026-12-12T13:54:53.399947+00:00'


def _iso(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value.replace(' ', 'T') + ('Z' if 'T' in value and
                                          not value.endswith('Z') else '')
    return value.isoformat()


def _marks(pairs):
    import ccxt
    ex = ccxt.binanceusdm({'enableRateLimit': True})
    out = {}
    for pair in pairs:
        symbol = pair if ':' in pair else pair + ':USDT'
        try:
            ticker = ex.fetch_ticker(symbol)
            out[pair] = {'mark': ticker.get('last'),
                         'mark_ts': datetime.fromtimestamp(
                             ticker['timestamp'] / 1000,
                             tz=timezone.utc).isoformat()
                         if ticker.get('timestamp') else None}
        except Exception as exc:                 # noqa: BLE001 - reported
            out[pair] = {'error': f'{type(exc).__name__}: {exc}'}
    return out


def _drawdown(points):
    peak = None
    worst = 0.0
    for equity in points:
        peak = equity if peak is None else max(peak, equity)
        if peak and peak > 0:
            worst = max(worst, (peak - equity) / peak * 100.0)
    return round(worst, 3)


def collect(db_path=DB, c2_path=C2, monitor_path=MONITOR,
            window_start=WINDOW_START, now=None):
    now = now or datetime.now(timezone.utc)
    since24 = now - timedelta(hours=24)
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    out = {'generated_utc': now.isoformat(),
           'windows': {'all_time': None,
                       'last_24h': {'start': since24.isoformat(),
                                    'end': now.isoformat()},
                       'v16_3': {'start': window_start,
                                 'end': now.isoformat()}},
           'books': {}, 'signals': {}, 'entry_diagnostics': {},
           'market_data': {}, 'c2': {}, 'missed_opportunities': {}}
    try:
        # ---- per-book trades / funding -----------------------------------
        pairs = [tuple(r) for r in con.execute(
            'SELECT DISTINCT user_id, strategy FROM trades WHERE is_paper=1')]
        open_pairs = sorted({r['pair'] for r in con.execute(
            "SELECT pair FROM trades WHERE is_paper=1 AND status='OPEN'")})
        marks = _marks(open_pairs)
        out['marks'] = marks
        for uid, strategy in pairs:
            closed = [dict(r) for r in con.execute(
                "SELECT id,pair,side,amount,entry_price,exit_price,pnl,fees,"
                "entry_time,exit_time,exit_reason FROM trades "
                "WHERE user_id=? AND strategy=? AND is_paper=1 "
                "AND status='CLOSED' ORDER BY exit_time", (uid, strategy))]
            opened = [dict(r) for r in con.execute(
                "SELECT id,pair,side,amount,entry_price,entry_time FROM trades "
                "WHERE user_id=? AND strategy=? AND is_paper=1 "
                "AND status='OPEN' ORDER BY entry_time", (uid, strategy))]
            funding = con.execute(
                'SELECT COALESCE(SUM(amount),0) FROM paper_funding '
                'WHERE user_id=? AND strategy=?', (uid, strategy)).fetchone()[0]
            start_equity = 100.0
            realised = sum(float(t['pnl'] or 0) for t in closed)
            fees = sum(float(t['fees'] or 0) for t in closed)
            wins = sum(1 for t in closed if float(t['pnl'] or 0) > 0)
            curve = [start_equity]
            for t in closed:
                curve.append(curve[-1] + float(t['pnl'] or 0))
            unrealised = 0.0
            open_rows = []
            for t in opened:
                mark = (marks.get(t['pair']) or {}).get('mark')
                upnl = None
                if mark is not None:
                    direction = -1 if str(t['side']).upper() == 'SHORT' else 1
                    upnl = direction * (float(mark) - float(t['entry_price'])) \
                        * float(t['amount'])
                    unrealised += upnl
                open_rows.append({**{k: t[k] for k in
                                     ('id', 'pair', 'side', 'amount',
                                      'entry_price')},
                                  'entry_time': _iso(t['entry_time']),
                                  'mark': mark, 'unrealised_pnl': upnl})
            out['books'][f'{uid}/{strategy}'] = {
                'user_id': uid, 'strategy': strategy,
                'start_equity': start_equity,
                'closed_trades': len(closed), 'wins': wins,
                'losses': len(closed) - wins,
                'win_rate_pct': (round(100.0 * wins / len(closed), 2)
                                 if closed else None),
                'realised_pnl': round(realised, 10),
                'fees': round(fees, 10),
                'funding': round(float(funding or 0), 10),
                'equity_realised': round(start_equity + realised
                                         + float(funding or 0), 10),
                'unrealised_pnl': round(unrealised, 10),
                'equity_mark_to_market': round(start_equity + realised
                                               + float(funding or 0)
                                               + unrealised, 10),
                'max_drawdown_pct': _drawdown(curve),
                'open_positions': open_rows,
                'closed': [{**{k: t[k] for k in
                               ('id', 'pair', 'side', 'pnl', 'fees',
                                'exit_reason')},
                            'entry_time': _iso(t['entry_time']),
                            'exit_time': _iso(t['exit_time'])}
                           for t in closed]}
        # ---- signals ------------------------------------------------------
        def signal_block(start=None):
            where, params = '', []
            if start:
                where = ' WHERE timestamp >= ?'
                params = [start.replace('T', ' ').replace('Z', '')[:19]]
            rows = [dict(r) for r in con.execute(
                'SELECT user_id,strategy,symbol,side,signal_status,'
                'rejection_reason,signal_score,timestamp FROM signal_events'
                + where + ' ORDER BY timestamp', params)]
            by_strategy = {}
            for r in rows:
                key = f"{r['user_id']}/{r['strategy']}"
                block = by_strategy.setdefault(key, {
                    'generated': 0, 'accepted': 0, 'rejected': 0,
                    'rejection_reasons': {}, 'accepted_signals': [],
                    'rejected_signals': []})
                block['generated'] += 1
                if r['signal_status'] == 'ACCEPTED':
                    block['accepted'] += 1
                    block['accepted_signals'].append(
                        {k: r[k] for k in ('symbol', 'side', 'signal_score',
                                           'timestamp')})
                else:
                    block['rejected'] += 1
                    reason = r['rejection_reason'] or 'UNKNOWN'
                    block['rejection_reasons'][reason] = \
                        block['rejection_reasons'].get(reason, 0) + 1
                    block['rejected_signals'].append(
                        {k: r[k] for k in ('symbol', 'side', 'signal_score',
                                           'rejection_reason', 'timestamp')})
            return {'total': len(rows), 'by_book': by_strategy, 'rows': rows}

        out['signals'] = {'all_time': signal_block(),
                          'last_24h': signal_block(since24.isoformat()),
                          'v16_3': signal_block(window_start)}
        # ---- entry diagnostics / missed opportunities ---------------------
        diag = {}
        for r in con.execute("SELECT key,value FROM bot_state WHERE key LIKE "
                             "'entry_diag:%' OR key LIKE 'adaptive_stages:%'"):
            try:
                diag[r['key']] = json.loads(r['value'])
            except ValueError:
                diag[r['key']] = r['value']
        out['entry_diagnostics'] = diag
        out['missed_opportunities'] = {
            'rejected_signals_all_time': sum(
                b['rejected'] for b in out['signals']['all_time']['by_book']
                .values()),
            'rejected_by_reason_all_time': {
                reason: sum(b['rejection_reasons'].get(reason, 0)
                            for b in out['signals']['all_time']['by_book']
                            .values())
                for reason in {x for b in out['signals']['all_time']['by_book']
                               .values() for x in b['rejection_reasons']}},
            'entry_diagnostics': diag,
            'shadow_signals': con.execute(
                'SELECT COUNT(*) FROM shadow_signals').fetchone()[0],
            'note': ('signals rejected by the strategy/risk layer; the '
                     'entry_diag counters are pre-signal entry refusals '
                     '(account/entitlement), not price opportunities'),
        }
        # ---- market data freshness ---------------------------------------
        state = {r['key']: r['value'] for r in con.execute(
            'SELECT key,value FROM bot_state')}
        monitor = {}
        try:
            last = [json.loads(line) for line in
                    open(monitor_path, encoding='utf-8') if line.strip()][-1]
            monitor = {'sample_ts': last.get('ts'), 'ok': last.get('ok'),
                       'heartbeat_age_s': last.get('heartbeat_age_s'),
                       'funding_observability': (last.get(
                           'funding_observability') or {}).get('ok'),
                       'financial_ok': (last.get('financial') or {}).get(
                           'funding_financial_ok')}
        except (OSError, ValueError, IndexError):
            pass
        out['market_data'] = {
            'last_heartbeat': state.get('last_heartbeat'),
            'last_market_update': state.get('last_market_update'),
            'last_cycle': state.get('last_cycle'),
            'heartbeat_age_s': round((now - datetime.fromisoformat(
                state['last_heartbeat'])).total_seconds(), 1)
            if state.get('last_heartbeat') else None,
            'pair_count': state.get('pair_count'),
            'pairs_meta': state.get('pairs_meta'),
            'user_heartbeats': {k.split(':')[1]: v for k, v in state.items()
                                if k.startswith('user_heartbeat:')},
            'monitor_sample': monitor,
        }
        # ---- C2 ------------------------------------------------------------
        c2 = json.loads(Path(c2_path).read_text())
        c2_closed = c2.get('closed') or []
        c2_marks = _marks(sorted({p['pair'] for p in c2.get('positions') or []}))
        c2_unrealised = 0.0
        c2_open = []
        for p in c2.get('positions') or []:
            mark = (c2_marks.get(p['pair']) or {}).get('mark')
            upnl = None
            if mark is not None:
                upnl = (float(p['entry']) - float(mark)) * float(p['qty']) \
                    if str(p['side']).upper() == 'SHORT' else \
                    (float(mark) - float(p['entry'])) * float(p['qty'])
                c2_unrealised += upnl
            c2_open.append({'pair': p['pair'], 'side': p['side'],
                            'entry': p['entry'], 'qty': p['qty'],
                            'mark': mark, 'unrealised_pnl': upnl,
                            'funding': p.get('funding'),
                            'bars_held': p.get('bars_held')})
        c2_wins = sum(1 for t in c2_closed if float(t.get('net_pnl') or 0) > 0)
        out['c2'] = {
            'strategy': 'c2_trend_pullback', 'rule': c2.get('rule'),
            'cycles': c2.get('cycles'), 'start_equity': c2.get('start_equity'),
            'equity': c2.get('equity'), 'cash': c2.get('cash'),
            'closed_trades': len(c2_closed), 'wins': c2_wins,
            'losses': len(c2_closed) - c2_wins,
            'win_rate_pct': (round(100.0 * c2_wins / len(c2_closed), 2)
                             if c2_closed else None),
            'realised_pnl': round(sum(float(t.get('net_pnl') or 0)
                                      for t in c2_closed), 10),
            'fees': round(sum(float(t.get('cost') or 0)
                              for t in c2_closed), 10),
            'funding': round(sum(float(t.get('funding') or 0)
                                 for t in c2_closed), 10),
            'unrealised_pnl': round(c2_unrealised, 10),
            'max_drawdown_pct': c2.get('max_dd_pct'),
            'open_positions': c2_open,
            'closed': [{k: t.get(k) for k in
                        ('pair', 'side', 'entry', 'exit', 'reason',
                         'net_pnl', 'cost', 'funding', 'r', 'entry_time',
                         'exit_time')} for t in c2_closed],
            'error': c2.get('error') or c2.get('errors'),
            'marks': c2_marks,
        }
        return out
    finally:
        con.close()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--md', default=None)
    args = ap.parse_args(argv)
    data = collect()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(data, indent=2, default=str) + '\n')
    print(json.dumps({
        'books': {k: {x: v[x] for x in
                      ('closed_trades', 'wins', 'win_rate_pct',
                       'realised_pnl', 'unrealised_pnl', 'equity_mark_to_market',
                       'funding', 'max_drawdown_pct')}
                  for k, v in data['books'].items()},
        'signals': {k: {'total': v['total'],
                        'rejected': sum(b['rejected'] for b in
                                        v['by_book'].values())}
                    for k, v in data['signals'].items()},
        'c2': {x: data['c2'][x] for x in
               ('closed_trades', 'wins', 'win_rate_pct', 'realised_pnl',
                'unrealised_pnl', 'equity', 'max_drawdown_pct')},
        'heartbeat_age_s': data['market_data']['heartbeat_age_s'],
    }, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
