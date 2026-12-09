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


def start_equity_map(root=None):
    """Per-strategy paper stake from config, never one number for all books.

    V14 (audit M3): the report defaulted every book to 1000, while Gold & Oil
    is configured with a 100 stake — so its equity was 10x wrong on every
    report. The engine sizes off `<strategy>.paper_start_equity`; the report
    now reads the same field.
    """
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # These MUST mirror the engine classes' own defaults
    # (core/adaptive_strategy.py, core/supply_demand.py, core/gold_oil.py):
    # `paper_start_equity` absent from config means the class default, and the
    # report used to assume 1000 for every book. That is where the V13 audit's
    # "1001.4926" came from - the real book is a 100 stake (101.4926).
    defaults = {'adaptive': 100.0, 'supply_demand': 100.0,
                'supply_demand_v2': 100.0, 'supply_demand_pro': 100.0,
                'mean_reversion': 100.0, 'gold_oil': 1000.0}
    try:
        import yaml
        with open(os.path.join(root, 'config.yaml'), encoding='utf-8') as fh:
            cfg = yaml.safe_load(fh) or {}
        for strategy in list(defaults):
            block = cfg.get(strategy)
            if isinstance(block, dict) and block.get('paper_start_equity'):
                defaults[strategy] = float(block['paper_start_equity'])
    except Exception:
        pass
    return defaults


def books(db_path):
    """Every paper book that has a stake, a trade or funding evidence.

    A12: derived from the data, not from the account's current selection, so a
    book that closed its last position (or whose strategy was switched) still
    appears in the report. Sources are queried independently: an older
    database copy without `funding_coverage` must not empty the whole report.
    """
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    rows = []
    try:
        for sql in (
                'SELECT user_id, strategy_mode AS strategy FROM user_settings '
                'WHERE paper_mode = 1',
                'SELECT DISTINCT user_id, strategy FROM trades WHERE is_paper = 1',
                'SELECT DISTINCT user_id, strategy FROM paper_funding',
                'SELECT DISTINCT user_id, strategy FROM funding_coverage'):
            try:
                rows.extend(dict(r) for r in con.execute(sql))
            except sqlite3.Error:
                continue                 # table absent in this copy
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


VENUE_EXCHANGE = {'binance-usdm': 'binance', 'gate-usdt': 'gateio'}


def public_marks(pairs, timeout_ms=8000):
    """Keyless public last prices, SCOPED by venue (B03).

    `pairs` may be plain pair strings (one venue, legacy callers) or
    `(venue, pair)` tuples. A venue-tagged pair is priced on that venue's own
    public ticker and never substituted from another exchange: the same pair
    can trade at double-digit differences between Binance and Gate.io. Returns
    `{(venue, pair): price}` for tagged pairs and `{pair: price}` otherwise.
    """
    tagged = [p for p in pairs if isinstance(p, tuple) and len(p) == 2]
    plain = sorted({p for p in pairs if isinstance(p, str) and p})
    out, errors = {}, []
    if not tagged and not plain:
        return {}
    try:
        import ccxt
    except Exception as e:                        # noqa: BLE001 - reported
        return {'__error__': f'{type(e).__name__}: {e}'}

    def price_on(exchange_id, pair):
        ex = ccxt.__dict__.get(exchange_id)
        if ex is None:
            errors.append(f'{exchange_id}: unsupported venue')
            return None
        try:
            client = ex({'enableRateLimit': True, 'timeout': timeout_ms})
            client.load_markets()
        except Exception as exc:                  # noqa: BLE001 - reported
            errors.append(f'{exchange_id}: {type(exc).__name__}')
            return None
        base = pair.split(':')[0]
        for symbol in (pair, f'{base}:USDT', base):
            if symbol not in client.markets:
                continue
            try:
                price = float(client.fetch_ticker(symbol).get('last') or 0)
            except Exception as exc:              # noqa: BLE001 - reported
                errors.append(f'{exchange_id}:{symbol}: {type(exc).__name__}')
                continue
            if price > 0:
                return price
        return None

    for venue, pair in tagged:
        price = price_on(VENUE_EXCHANGE.get(venue, venue), pair)
        if price:
            out[(venue, pair)] = price
    if plain:
        ex = ccxt.binance({'enableRateLimit': True, 'timeout': timeout_ms})
        ex.load_markets()
        for pair in plain:
            # The book stores perps without the settle suffix; the venue keys
            # them WITH it. Try the exact symbol, then the USDT-settled swap,
            # then the spot market - each answer is used as-is, never guessed.
            candidates = [pair]
            base = pair.split(':')[0]
            candidates += [f'{base}:USDT', base]
            for symbol in candidates:
                if symbol not in ex.markets:
                    continue
                try:
                    t = ex.fetch_ticker(symbol)
                    price = float(t.get('last') or 0)
                except Exception as exc:         # noqa: BLE001 - reported
                    errors.append(f'{symbol}: {type(exc).__name__}')
                    continue
                if price > 0:
                    out[pair] = price
                    break
    if errors and not out:
        out['__error__'] = '; '.join(errors[:3])
    return out


def report(staging_db, c2_state, now=None, start_equity=1000.0, marks=None,
           start_equity_by_strategy=None):
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
    dh = DBHandler(f'sqlite:///{staging_db}', read_only=True)
    marks = dict(marks or {})
    mark_error = marks.pop('__error__', None)
    out = {'generated_utc': now.isoformat(), 'window_hours': 24,
           'mark_source': 'public ticker' if marks else
                          ('unavailable: ' + mark_error if mark_error else 'none'),
           'books': [], 'financial_validity': {}}
    try:
        stake_map = (start_equity_by_strategy
                     if start_equity_by_strategy is not None
                     else start_equity_map())
        for b in books(staging_db):
            uid, strat = b['user_id'], b['strategy']
            # Per-strategy stake FIRST: equity = stake + realised + funding.
            start = float(stake_map.get(strat, start_equity))
            eq = float(dh.paper_momentum_equity(uid, start, strategy=strat,
                                                include_funding=True))
            pnl = closed_pnl(staging_db, uid, strat, since)
            con = sqlite3.connect(f'file:{staging_db}?mode=ro', uri=True)
            try:
                op = con.execute(
                    "SELECT COUNT(*) FROM trades WHERE user_id=? AND strategy=? "
                    "AND is_paper=1 AND status='OPEN'", (uid, strat)).fetchone()[0]
            finally:
                con.close()
            # V14 (audit M3): every money component, named. `equity` stays
            # the realised figure it always was; `equity_mtm` adds the open
            # book and `fees`/`funding`/`unrealised` were previously absent.
            try:
                from core.funding_summary import book_financials
                try:
                    from core.instrument_metadata import lookup as _im_lookup
                except Exception:                    # noqa: BLE001 - reported
                    _im_lookup = None
                fin = book_financials(dh, uid, strat, start, marks,
                                      instrument_lookup=_im_lookup)
            except Exception as e:               # noqa: BLE001 - reported
                fin = {'problems': [f'{type(e).__name__}: {e}'], 'ok': False}
            entry = {'source': 'staging', 'user_id': uid,
                     'strategy': strat, 'equity': round(eq, 4),
                     'equity_realised': round(eq, 4),
                     'open_positions': op, **pnl}
            for field in ('fees', 'funding', 'unrealised_pnl', 'equity_mtm',
                          'equity_bracket', 'valuation', 'unrealised_bracket',
                          'funding_ledger_rows', 'funding_coverage_gaps',
                          'funding_evidence_state', 'marks_refused',
                          'problems', 'ok'):
                if field in fin:
                    entry[field] = fin[field]
            if fin.get('unrealised_pnl') is None:
                entry['unrealised_pnl'] = None
            out['books'].append(entry)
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
            'equity_realised': st.get('equity'),
            'equity_mtm': st.get('equity'),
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
    # Objective financial validity: what these numbers can and cannot prove.
    problems = []
    for b in out['books']:
        if b['source'] == 'staging':
            for field in ('funding', 'fees', 'unrealised_pnl', 'equity_mtm'):
                if b.get(field) is None:
                    problems.append(f"{b.get('user_id')}/{b['strategy']}: "
                                    f"missing {field}")
            state = b.get('funding_evidence_state')
            if state in ('missing', 'stale', 'unreadable'):
                problems.append(f"{b.get('user_id')}/{b['strategy']}: "
                                f"funding evidence {state}")
            if b.get('marks_refused'):
                problems.append(f"{b.get('user_id')}/{b['strategy']}: "
                                f"{len(b['marks_refused'])} mark(s) refused")
    out['financial_validity'] = {
        'books': len(out['books']),
        'problems': problems[:20],
        'unrealised_complete': not problems,
        'status': 'complete' if not problems else 'partial',
    }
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
    ap.add_argument('--no-marks', action='store_true',
                    help='skip public prices (unrealised reported as unknown)')
    args = ap.parse_args()
    if not args.staging_db:
        ap.error('set STAGING_DB or --staging-db')
    pairs = []
    try:
        for b in books(args.staging_db):
            con = sqlite3.connect(f'file:{args.staging_db}?mode=ro', uri=True)
            try:
                # B03: carry the venue of each open position, so the price is
                # fetched from that venue and never from another exchange.
                from core.paper_funding import venue_for_exchange
                for pair, exchange in con.execute(
                        "SELECT DISTINCT pair, exchange FROM trades WHERE "
                        "user_id=? AND strategy=? AND is_paper=1 AND "
                        "status='OPEN'", (b['user_id'], b['strategy'])):
                    pairs.append((venue_for_exchange(exchange), pair))
            finally:
                con.close()
    except sqlite3.Error:
        pairs = []
    marks = {} if args.no_marks else public_marks(pairs)
    rep = report(args.staging_db, args.c2_state,
                  start_equity=args.start_equity, marks=marks,
                  start_equity_by_strategy=start_equity_map())
    os.makedirs(args.outdir, exist_ok=True)
    day = rep['generated_utc'][:10]
    slot = rep['generated_utc'][:19].replace(':', '') + 'Z'
    md = markdown(rep)
    # Two files per run: a per-slot record (never overwritten, so a 6-hourly
    # series keeps its history) and the existing per-day file, whose name and
    # shape earlier tooling and evidence already rely on.
    for stem in (f'paper_report_{slot}', f'paper_report_{day}'):
        with open(os.path.join(args.outdir, f'{stem}.json'), 'w') as fh:
            json.dump(rep, fh, indent=2)
        with open(os.path.join(args.outdir, f'{stem}.md'), 'w') as fh:
            fh.write(md)
    print(md)


if __name__ == '__main__':
    main()
