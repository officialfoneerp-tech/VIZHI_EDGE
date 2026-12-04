"""Test Supply & Demand Unified failure conditions on independent data.

The earlier 8p x 5,000 replay showed almost all profit in the down regime and
losses in up/flat. This tool re-runs the REAL unified strategy on independent
Binance and Gate.io candles, then reports raw and portfolio metrics for all
signals and for the pre-registered down-regime-only hypothesis. Nothing is
registered.

    .venv/bin/python tools/sd_unified_extended.py --exchange binance --bars 3000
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

from core.supply_demand_rejection import SupplyDemandRejection  # noqa: E402
from core.supply_demand_unified import SupplyDemandUnified  # noqa: E402
from momentum_lab import audit_funding  # noqa: E402
from strategy_replay import DEFAULT_PAIRS, funding_cost_r, htf_frame, load_funding  # noqa: E402
from strategy_matrix import metrics, replay_pair  # noqa: E402

MANIFEST = '/tmp/ve-extended/manifest.json'
FEE = 0.0007


def _raws(exchange, bars, pairs):
    manifest = json.load(open(MANIFEST))
    avail = {d['pair']: d for d in manifest.get('datasets', [])
             if d.get('exchange') == exchange and d.get('path') and not d.get('error')}
    out = {}
    for pair in DEFAULT_PAIRS[:pairs]:
        d = avail.get(pair)
        if not d:
            continue
        raw = pd.read_csv(d['path']).tail(bars).reset_index(drop=True)
        if len(raw) > 300:
            out[pair] = raw
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exchange', choices=('binance', 'gate'), required=True)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--fee', type=float, default=FEE)
    ap.add_argument('--json', default=None)
    ap.add_argument('--strategy', choices=('unified', 'rejection'),
                    default='unified')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    raws = _raws(args.exchange, args.bars, args.pairs)
    funding, errors, audits = {}, [], {}
    for p, raw in raws.items():
        try:
            start = int(pd.Timestamp(int(raw['ts'].iloc[0]), unit='ms', tz='UTC').timestamp() * 1000)
            end = int(pd.Timestamp(int(raw['ts'].iloc[-1]), unit='ms', tz='UTC').timestamp() * 1000)
            rows = load_funding(p, start, end, venue=args.exchange)
            if not rows:
                raise ValueError('empty funding')
            audit = audit_funding(p, rows, start, end, venue=args.exchange)
            audits[p] = audit
            if not audit.get('complete'):
                raise ValueError('coverage invalid: ' + '; '.join(audit.get('errors') or []))
            funding[p] = rows
        except Exception as e:
            errors.append(f'{p}: {type(e).__name__}: {str(e)[:160]}')
    trades = []
    if args.strategy == 'rejection':
        model = SupplyDemandRejection(cfg)
        strategy_name = 'supply_demand_rejection'
    else:
        model = SupplyDemandUnified(cfg)
        strategy_name = 'supply_demand_unified'
    for pair, raw in raws.items():
        if pair not in funding:
            continue
        try:
            htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
            tr = replay_pair(model, strategy_name, raw, htf, None,
                             cfg, args.fee, pair=pair)
        except Exception:
            continue
        for t in tr:
            ent = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
            ext = int(pd.Timestamp(t.get('exit_available_dt', t['dt'])).timestamp() * 1000)
            fr = funding_cost_r(t['side'], float(t['entry']), float(t['risk0']),
                                ent, ext, funding[pair])
            t['funding_r'] = fr
            t['r'] = float(t['r']) - fr
            trades.append(t)
    down = [t for t in trades if t.get('regime') == 'down']
    from portfolio_sim import simulate
    candles = {}
    for p, raw in raws.items():
        d = raw.copy()
        d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
        candles[p] = d
    def run(rows):
        return simulate(rows, candles=candles, require_complete_data=True,
                        max_drawdown_percent=15.0,
                        daily_loss_limit_percent=10.0)
    all_p = run(trades)
    down_p = run(down)
    result = {'generated': datetime.now(timezone.utc).isoformat(),
              'strategy': strategy_name,
              'exchange': args.exchange, 'bars': args.bars,
              'pairs': list(raws), 'fee_per_side': args.fee,
              'funding_errors': errors, 'funding_audits': audits,
              'funding_valid': bool(not errors and all(
                  a.get('complete') for a in audits.values())),
              'all_raw': metrics(trades), 'down_raw': metrics(down),
              'all_portfolio': {k: v for k, v in all_p.items()
                                if k not in ('trades', 'equity_curve')},
              'down_portfolio': {k: v for k, v in down_p.items()
                                 if k not in ('trades', 'equity_curve')},
              'reasons': {r: sum(1 for t in trades if t['reason'] == r)
                          for r in sorted({t['reason'] for t in trades})},
              'validation_ok': bool(not errors and all_p.get('validation_ok') and
                                    all(a.get('complete') for a in audits.values())),
              'verdict': 'REJECT unless independent down-only evidence survives'}
    print(json.dumps({k: result[k] for k in
                      ('strategy', 'exchange', 'bars', 'funding_valid',
                       'all_raw', 'down_raw', 'validation_ok')}, indent=2, default=str))
    print('all portfolio:', result['all_portfolio'])
    print('down portfolio:', result['down_portfolio'])
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(result, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0 if result['validation_ok'] else 2


if __name__ == '__main__':
    sys.exit(main())
