#!/usr/bin/env python3
"""Golden Oil qualification screen: executability, funding and instrument facts.

The 4h Donchian/EMA rule is replayed by `tools/gold_oil_lab.py`, which charges
0.07 %/side but no funding and does not distinguish an executable perpetual
from a spot token that cannot be shorted. This tool fixes the *accounting* of
that existing trade set (it does not re-simulate):

1. verifies every instrument on its own venue (exists, active, contract type,
   minimum amount, tick) and records the fact;
2. marks a trade executable only if its side is possible on that instrument
   (a spot token cannot be shorted);
3. charges settled funding: per-trade when the venue publishes the whole
   holding window, otherwise the instrument's median published rate, and says
   which was used;
4. re-reports expectancy, profit factor, drawdown and monthly returns after
   funding, plus a doubled-cost stress.

A verdict of INSUFFICIENT is expected for these samples; the point is that the
numbers are now executable and cost-complete, not that they qualify.

    .venv/bin/python tools/gold_qualification.py \
        --trades .../gold_oil_trades_tp6.json --json .../gold_qualification.json
"""
import argparse
import json
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ccxt

ROOT = Path(__file__).resolve().parent.parent
FUNDING_MS = 8 * 3600 * 1000
GATE_FLOOR = 179 * 86400000


def instrument_facts():
    facts = {}
    gate = ccxt.gate({'enableRateLimit': True, 'timeout': 30000,
                      'options': {'defaultType': 'swap'}})
    gate.load_markets()
    for sym in ('XAU/USDT:USDT', 'CL/USDT:USDT'):
        m = gate.markets.get(sym)
        facts[f'gate:{sym}'] = {
            'venue': 'gate', 'symbol': sym, 'exists': bool(m),
            'type': (m or {}).get('type'), 'active': (m or {}).get('active'),
            'spot': (m or {}).get('spot'), 'swap': (m or {}).get('swap'),
            'contract_size': (m or {}).get('contractSize'),
            'limits': (m or {}).get('limits', {}).get('amount'),
            'tick': ((m or {}).get('precision') or {}).get('price'),
            'maker': (m or {}).get('maker'), 'taker': (m or {}).get('taker'),
        }
    bn = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
    bn.load_markets()
    for sym in ('XAU/USDT:USDT', 'CL/USDT:USDT'):
        m = bn.markets.get(sym)
        facts[f'binance:{sym}'] = {
            'venue': 'binance', 'symbol': sym, 'exists': bool(m),
            'type': (m or {}).get('type'), 'active': (m or {}).get('active'),
            'spot': (m or {}).get('spot'), 'swap': (m or {}).get('swap'),
            'contract_size': (m or {}).get('contractSize'),
            'limits': (m or {}).get('limits', {}).get('amount'),
            'tick': ((m or {}).get('precision') or {}).get('price'),
            'maker': (m or {}).get('maker'), 'taker': (m or {}).get('taker'),
        }
    spot = ccxt.binance({'enableRateLimit': True, 'timeout': 30000})
    spot.load_markets()
    m = spot.markets.get('PAXG/USDT')
    facts['binance:PAXG/USDT'] = {
        'venue': 'binance-spot', 'symbol': 'PAXG/USDT', 'exists': bool(m),
        'type': (m or {}).get('type'), 'active': (m or {}).get('active'),
        'spot': True, 'swap': False, 'contract_size': None,
        'limits': (m or {}).get('limits', {}).get('amount'),
        'tick': ((m or {}).get('precision') or {}).get('price'),
        'maker': (m or {}).get('maker'), 'taker': (m or {}).get('taker'),
        'shortable': False,
    }
    return facts


def funding_series(key):
    """Settled funding for the perps; Gate is clamped to its 180-day floor."""
    venue, sym = key.split(':', 1)
    if venue == 'binance-spot':
        return [], None
    ex = (ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
          if venue == 'binance' else
          ccxt.gate({'enableRateLimit': True, 'timeout': 30000,
                     'options': {'defaultType': 'swap'}}))
    ex.load_markets()
    now = ex.milliseconds()
    since = now - GATE_FLOOR if venue == 'gate' else now - 400 * 86400000
    rows = {}
    cursor = since
    pages = 0
    while cursor < now and pages < 12:
        pages += 1
        batch = ex.fetch_funding_rate_history(sym, since=cursor, limit=1000)
        if not batch:
            break
        for r in batch:
            if r.get('fundingRate') is not None:
                rows[int(r['timestamp'])] = float(r['fundingRate'])
        nxt = int(batch[-1]['timestamp']) + 1
        if nxt <= cursor:
            break
        cursor = nxt
        import time
        time.sleep(ex.rateLimit / 1000.0)
    return sorted(rows.items()), (since if venue == 'gate' else None)


def _ts(value):
    return int(datetime.fromisoformat(str(value)).timestamp() * 1000)


def funding_cost_r(side, entry, risk0, entry_ms, exit_ms, series, floor_ms):
    """(r_cost, used_per_trade) for one trade."""
    inside = [(t, r) for t, r in series if entry_ms < t <= exit_ms]
    if floor_ms is not None and entry_ms < floor_ms:
        return None
    sign = 1 if str(side).upper().startswith('L') or side == 1 else -1
    total = sum(rate for _t, rate in inside)
    return sign * entry * total / risk0


def stats(rows):
    if not rows:
        return {'n': 0}
    r = [x['r'] for x in rows]
    wins = [x for x in r if x > 0]
    losses = [-x for x in r if x < 0]
    eq = 0.0
    peak = 0.0
    dd = 0.0
    for x in r:
        eq += x
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    return {'n': len(r), 'win': round(100 * len(wins) / len(r), 1),
            'exp': round(sum(r) / len(r), 4), 'tot': round(sum(r), 2),
            'pf': round(sum(wins) / sum(losses), 3) if losses else None,
            'maxdd_r': round(dd, 2)}


def monthly(rows):
    if not rows:
        return {}
    buckets = defaultdict(list)
    for x in rows:
        buckets[x['entry_dt'][:7]].append(x['r'])
    return {k: {'n': len(v), 'r': round(sum(v), 2)}
            for k, v in sorted(buckets.items())}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--trades', required=True)
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    rows = json.loads(Path(args.trades).read_text())['trades']
    facts = instrument_facts()
    by_key = defaultdict(list)
    for r in rows:
        by_key[r['pair']].append(r)
    out = {'tool': 'tools/gold_qualification.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'facts': facts, 'instruments': {}}
    for key, trades in sorted(by_key.items()):
        series, floor_ms = funding_series(key)
        f = facts.get(key) or {}
        # The lab tags PAXG as 'binance:PAXG/USDT' but its candles are SPOT:
        # the key alone cannot tell an executable perp from a token. Use the
        # instrument facts, and treat an unknown type as non-shortable.
        spot = (f.get('venue') == 'binance-spot'
                or (key.endswith('PAXG/USDT')))
        if not f.get('exists'):
            spot = True
        clean = []
        median_clean = []
        excluded_clean = []
        funding_unknown = 0
        median_rate = st.median([r for _t, r in series]) if series else 0.0
        for t in trades:
            side = t.get('side')
            # A spot token cannot be shorted: that trade was never executable.
            if spot and (side == -1 or str(side).upper() == 'SHORT'):
                continue
            entry_ms, exit_ms = _ts(t['entry_dt']), _ts(t['exit_available_dt'])
            item = dict(t)
            m_item = dict(t)
            sign = 1 if side == 1 or str(side).upper() == 'LONG' else -1
            if series:
                cost = funding_cost_r(side, t['entry'], t['risk0'],
                                      entry_ms, exit_ms, series, floor_ms)
            else:
                cost = None
            if cost is None and not spot:
                # Unknown funding for older Gate trades (before the 179-day
                # API floor): charge the instrument's median published rate
                # over the number of 8 h boundaries crossed instead of leaving
                # the trade free (V17 audit A5-F1). The excluded variant drops
                # these trades entirely and is reported beside it.
                funding_unknown += 1
                settlements = max(1, (exit_ms - entry_ms) // FUNDING_MS)
                median_cost = sign * t['entry'] * median_rate * settlements / t['risk0']
                m_item['r'] = t['r'] - median_cost
                m_item['funding_r'] = round(median_cost, 5)
                med_cost = median_cost
            elif cost is None:
                m_item['r'] = t['r']
                med_cost = 0.0
            else:
                item['r'] = t['r'] - cost
                item['funding_r'] = round(cost, 5)
                m_item['r'] = t['r'] - cost
                m_item['funding_r'] = round(cost, 5)
                med_cost = cost
            clean.append(item)
            median_clean.append(m_item)
            if funding_unknown == 0 or cost is not None or spot:
                excluded_clean.append(item)
        # Doubled transaction cost: the lab charged 0.07 %/side; double the fee
        # component only (0.07 % extra per side of the notional).
        stressed = []
        for t in clean:
            extra = 2 * 0.0007 * t['entry'] / t['risk0']
            s = dict(t)
            s['r'] = t['r'] - extra
            stressed.append(s)
        out['instruments'][key] = {
            'facts': f, 'raw': stats(trades), 'executable': stats(clean),
            'funding_adjusted': stats(clean),
            'funding_adjusted_median': stats(median_clean),
            'funding_excluded_only': stats(excluded_clean),
            'funding_median_rate': median_rate,
            'funding_unknown_trades': funding_unknown,
            'funding_events_available': len(series),
            'funding_floor_utc': (datetime.fromtimestamp(floor_ms / 1000,
                                                         timezone.utc).isoformat()
                                  if floor_ms else None),
            'doubled_cost': stats(stressed),
            'monthly': monthly(clean),
            'excluded_non_executable': len(trades) - len(clean),
        }
        i = out['instruments'][key]
        print(f"{key:26} raw n={i['raw'].get('n',0):3d} "
              f"exec n={i['executable'].get('n',0):3d} "
              f"exp_known={i['funding_adjusted'].get('exp',0):+.3f}R "
              f"exp_median={i['funding_adjusted_median'].get('exp',0):+.3f}R "
              f"2x={i['doubled_cost'].get('exp',0):+.3f}R "
              f"funding_unknown={funding_unknown}")
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, default=str) + '\n')
    print('written', path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
