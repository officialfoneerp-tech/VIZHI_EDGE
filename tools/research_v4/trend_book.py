"""H9 — diversified trend book: crypto (H8) + gold/oil (shipped rule).

Both families are the SAME economic bet (time-series trend) on different
instruments. The question is whether the book's drawdown falls when they are
combined at equal risk, and whether the two return streams are actually
correlated day to day.

Candles are marked at the slowest granularity of the combined book (4h) so no
mark is ever earlier than the bar that produced it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.portfolio_sim import simulate     # noqa: E402
from tools.research_v4 import dataset        # noqa: E402

BAR_SECONDS = 4 * 3600


def _norm(trades):
    for t in trades:
        t.setdefault('dt', t.get('exit_available_dt'))
        if t.get('side') in (1, -1, '1', '-1'):
            t['side'] = 'LONG' if int(t['side']) == 1 else 'SHORT'
    return sorted(trades, key=lambda t: str(t['entry_dt']))


def gold_candles(trades):
    out = {}
    for pair in sorted({t['pair'] for t in trades}):
        venue, symbol = pair.split(':', 1)
        tag = {'binance': 'bin', 'gate': 'gate'}[venue]
        base = symbol.split('/')[0]
        path = f'/tmp/ve-v4/{base}_{tag}_4h_v4.csv'
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path)
        df = df.rename(columns={'c': 'close'})
        out[pair] = df[['ts', 'close']]
    return out


def crypto_candles(trades):
    out = {}
    for pair in sorted({t['pair'] for t in trades}):
        out[pair] = dataset.load_candles('binance', pair)[['ts', 'close']]
    return out


def daily_r(trades):
    s = pd.Series(0.0, index=pd.DatetimeIndex([], tz='UTC'))
    agg = {}
    for t in trades:
        d = pd.Timestamp(t['entry_dt']).floor('D')
        agg[d] = agg.get(d, 0.0) + float(t['r'])
    return pd.Series(agg).sort_index()


def run(crypto_path, gold_path, json_path, equity=1000.0, risk_pct=0.282):
    cdoc = json.load(open(crypto_path))
    gdoc = json.load(open(gold_path))
    crypto = _norm(cdoc['trades'])
    gold = _norm(gdoc['trades'])
    book = _norm(crypto + gold)
    candles = {**crypto_candles(crypto), **gold_candles(gold)}
    res = {'risk_pct': risk_pct, 'n_crypto': len(crypto), 'n_gold': len(gold)}
    ladder = [(4.0, 0.75), (6.0, 0.50), (8.0, 0.25), (10.0, 0.10)]
    for label, trades in (('crypto_only', crypto), ('gold_only', gold),
                          ('combined', book)):
        out = simulate(trades, start_equity=equity, candles=candles,
                       bar_seconds=BAR_SECONDS, risk_pct=risk_pct, max_open=5,
                       max_total_stop_risk_pct=10.0, max_drawdown_percent=0.0,
                       daily_loss_limit_percent=0.0, leverage=10.0,
                       max_margin_per_trade_pct=30.0, min_notional=5.0,
                       block_same_pair=True, require_complete_data=True)
        out_guard = simulate(trades, start_equity=equity, candles=candles,
                             bar_seconds=BAR_SECONDS, risk_pct=risk_pct, max_open=5,
                             max_total_stop_risk_pct=10.0, max_drawdown_percent=10.0,
                             daily_loss_limit_percent=10.0, leverage=10.0,
                             max_margin_per_trade_pct=30.0, min_notional=5.0,
                             block_same_pair=True, correlation_limit=0.8,
                             require_complete_data=True)
        out_ladder = simulate(trades, start_equity=equity, candles=candles,
                              bar_seconds=BAR_SECONDS, risk_pct=risk_pct, max_open=5,
                              max_total_stop_risk_pct=10.0, max_drawdown_percent=0.0,
                              daily_loss_limit_percent=10.0, leverage=10.0,
                              max_margin_per_trade_pct=30.0, min_notional=5.0,
                              block_same_pair=True, correlation_limit=0.8,
                              derisk_schedule=ladder, require_complete_data=True)
        res[label] = {
            'no_brake': {'closed': out['closed'], 'return_pct': out['return_pct'],
                         'max_drawdown_pct': out['max_drawdown_pct'],
                         'pf': out['dollar_metrics']['pf']},
            'risk_ladder_10dd': {
                'closed': out_ladder['closed'], 'return_pct': out_ladder['return_pct'],
                'max_drawdown_pct': out_ladder['max_drawdown_pct'],
                'pf': out_ladder['dollar_metrics']['pf'],
                'rejected': {k: v for k, v in out_ladder['rejected'].items() if v}},
            'correlation_guard_10dd': {
                'closed': out_guard['closed'], 'return_pct': out_guard['return_pct'],
                'max_drawdown_pct': out_guard['max_drawdown_pct'],
                'pf': out_guard['dollar_metrics']['pf'],
                'rejected': {k: v for k, v in out_guard['rejected'].items() if v}},
        }
    a, b = daily_r(crypto), daily_r(gold)
    joined = pd.concat([a.rename('crypto'), b.rename('gold')], axis=1).fillna(0.0)
    if len(joined) > 30:
        res['daily_correlation'] = round(float(joined['crypto'].corr(joined['gold'])), 4)
        res['monthly_correlation'] = round(float(
            joined.resample('ME').sum()['crypto'].corr(
                joined.resample('ME').sum()['gold'])), 4) if hasattr(
            joined.resample('ME'), 'sum') else None
    else:
        res['daily_correlation'] = None
    if json_path:
        os.makedirs(os.path.dirname(json_path), exist_ok=True)
        json.dump(res, open(json_path, 'w'), indent=2, default=str)
    print(json.dumps(res, indent=2, default=str)[:3000])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--crypto', default='docs/research_v4/evidence/crypto_trend_v4.json')
    ap.add_argument('--gold', default='docs/research_v4/evidence/gold_oil_v4.json')
    ap.add_argument('--json', default='docs/research_v4/evidence/trend_book_v4.json')
    ap.add_argument('--risk-pct', type=float, default=0.282)
    args = ap.parse_args()
    run(args.crypto, args.gold, args.json, risk_pct=args.risk_pct)


if __name__ == '__main__':
    main()
