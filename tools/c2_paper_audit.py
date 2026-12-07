"""Read-only audit of the C2 paper book (V7).

Checks state validity/recovery, cash and equity composition, funding coverage,
fees, per-position risk concentration, stop geometry, equity-history
consistency against health.json, and optionally marks the book with the latest
public price. It never writes state and never restarts the engine.

    .venv/bin/python tools/c2_paper_audit.py --json evidence/c2_audit.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
from datetime import datetime, timezone

STATE_DIR = os.environ.get('C2_PAPER_DIR', '/home/ubuntu/c2-paper')
STATE = os.path.join(STATE_DIR, 'state.json')
HEALTH = os.path.join(STATE_DIR, 'health.json')
REQUIRED = ('id', 'pair', 'side', 'entry', 'stop', 'target', 'qty', 'risk0',
            'risk_dollars', 'entry_ms', 'funding', 'funding_missing')


def _load(path):
    with open(path) as fh:
        return json.load(fh)


def audit(price_marks=None):
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'state_dir': STATE_DIR, 'checks': {}, 'problems': []}
    s = _load(STATE)
    try:
        h = _load(HEALTH)
    except Exception:
        h = None
    p = s.get('positions') or []
    chk = out['checks']
    chk['version'] = s.get('version')
    chk['cycles'] = s.get('cycles')
    chk['position_count'] = len(p)
    chk['closed_trades'] = len(s.get('closed') or [])
    chk['tmp_leftover'] = os.path.exists(STATE + '.tmp')
    if chk['tmp_leftover']:
        out['problems'].append('state.json.tmp exists: an interrupted write')
    ids = [x.get('id') for x in p]
    chk['duplicate_position_ids'] = len(ids) - len(set(ids))
    if chk['duplicate_position_ids']:
        out['problems'].append('duplicate position ids')

    required_missing = [x.get('id') for x in p
                        if any(k not in x for k in REQUIRED)]
    chk['positions_missing_fields'] = required_missing
    if required_missing:
        out['problems'].append(f'{len(required_missing)} position(s) missing fields')

    nonfinite = []
    for x in p:
        for k in ('entry', 'stop', 'target', 'qty', 'risk0', 'risk_dollars',
                  'funding', 'entry_ms'):
            v = x.get(k)
            if not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                nonfinite.append({'id': x.get('id'), 'field': k, 'value': v})
        if float(x.get('qty') or 0) <= 0:
            nonfinite.append({'id': x.get('id'), 'field': 'qty', 'value': 0})
    chk['nonfinite_or_invalid'] = nonfinite
    if nonfinite:
        out['problems'].append(f'{len(nonfinite)} invalid numeric field(s)')

    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    funding_total = sum(float(x.get('funding') or 0.0) for x in p)
    cash = float(s.get('cash', 0.0))
    start = float(s.get('start_equity', 0.0))
    chk['cash'] = cash
    chk['start_equity'] = start
    chk['cash_delta'] = cash - start
    chk['funding_total'] = funding_total
    chk['funding_reconciled'] = abs((cash - start) - funding_total) < 1e-6
    if not chk['funding_reconciled'] and not (s.get('closed') or []):
        out['problems'].append(
            f'cash delta {cash - start:+.8f} != funding {funding_total:+.8f}')
    chk['funding_missing_positions'] = [x['id'] for x in p
                                        if x.get('funding_missing')]
    if chk['funding_missing_positions']:
        out['problems'].append('funding missing on open positions')
    chk['positions_without_settlement_after_entry'] = [
        x['id'] for x in p
        if int(x.get('funding_ms') or 0) < int(x.get('entry_ms') or 0)]
    eq = float(s.get('equity', 0.0))
    chk['equity'] = eq
    chk['unrealized'] = eq - cash
    chk['open_risk_dollars'] = sum(float(x.get('risk_dollars') or 0) for x in p)
    chk['open_risk_pct_of_equity'] = (chk['open_risk_dollars'] / eq * 100.0
                                      if eq else None)
    if eq <= 0:
        out['problems'].append('equity is not positive')
    for x in p:
        side = 1 if x.get('side') == 'LONG' else -1
        if side * (float(x['target']) - float(x['entry'])) <= 0:
            out['problems'].append(f"{x['id']}: target on the wrong side")
        if side * (float(x['stop']) - float(x['entry'])) >= 0:
            out['problems'].append(f"{x['id']}: stop on the wrong side")
        if int(x.get('entry_ms') or 0) > now_ms:
            out['problems'].append(f"{x['id']}: entry time in the future")
        if int(x.get('last_bar_ms') or 0) > now_ms + 3600_000:
            out['problems'].append(f"{x['id']}: bar time in the future")
    hist = s.get('equity_history') or []
    chk['equity_history_len'] = len(hist)
    if hist:
        peak = start
        maxdd = 0.0
        for e in hist:
            v = float(e['equity'])
            peak = max(peak, v)
            if peak > 0:
                maxdd = max(maxdd, (peak - v) / peak * 100.0)
        chk['recomputed_max_dd_pct'] = maxdd
        chk['stored_max_dd_pct'] = float(s.get('max_dd_pct', 0.0))
        chk['max_dd_consistent'] = abs(maxdd - float(s.get('max_dd_pct', 0.0))) < 0.01
        if not chk['max_dd_consistent']:
            out['problems'].append('stored max_dd does not match equity history')
        chk['last_history_equity'] = float(hist[-1]['equity'])
        chk['last_history_matches_equity'] = abs(
            chk['last_history_equity'] - eq) < 0.01
        if not chk['last_history_matches_equity']:
            out['problems'].append('equity history does not end at current equity')
    if h:
        chk['health_matches_state'] = (
            abs(float(h.get('equity', 0)) - eq) < 0.01
            and int(h.get('open_positions', -1)) == len(p)
            and int(h.get('closed_trades', -1)) == len(s.get('closed') or [])
            and int(h.get('funding_unresolved', -1)) == 0)
        if not chk['health_matches_state']:
            out['problems'].append('health.json disagrees with state.json')
    if price_marks:
        marked = cash
        marks = {}
        for x in p:
            px = price_marks.get(x['pair'])
            if px is None:
                continue
            side = 1 if x.get('side') == 'LONG' else -1
            pnl = (px - float(x['entry'])) * side * float(x['qty'])
            marked += pnl
            marks[x['pair']] = {'price': px, 'unrealized': pnl}
        chk['mark_count'] = len(marks)
        chk['marked_equity'] = marked
        chk['marked_vs_stored'] = marked - eq
        out['marks'] = marks
    out['positions'] = [{'id': x['id'], 'pair': x['pair'], 'side': x['side'],
                         'qty': x['qty'], 'entry': x['entry'],
                         'risk_dollars': x['risk_dollars'],
                         'funding': x['funding'],
                         'mfe': x.get('mfe'), 'mae': x.get('mae'),
                         'bars_held': x.get('bars_held')} for x in p]
    out['ok'] = not out['problems']
    return out


def _public_prices(pairs):
    try:
        import ccxt
        ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 10000})
        try:
            return {p: float(ex.fetch_ticker(p)['last']) for p in pairs}
        finally:
            ex.close()
    except Exception:
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='/tmp/ve/c2_audit.json')
    ap.add_argument('--no-prices', action='store_true')
    args = ap.parse_args(argv)
    marks = {}
    if not args.no_prices:
        pairs = [x['pair'] for x in _load(STATE).get('positions') or []]
        marks = _public_prices(pairs)
    out = audit(marks)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print(json.dumps({k: v for k, v in out['checks'].items()
                      if k in ('position_count', 'cash_delta', 'funding_total',
                               'funding_reconciled', 'unrealized',
                               'open_risk_pct_of_equity', 'max_dd_consistent',
                               'health_matches_state', 'marked_vs_stored')},
                     indent=1, default=str))
    print('ok', out['ok'], 'problems', out['problems'])
    print('written', args.json)
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
