"""Funding-carry hypothesis: trade against the crowd that is paying.

Every strategy tested so far has claimed something about PRICE (zones, breaks,
momentum, mean reversion, rejection). This one claims something about
POSITIONING: perpetual funding is what a crowded side pays to keep its
position, so when funding is persistently extreme the crowd is paying, and
taking the other side collects that payment.

The signal is the trailing mean of the last K *settled* funding events, read at
the signal bar's close. Nothing else is used to decide direction:

    mean(K settlements) >= +THRESHOLD  -> SHORT  (longs pay us)
    mean(K settlements) <= -THRESHOLD  -> LONG   (shorts pay us)
    otherwise                          -> no trade

Entry is the next bar's open (no lookahead). The risk unit is a fixed ATR
multiple from the SIGNAL bar, the stop is executed against real OHLC with
gap-at-open and stop-before-target, and the position is held for at most
MAX_BARS. Funding is then charged with its true sign, so a carry trade that
collects funding shows a funding CREDIT in R.

Parameters below were fixed before the first run. The neighbour sweep exists
only to show whether the result survives a different K or threshold; it is not
a search for the best cell, and the pre-registered cell is the one that counts.

    .venv/bin/python tools/funding_carry_lab.py --exchange binance --bars 12000
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.risk_profiles import portfolio_kwargs  # noqa: E402
from momentum_lab import _simulate_position, audit_funding  # noqa: E402
from strategy_matrix import metrics  # noqa: E402
from strategy_replay import (DEFAULT_PAIRS, funding_cost_r, load_funding,  # noqa: E402
                             prepare)

MANIFEST = '/tmp/ve-extended/manifest.json'
FEE = 0.0007
BAR_S = 3600

# Pre-registered cell (decided before the run)
K_DEFAULT = 9              # 3 days of 8h settlements
THRESHOLD_DEFAULT = 0.0001  # 0.01 % per settlement ~ 11 % annualised
STOP_ATR_DEFAULT = 2.0
MAX_BARS_DEFAULT = 168     # 7 days

# Robustness neighbours (pre-registered, evaluated, not chosen from)
K_GRID = (6, 9, 12)
THRESHOLD_GRID = (0.00005, 0.0001, 0.0002)


def _load(exchange, bars):
    manifest = json.load(open(MANIFEST))
    out = {}
    for d in manifest.get('datasets', []):
        if (d.get('exchange') != exchange or not d.get('path')
                or d.get('error')):
            continue
        raw = pd.read_csv(d['path']).tail(bars).reset_index(drop=True)
        if len(raw) > 500:
            out[d['pair']] = raw
    return out


def _funding(pair, raw, exchange):
    start = int(pd.Timestamp(int(raw['ts'].iloc[0]), unit='ms', tz='UTC').timestamp() * 1000)
    end = int(pd.Timestamp(int(raw['ts'].iloc[-1]), unit='ms', tz='UTC').timestamp() * 1000)
    rows = load_funding(pair, start, end, venue=exchange)
    audit = audit_funding(pair, rows, start, end, venue=exchange)
    return rows, audit


def _mean_funding_trailing(events, ts_ms, k):
    """Mean of the last k funding events that had settled by ``ts_ms``."""
    if not events or k <= 0:
        return None
    past = [r for (t, r) in events if t <= ts_ms]
    if len(past) < k:
        return None
    return sum(past[-k:]) / float(k)


def carry_trades(frames, funding, k, threshold, stop_atr, max_bars, fee):
    """One position per pair at a time; entries only after a settled signal."""
    trades = []
    funding_totals = []
    for pair, d in frames.items():
        ev = funding.get(pair)
        if not ev:
            continue
        i = 220
        while i < len(d) - 2:
            row = d.iloc[i]
            ts_ms = int(row['ts'])
            mean_f = _mean_funding_trailing(ev, ts_ms, k)
            if mean_f is None:
                i += 1
                continue
            if mean_f >= threshold:
                side = 'SHORT'
            elif mean_f <= -threshold:
                side = 'LONG'
            else:
                i += 1
                continue
            t = _simulate_position(
                d, i, i + 1, side,
                {'stop_atr': stop_atr, 'max_bars': max_bars},
                fee=fee, pair=pair)
            if not t:
                i += 1
                continue
            ent_ms = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
            ext_ms = int(pd.Timestamp(t['exit_available_dt']).timestamp() * 1000)
            fr = funding_cost_r(side, t['entry'], t['risk0'], ent_ms, ext_ms, ev)
            t['funding_r'] = fr
            t['r'] = float(t['r']) - fr
            t['mean_funding'] = mean_f
            t['signal_i'] = int(i)
            # position is closed before re-testing, so skip past the exit bar
            trades.append(t)
            funding_totals.append(fr)
            i = int(t['entry_i'] + max(1, t['bars'])) + 1
    return trades


def _split(trades):
    n = len(trades)
    return trades[:n // 2], trades[n // 2:]


def evaluate(frames, funding, cfg, k, threshold, stop_atr, max_bars, fee,
             doubled=False):
    f = fee * 2 if doubled else fee
    trades = carry_trades(frames, funding, k, threshold, stop_atr, max_bars, f)
    raw = metrics(trades)
    h1, h2 = _split(trades)
    candles = {}
    for pair in frames:
        d = frames[pair].copy()
        d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
        candles[pair] = d
    from portfolio_sim import simulate
    port = simulate(trades, candles=candles, require_complete_data=False,
                    **portfolio_kwargs('adaptive_conservative_v1', cfg))
    port.pop('trades', None)
    port.pop('equity_curve', None)
    return {
        'k': k, 'threshold': threshold, 'stop_atr': stop_atr,
        'max_bars': max_bars, 'fee_per_side': f,
        'raw': raw,
        'first_half': metrics(h1) if h1 else None,
        'second_half': metrics(h2) if h2 else None,
        'funding_r_total': round(sum(float(t['funding_r']) for t in trades), 4),
        'gross_r_total': round(sum(float(t['r']) for t in trades), 4),
        'side_mix': {s: sum(1 for t in trades if t['side'] == s)
                     for s in ('LONG', 'SHORT')},
        'portfolio': {kk: vv for kk, vv in port.items()
                      if kk not in ('data_integrity', 'data_errors')},
        'portfolio_validation_ok': port.get('validation_ok'),
        'trades': trades,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exchange', default='binance')
    ap.add_argument('--bars', type=int, default=12000)
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--fee', type=float, default=FEE)
    ap.add_argument('--sweep', action='store_true',
                    help='also run the pre-registered neighbour grid')
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    raws = _load(args.exchange, args.bars)
    pairs = list(raws)[:args.pairs]
    frames, funding, audits, errors = {}, {}, {}, []
    for pair in pairs:
        try:
            rows, audit = _funding(pair, raws[pair], args.exchange)
            audits[pair] = audit
            if not audit.get('complete'):
                raise ValueError('; '.join(audit.get('errors') or []))
            funding[pair] = rows
            frames[pair] = prepare(raws[pair], cfg)
        except Exception as e:
            errors.append(f'{pair}: {type(e).__name__}: {str(e)[:140]}')

    base = evaluate(frames, funding, cfg, K_DEFAULT, THRESHOLD_DEFAULT,
                    STOP_ATR_DEFAULT, MAX_BARS_DEFAULT, args.fee)
    doubled = evaluate(frames, funding, cfg, K_DEFAULT, THRESHOLD_DEFAULT,
                       STOP_ATR_DEFAULT, MAX_BARS_DEFAULT, args.fee,
                       doubled=True)
    design = set(DEFAULT_PAIRS[:8])
    design_trades = [t for t in base['trades'] if t['pair'] in design]
    unseen_trades = [t for t in base['trades'] if t['pair'] not in design]

    result = {
        'generated': datetime.now(timezone.utc).isoformat(),
        'engine': 'funding_carry', 'exchange': args.exchange,
        'bars': args.bars, 'pairs': pairs,
        'pre_registered': {'k': K_DEFAULT, 'threshold': THRESHOLD_DEFAULT,
                           'stop_atr': STOP_ATR_DEFAULT,
                           'max_bars': MAX_BARS_DEFAULT},
        'funding_valid': not errors, 'funding_errors': errors,
        'funding_audits': audits,
        'base': {kk: vv for kk, vv in base.items() if kk != 'trades'},
        'doubled_cost': {kk: vv for kk, vv in doubled.items() if kk != 'trades'},
        'design_universe': metrics(design_trades) if design_trades else None,
        'unseen_universe': metrics(unseen_trades) if unseen_trades else None,
    }
    if args.sweep:
        grid = []
        for k in K_GRID:
            for thr in THRESHOLD_GRID:
                e = evaluate(frames, funding, cfg, k, thr, STOP_ATR_DEFAULT,
                             MAX_BARS_DEFAULT, args.fee)
                e.pop('trades', None)
                grid.append({'k': k, 'threshold': thr,
                             'n': e['raw']['n'], 'exp': e['raw']['exp'],
                             'pf': e['raw']['pf'],
                             'portfolio_return_pct': e['portfolio'].get('return_pct'),
                             'portfolio_maxdd_pct': e['portfolio'].get('max_drawdown_pct')})
        result['neighbour_grid'] = grid

    result['verdict'] = _verdict(result)
    result['validation_ok'] = bool(
        not errors and base['portfolio_validation_ok'])
    print(json.dumps({kk: result[kk] for kk in
                      ('engine', 'exchange', 'bars', 'funding_valid',
                       'pre_registered', 'verdict')}, indent=2, default=str))
    for label in ('base', 'doubled_cost'):
        r = result[label]['raw']
        print(f"{label}: n={r.get('n')} exp={r.get('exp')} pf={r.get('pf')} "
              f"funding_R={result[label]['funding_r_total']} "
              f"port={result[label]['portfolio'].get('return_pct')}%/"
              f"DD{result[label]['portfolio'].get('max_drawdown_pct')}%")
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(result, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0


def _verdict(result):
    """The pre-registered screen, applied mechanically. No discretion."""
    r = result['base']
    raw = r['raw']
    if not raw or not raw.get('n'):
        return 'REJECT (no trades)'
    h1 = (r['first_half'] or {}).get('exp')
    h2 = (r['second_half'] or {}).get('exp')
    reasons = []
    if raw['exp'] <= 0:
        reasons.append('negative expectancy')
    if (raw.get('pf') or 0) < 1.5:
        reasons.append('PF < 1.5')
    if h1 is None or h1 <= 0 or h2 is None or h2 <= 0:
        reasons.append('not positive in both halves')
    if raw['n'] < 30:
        reasons.append('too few trades')
    if result['doubled_cost']['raw'].get('exp', 0) <= 0:
        reasons.append('fails at doubled cost')
    return 'PAPER_CANDIDATE' if not reasons else 'REJECT (' + ', '.join(reasons) + ')'


if __name__ == '__main__':
    sys.exit(main())
