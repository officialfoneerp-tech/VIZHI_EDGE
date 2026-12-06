"""Regime-aware multi-strategy research framework.

Regimes are classified from the CLOSED 4h bar only:
    breakout  : close beyond the prior 20-bar range with above-average volume
    pullback  : established trend, price near EMA20, RSI not extreme
    trend     : ADX >= 20 and EMA50/EMA200 separated in the same direction
    range     : ADX < 20 and 20-bar width <= 6 ATR
    uncertain : everything else

Candidates (three, declared before the unseen read):
    C1 range_meanrev   : RSI/Bollinger reversion inside a range
    C2 trend_pullback  : continuation entry on an EMA20 pullback in a trend
    C3 regime_router   : C1 in ranges, C2 in trends/pullbacks, stand down
                         in breakout/uncertain

    python -m tools.research_v4.regime_framework --set development --json ...
    python -m tools.research_v4.regime_framework --set unseen --json ...
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from gold_oil_lab import indicators                       # noqa: E402
from tools.research_v4 import dataset, analyze             # noqa: E402
from tools.research_v4.crypto_trend import (TF, _atr, funding_covers,  # noqa: E402
                                            resample_4h)
from tools.research_v4.replay import execution_costs      # noqa: E402
from tools.strategy_replay import funding_cost_r, DEFAULT_PAIRS  # noqa: E402
from tools.portfolio_sim import simulate as portfolio_sim  # noqa: E402
from tools.research_v4.windows import WINDOWS  # noqa: E402

CORE = DEFAULT_PAIRS[:8]
UNSEEN = ['ETC/USDT:USDT', 'XLM/USDT:USDT', 'FIL/USDT:USDT', 'UNI/USDT:USDT',
          'THETA/USDT:USDT', 'VET/USDT:USDT', 'SAND/USDT:USDT',
          'MANA/USDT:USDT', 'RUNE/USDT:USDT']
UNSEEN_TAG = 'regime_pre2022'
UNSEEN2 = ['ALGO/USDT:USDT', 'XTZ/USDT:USDT', 'EGLD/USDT:USDT', 'ONE/USDT:USDT',
           'ZIL/USDT:USDT', 'CRV/USDT:USDT', 'COMP/USDT:USDT', 'SNX/USDT:USDT',
           'IOTA/USDT:USDT']
UNSEEN2_TAG = 'regime2_pre2022'
RISK_STOP_ATR = 1.5
MEANREV_MAX_BARS = 18
PULLBACK_MAX_BARS = 30
RISK_PCT = 0.5


def _state(pair, tag=''):
    raw = dataset.load_candles('binance', pair, tag=tag)
    df = resample_4h(raw)
    d = indicators(df)
    import ta
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    funding, _ = dataset.fetch_funding('binance', pair, int(d.ts.iloc[0]),
                                       int(d.ts.iloc[-1]) + TF * 3600000, tag=tag)
    return raw, d, funding


def classify(d, i):
    """Causal regime label and a 0..1 confidence score."""
    c = float(d['c'].iloc[i])
    atr = float(d['atr'].iloc[i])
    adx = float(d['adx'].iloc[i])
    e20, e50, e200 = (float(d['ema20'].iloc[i]), float(d['ema50'].iloc[i]),
                      float(d['ema200'].iloc[i]))
    hi, lo = float(d['dc20h'].iloc[i]), float(d['dc20l'].iloc[i])
    rsi = float(d['rsi'].iloc[i])
    vr = float(d['vol_ratio'].iloc[i]) if pd.notna(d['vol_ratio'].iloc[i]) else 1.0
    width = hi - lo
    if atr <= 0 or c <= 0:
        return 'uncertain', 0.0
    if c > hi and vr >= 1.0:
        return 'breakout', round(min(1.0, max(0.0, (adx - 15) / 25)), 3)
    if c < lo and vr >= 1.0:
        return 'breakout', round(min(1.0, max(0.0, (adx - 15) / 25)), 3)
    up = e50 > e200
    down = e50 < e200
    trend_up = up and c > e50 and adx >= 20
    trend_down = down and c < e50 and adx >= 20
    near20 = abs(c - e20) <= 0.5 * atr
    if trend_up and near20 and 40 <= rsi <= 68:
        conf = 0.6 * min(1.0, max(0.0, (adx - 18) / 22)) + \
               0.4 * min(1.0, abs(e50 - e200) / (3 * atr))
        return 'pullback', round(conf, 3)
    if trend_down and near20 and 32 <= rsi <= 60:
        conf = 0.6 * min(1.0, max(0.0, (adx - 18) / 22)) + \
               0.4 * min(1.0, abs(e50 - e200) / (3 * atr))
        return 'pullback', round(conf, 3)
    if trend_up or trend_down:
        conf = 0.6 * min(1.0, max(0.0, (adx - 18) / 22)) + \
               0.4 * min(1.0, abs(e50 - e200) / (3 * atr))
        return 'trend', round(conf, 3)
    if adx < 20 and width <= 6 * atr:
        conf = 0.6 * max(0.0, (20 - adx) / 20) + \
               0.4 * max(0.0, (6 * atr - width) / (6 * atr))
        return 'range', round(conf, 3)
    return 'uncertain', 0.0


def _signal(strategy, d, i, regime):
    c = float(d['c'].iloc[i])
    atr = float(d['atr'].iloc[i])
    rsi = float(d['rsi'].iloc[i])
    e20, e50 = float(d['ema20'].iloc[i]), float(d['ema50'].iloc[i])
    sma = float(d['sma20'].iloc[i])
    std = float(d['std20'].iloc[i]) if pd.notna(d['std20'].iloc[i]) else 0.0
    if strategy == 'range_meanrev':
        if regime != 'range' or std <= 0 or atr <= 0:
            return None
        if rsi <= 32 and c <= sma - 1.5 * std:
            return 'LONG', 1.5 * atr, sma, 'RANGE_MEANREV'
        if rsi >= 68 and c >= sma + 1.5 * std:
            return 'SHORT', 1.5 * atr, sma, 'RANGE_MEANREV'
        return None
    if strategy == 'trend_pullback':
        if regime not in ('trend', 'pullback'):
            return None
        up = e50 > float(d['ema200'].iloc[i])
        down = e50 < float(d['ema200'].iloc[i])
        if up and c <= e20 + 0.25 * atr and c >= e50 - 0.75 * atr and rsi >= 38:
            return 'LONG', 1.5 * atr, None, 'TREND_PULLBACK'
        if down and c >= e20 - 0.25 * atr and c <= e50 + 0.75 * atr and rsi <= 62:
            return 'SHORT', 1.5 * atr, None, 'TREND_PULLBACK'
    return None


def simulate_pair(pair, strategy, tag='', variant='base'):
    raw, d, funding = _state(pair, tag)
    n = len(d)
    rows = []
    i = 210
    while i < n - 1:
        regime, rconf = classify(d, i)
        sig = _signal(strategy, d, i, regime)
        if not sig:
            i += 1
            continue
        if strategy == 'trend_pullback' and variant in ('adx_cap', 'adx_cap35'):
            cap = 30.0 if variant == 'adx_cap' else 35.0
            if float(d['adx'].iloc[i]) > cap:
                i += 1
                continue
        side_s, dist, fixed_target, mode = sig
        side = 1 if side_s == 'LONG' else -1
        entry = float(d['o'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.15:
            i += 1
            continue
        target = fixed_target if fixed_target is not None else entry + side * 3.0 * risk0
        if (side == 1 and target <= entry) or (side == -1 and target >= entry):
            i += 1
            continue
        max_bars = MEANREV_MAX_BARS if strategy == 'range_meanrev' else PULLBACK_MAX_BARS
        exit_px = exit_i = why = None
        be_done = False
        for j in range(i + 1, n):
            op, hi, lo = (float(d['o'].iloc[j]), float(d['h'].iloc[j]),
                          float(d['l'].iloc[j]))
            if (op <= stop) if side == 1 else (op >= stop):
                exit_px, exit_i, why = op, j, 'Stop Loss'
                break
            if (op >= target) if side == 1 else (op <= target):
                exit_px, exit_i, why = op, j, 'Take Profit'
                break
            if (lo <= stop) if side == 1 else (hi >= stop):
                exit_px, exit_i, why = stop, j, 'Stop Loss'
                break
            if (hi >= target) if side == 1 else (lo <= target):
                exit_px, exit_i, why = target, j, 'Take Profit'
                break
            if variant == 'be_1r' and not be_done:
                one_r = entry + side * risk0
                if (hi >= one_r) if side == 1 else (lo <= one_r):
                    stop = entry
                    be_done = True
            if j - i >= max_bars:
                exit_px, exit_i, why = float(d['c'].iloc[j]), j, 'Time'
                break
        if exit_px is None:
            exit_i = n - 1
            exit_px, why = float(d['c'].iloc[exit_i]), 'End of Data'
        entry_dt = pd.Timestamp(d['dt'].iloc[i + 1])
        exit_dt = pd.Timestamp(d['dt'].iloc[exit_i]) + pd.Timedelta(hours=TF)
        entry_ms = int(entry_dt.timestamp() * 1000)
        exit_ms = int(exit_dt.timestamp() * 1000)
        if not funding_covers(funding, entry_ms, exit_ms):
            i = exit_i + 1
            continue
        hour_vol = float(d['v'].iloc[i]) * float(d['c'].iloc[i]) / TF
        costs = execution_costs(pair, entry, exit_px, risk0 / entry, hour_vol,
                                1000.0, RISK_PCT, entry_is_maker=False,
                                exit_is_maker=(why == 'Take Profit'),
                                venue='binance')
        fr = funding_cost_r(side_s, entry, risk0, entry_ms, exit_ms, funding)
        r_gross = side * (exit_px - entry) / risk0
        rows.append({
            'pair': pair, 'strategy': strategy, 'side': side_s, 'entry': entry,
            'exit': exit_px, 'risk0': risk0, 'r': r_gross - costs['cost_r'] - fr,
            'r_gross': r_gross, 'cost_r': costs['cost_r'],
            'funding_r': fr, 'reason': why, 'regime': regime,
            'regime_conf': rconf, 'mode': mode,
            'adx': round(float(d['adx'].iloc[i]), 2),
            'atr_pct': round(float(d['atr'].iloc[i]) / float(d['c'].iloc[i]), 5),
            'vol_ratio': round(float(d['vol_ratio'].iloc[i]), 3)
            if pd.notna(d['vol_ratio'].iloc[i]) else 1.0,
            'rsi': round(float(d['rsi'].iloc[i]), 2),
            'entry_dt': str(entry_dt), 'exit_available_dt': str(exit_dt),
            'dt': str(exit_dt),
        })
        i = exit_i + 1
    return rows


def _monthly(trades, candles):
    if not trades:
        return {'months': 0, 'win_months': 0, 'losing_months': 0,
                'monthly_win_pct': None}
    res = portfolio_sim(trades, start_equity=1000.0, risk_pct=RISK_PCT,
                        max_open=5, max_total_stop_risk_pct=10.0,
                        max_drawdown_percent=0.0, candles=candles,
                        require_complete_data=True)
    # Monthly return is portfolio equity, not raw trade R. A month with no
    # closed trade is a FLAT month and stays in the denominator.
    curve = [(pd.Timestamp(x['dt']), float(x['equity']))
             for x in res.get('equity_curve', [])]
    if not curve:
        return {'months': 0, 'win_months': 0, 'losing_months': 0,
                'flat_months': 0, 'monthly_win_pct': None, 'portfolio': res}
    idx = pd.DatetimeIndex([t for t, _ in curve])
    eq = pd.Series([e for _, e in curve], index=idx)
    me = eq.resample('ME').last().dropna()
    first_month = pd.Timestamp(min(r['entry_dt'] for r in trades)).tz_convert('UTC').to_period('M').to_timestamp('M').tz_localize('UTC')
    last_month = pd.Timestamp(max(r['exit_available_dt'] for r in trades)).tz_convert('UTC').to_period('M').to_timestamp('M').tz_localize('UTC')
    me = me[me.index <= last_month]
    all_months = pd.date_range(first_month, last_month, freq='ME')
    me = me.reindex(all_months).ffill().fillna(1000.0)
    prev = me.shift(1)
    prev.iloc[0] = 1000.0
    ret = (me / prev - 1.0).fillna(0.0)
    return {
        'months': int(len(ret)), 'win_months': int((ret > 1e-12).sum()),
        'losing_months': int((ret < -1e-12).sum()),
        'flat_months': int((ret.abs() <= 1e-12).sum()),
        'monthly_win_pct': round(float((ret > 1e-12).mean() * 100), 2) if len(ret) else None,
        'portfolio': {'return_pct': res['return_pct'],
                      'max_drawdown_pct': res['max_drawdown_pct'],
                      'pf': res['dollar_metrics']['pf'],
                      'closed': res['closed'], 'validation_ok': res['validation_ok']},
        'monthly_returns_pct': {str(k.date()): round(float(v * 100), 2)
                                for k, v in ret.items()},
    }


def evaluate(rows, candles):
    m = analyze.metrics(rows)
    months = _monthly(rows, candles)
    costs = float(np.mean([r['cost_r'] for r in rows])) if rows else None
    if rows:
        span = (pd.Timestamp(max(r['entry_dt'] for r in rows)) -
                pd.Timestamp(min(r['entry_dt'] for r in rows))).days / 30.44
    else:
        span = 1.0
    return {**m, 'monthly': months,
            'avg_cost_r': round(costs, 4) if costs is not None else None,
            'trades_per_pair_month': round(len(rows) / max(1, len({r['pair'] for r in rows})) / max(1.0, span), 3)}


# ---------------------------------------------------------------- confidence
FEATURES = ('regime_conf', 'adx', 'atr_pct', 'vol_ratio', 'rsi_dist')


def _features(r):
    return [min(1.0, max(0.0, r['regime_conf'])),
            min(1.0, r.get('adx', 0) / 50.0),
            min(1.0, r.get('atr_pct', 0) * 100),
            min(2.0, r.get('vol_ratio', 1) or 1),
            min(1.0, abs(r.get('rsi', 50) - 50) / 50)]


def fit_logistic(rows):
    X = np.array([_features(r) for r in rows], dtype=float)
    y = np.array([1.0 if r['r'] > 0 else 0.0 for r in rows])
    mu, sd = X.mean(axis=0), X.std(axis=0)
    sd[sd == 0] = 1.0
    Z = (X - mu) / sd
    w = np.zeros(Z.shape[1]); b = 0.0
    for _ in range(600):
        p = 1 / (1 + np.exp(-(Z @ w + b)))
        grad = Z.T @ (p - y) / len(y) + 0.01 * w
        w -= 0.15 * grad
        b -= 0.15 * float((p - y).mean())
    return {'w': w.tolist(), 'b': b, 'mu': mu.tolist(), 'sd': sd.tolist()}


def predict(model, rows):
    X = np.array([_features(r) for r in rows], dtype=float)
    Z = (X - np.array(model['mu'])) / np.array(model['sd'])
    p = 1 / (1 + np.exp(-(Z @ np.array(model['w']) + model['b'])))
    return p.tolist()


def calibration(train, test, label):
    if len(train) < 40 or len(test) < 30:
        return {'label': label, 'status': 'INSUFFICIENT'}
    model = fit_logistic(train)
    p_train = np.array(predict(model, train))
    p_test = np.array(predict(model, test))
    y_train = np.array([r['r'] > 0 for r in train])
    y_test = np.array([r['r'] > 0 for r in test])
    brier = float(np.mean((p_test - y_test) ** 2))
    bins = np.quantile(p_train, [0, .33, .66, 1.0])
    table = []
    for lo, hi in zip(bins[:-1], bins[1:]):
        sel = (p_test >= lo) & (p_test <= hi)
        if sel.any():
            table.append({'p_low': round(float(lo), 3), 'p_high': round(float(hi), 3),
                          'n': int(sel.sum()), 'actual_win_pct': round(float(y_test[sel].mean() * 100), 1),
                          'mean_pred_pct': round(float(p_test[sel].mean() * 100), 1)})
    top = np.argsort(p_test)[-max(1, len(p_test) // 2):]
    return {'label': label, 'status': 'OK', 'brier': round(brier, 4),
            'base_win_pct': round(float(y_test.mean() * 100), 1),
            'calibration': table,
            'top_half_win_pct': round(float(y_test[top].mean() * 100), 1),
            'top_half_total_r': round(float(sum(r['r'] for i, r in enumerate(test) if i in set(top))), 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--set', choices=('development', 'unseen', 'unseen2'), required=True)
    ap.add_argument('--variant', default='base',
                    choices=('base', 'adx_cap', 'adx_cap35', 'be_1r'))
    ap.add_argument('--json', required=True)
    args = ap.parse_args()
    pairs = (CORE if args.set == 'development' else
             UNSEEN if args.set == 'unseen' else UNSEEN2)
    tag = ('' if args.set == 'development' else
           UNSEEN_TAG if args.set == 'unseen' else UNSEEN2_TAG)
    out = {'set': args.set, 'pairs': pairs, 'variant': args.variant,
           'regime_definition': 'closed 4h bar; ADX/EMA/Donchian',
           'candidates': ['range_meanrev', 'trend_pullback', 'regime_router'], 'results': {}}
    raw_by_pair, d_by_pair = {}, {}
    for p in pairs:
        raw, d, _fund = _state(p, tag)
        raw_by_pair[p] = raw; d_by_pair[p] = d
    def in_scope(rows):
        if args.set != 'development':
            return rows
        a, b = WINDOWS['development']
        return [r for r in rows
                if pd.Timestamp(a) <= pd.Timestamp(r['entry_dt']) < pd.Timestamp(b)
                and pd.Timestamp(a) <= pd.Timestamp(r['exit_available_dt']) < pd.Timestamp(b)]
    for strat in ('range_meanrev', 'trend_pullback'):
        rows = []
        for p in pairs:
            rows.extend(in_scope(simulate_pair(p, strat, tag, variant=args.variant)))
        out['results'][strat] = evaluate(rows, raw_by_pair)
        out['results'][strat]['trades'] = rows
    # Router: one position per instrument. C1 and C2 can both be open on the
    # same pair when the regime changes; the later entry is skipped until the
    # earlier position has exited.
    router = (out['results']['range_meanrev'].get('trades', []) +
              out['results']['trend_pullback'].get('trades', []))
    router.sort(key=lambda r: r['entry_dt'])
    owned, selected, skipped = {}, [], 0
    for r in router:
        if r['pair'] in owned and pd.Timestamp(r['entry_dt']) < owned[r['pair']]:
            skipped += 1
            continue
        selected.append(r)
        owned[r['pair']] = pd.Timestamp(r['exit_available_dt'])
    out['results']['regime_router'] = evaluate(selected, raw_by_pair)
    out['results']['regime_router']['trades'] = selected
    out['results']['regime_router']['overlap_skipped'] = skipped
    # confidence calibration: train on development, test on unseen (or vice versa)
    dev = json.load(open('docs/research_v4/evidence/regime_dev_trades.json')) \
        if args.set == 'unseen' and os.path.exists('docs/research_v4/evidence/regime_dev_trades.json') else None
    out['calibration'] = None
    if args.set == 'development':
        json.dump([r for s in ('range_meanrev', 'trend_pullback')
                   for r in out['results'][s]['trades']],
                  open('docs/research_v4/evidence/regime_dev_trades.json', 'w'), indent=2, default=str)
    elif dev:
        train = dev
        test = router
        out['calibration'] = calibration(train, test, 'development→unseen')
    for name in ('range_meanrev', 'trend_pullback', 'regime_router'):
        r = out['results'][name]
        print(f'{args.set:12} {name:15} n={r["n"]:4d} PF={r["pf"]} exp={r["expectancy_r"]:+.3f} '
              f'R={r["total_r"]:+.1f} win={r["win_pct"]}% months={r["monthly"]["months"]} '
              f'mwin={r["monthly"]["monthly_win_pct"]}%')
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json)


if __name__ == '__main__':
    main()
