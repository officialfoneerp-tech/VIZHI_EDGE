"""Adaptive root-cause study on identical independent datasets.

Runs the real AdaptiveStrategy on the same 8 instruments, same last 3,000 1h
bars, same funding and execution assumptions on Binance and Gate.io, then
decomposes raw expectancy versus executable portfolio return.

This tool is diagnostic only. It never edits live defaults.

    .venv/bin/python tools/adaptive_root_cause.py --exchange binance
"""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from adaptive_validate import _raws  # noqa: E402
from core.adaptive_strategy import AdaptiveStrategy  # noqa: E402
from core.risk_profiles import portfolio_kwargs, production_profile  # noqa: E402
from momentum_lab import audit_funding  # noqa: E402
from strategy_replay import funding_cost_r, htf_frame, load_funding  # noqa: E402
from strategy_matrix import metrics, replay_pair  # noqa: E402

FEE = 0.0007


def _funded_trades(exchange, bars, pairs, fee):
    raws = _raws(exchange, bars, pairs)
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    model = AdaptiveStrategy(cfg)
    leader = raws.get('BTC/USDT:USDT')
    funding, errors, audits, trades = {}, [], {}, []
    for p, raw in raws.items():
        try:
            start = int(pd.Timestamp(int(raw['ts'].iloc[0]), unit='ms', tz='UTC').timestamp() * 1000)
            end = int(pd.Timestamp(int(raw['ts'].iloc[-1]), unit='ms', tz='UTC').timestamp() * 1000)
            rows = load_funding(p, start, end, venue=exchange)
            if not rows:
                raise ValueError('empty funding')
            audit = audit_funding(p, rows, start, end, venue=exchange)
            audits[p] = audit
            if not audit.get('complete'):
                raise ValueError('funding coverage invalid: ' + '; '.join(audit.get('errors') or []))
            funding[p] = rows
        except Exception as e:
            errors.append(f'{p}: {type(e).__name__}: {str(e)[:160]}')
    for p, raw in raws.items():
        if p not in funding:
            continue
        tr = replay_pair(model, 'adaptive', raw, htf_frame(raw, cfg.get('htf_timeframe', '4h')),
                         leader, cfg, fee, pair=p)
        for t in tr:
            ent = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
            ext = int(pd.Timestamp(t.get('exit_available_dt', t['dt'])).timestamp() * 1000)
            fr = funding_cost_r(t['side'], float(t['entry']), float(t['risk0']),
                                ent, ext, funding[p])
            t['funding_r'] = fr
            t['r'] = float(t['r']) - fr
            trades.append(t)
    candles = {}
    for p, raw in raws.items():
        d = raw.copy()
        d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
        candles[p] = d
    return raws, candles, trades, errors, audits


def _scenario(trades, candles, profile, config=None, include_curve=False, **kw):
    from portfolio_sim import simulate
    default = dict(start_equity=100.0, block_same_pair=True, candles=candles,
                   require_complete_data=True)
    # `config` is required for the production profile: without it the live
    # 3 %/5-slot budget silently degrades to the research default and the
    # "production" label would be false.
    default.update(portfolio_kwargs(profile, config))
    default.update(kw)
    out = simulate(trades, **default)
    result = {k: v for k, v in out.items() if k not in ('trades', 'equity_curve')}
    if include_curve:
        result['_equity_curve'] = out.get('equity_curve') or []
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exchange', choices=('binance', 'gate'), required=True)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--fee', type=float, default=FEE)
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    raws, candles, trades, errors, audits = _funded_trades(
        args.exchange, args.bars, args.pairs, args.fee)
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    raw = metrics(trades)
    live = _scenario(trades, candles, 'production', cfg, include_curve=True)
    baseline = _scenario(trades, candles, 'adaptive_baseline_v1', cfg)
    conservative = _scenario(trades, candles, 'adaptive_conservative_v1', cfg)
    no_guard = _scenario(trades, candles, 'production', cfg,
                         max_drawdown_percent=0.0, daily_loss_limit_percent=0.0)
    scenarios = {
        'production_live_defaults': live,
        'research_baseline_v1': baseline,
        'adaptive_conservative_v1': conservative,
        'no_drawdown_guard_production': no_guard,
        'risk_1pct_max3': _scenario(trades, candles, 'adaptive_baseline_v1',
                                    cfg, risk_pct=1.0, max_open=3),
        'research_baseline_no_dd_guard': _scenario(
            trades, candles, 'adaptive_baseline_v1', cfg,
            max_drawdown_percent=0.0, daily_loss_limit_percent=0.0),
    }
    curve = live.pop('_equity_curve', [])
    breach = next((r for r in curve if r.get('drawdown_pct', 0) >= 15.0), None)
    breach_dt = pd.Timestamp(breach['dt']) if breach else None
    after = ([t for t in trades if breach_dt is not None and
              pd.Timestamp(t['entry_dt']) > breach_dt] if breach_dt else [])
    by_month = {}
    tdf = pd.DataFrame(trades)
    if len(tdf):
        tdf['dt'] = pd.to_datetime(tdf['dt'], utc=True)
        for m, g in tdf.groupby(tdf['dt'].dt.to_period('M')):
            by_month[str(m)] = {'n': len(g), 'win': round(float((g.r > 0).mean() * 100), 3),
                                'exp': round(float(g.r.mean()), 4),
                                'tot': round(float(g.r.sum()), 4)}
    by_pair = {}
    if len(tdf):
        for p, g in tdf.groupby('pair'):
            by_pair[p] = {'n': len(g), 'win': round(float((g.r > 0).mean() * 100), 3),
                          'exp': round(float(g.r.mean()), 4),
                          'tot': round(float(g.r.sum()), 4)}
    by_regime = {}
    if len(tdf) and 'regime' in tdf:
        for reg, g in tdf.groupby('regime'):
            by_regime[str(reg)] = {'n': len(g), 'win': round(float((g.r > 0).mean() * 100), 3),
                                   'exp': round(float(g.r.mean()), 4),
                                   'tot': round(float(g.r.sum()), 4)}
    reasons = dict(Counter(t.get('reason') for t in trades))
    # Correlation / crowding: how many independent pairs fire in the same hour
    # and how much same-side exposure is offered to the risk engine.
    by_entry = {}
    for t in trades:
        key = str(t['entry_dt'])
        by_entry.setdefault(key, []).append(t)
    sizes = [len(x) for x in by_entry.values()]
    simultaneous = max(sizes) if sizes else 0
    same_side_max = 0
    for rows in by_entry.values():
        c = Counter(t['side'] for t in rows)
        same_side_max = max(same_side_max, max(c.values()) if c else 0)
    result = {
        'generated': datetime.now(timezone.utc).isoformat(),
        'engine': 'adaptive', 'product_label': 'Adaptive / Adaptive Pro family',
        'exchange': args.exchange, 'bars': args.bars, 'pairs': list(raws),
        'fee_per_side': args.fee, 'funding_errors': errors,
        'funding_audits': audits, 'funding_valid': not errors,
        'production_profile': production_profile(cfg), 'validation_ok': False,
        'raw': raw,
        'root_cause': {
            'raw_n': raw['n'] if raw else 0,
            'live_closed': live.get('closed'),
            'rejected': live.get('rejected'),
            'first_drawdown_breach': breach,
            'raw_signals_after_breach': len(after),
            'raw_expectancy_after_breach': round(float(pd.Series([t['r'] for t in after]).mean()), 4)
            if after else None,
            'simultaneous_signal_max': simultaneous,
            'same_side_signal_max': same_side_max,
            'entry_clusters': Counter(sizes).most_common(8),
        },
        'scenarios': scenarios,
        'by_month': by_month, 'by_pair': by_pair, 'by_regime': by_regime,
        'reasons': reasons, 'trades': trades,
    }
    result['validation_ok'] = bool(
        not errors and all(a.get('complete') for a in audits.values())
        and all(s.get('validation_ok') for s in scenarios.values()))
    print(json.dumps({k: result[k] for k in
                      ('engine', 'exchange', 'bars', 'funding_valid',
                       'raw', 'root_cause', 'validation_ok')}, indent=2, default=str))
    print('scenarios:')
    for k, v in scenarios.items():
        print(f"  {k:28} closed={v.get('closed'):3} return={v.get('return_pct'):+.2f}% "
              f"dd={v.get('max_drawdown_pct'):.2f}% rejected={v.get('rejected')}")
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(result, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0 if result['validation_ok'] else 2


if __name__ == '__main__':
    sys.exit(main())
