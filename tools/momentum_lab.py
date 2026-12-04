"""Bounded momentum / exit research on real 1h candles.

This is research only. It never registers, routes or promotes a strategy.

Execution model
---------------
* Signals are read from a CLOSED bar. Entry is the NEXT bar open.
* Position risk is ATR at the SIGNAL close, never the future entry candle.
* Stops are real OHLC stop orders: intrabar high/low is checked, a gap through
  the stop fills at the open, and the stop is checked before any target on the
  same bar. No bar is allowed to provide both the signal and the fill.
* Each hypothesis has its own pre-registered exit because the economic reason
  differs: time-series trends use a wide ATR trail and a multi-day time stop;
  cross-sectional rebalances use a 7-day time exit; range reversion exits at
  the mean; volatility expansion uses a tighter ATR trail.
* 0.07 %/side and actual funding settlements are charged.

    .venv/bin/python tools/momentum_lab.py --pairs 8 --bars 3000 --cached
"""
import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from strategy_replay import DEFAULT_PAIRS, load_cached, load_funding, funding_cost_r  # noqa: E402
from strategy_matrix import metrics  # noqa: E402

FEE = 0.0007
LOOKBACK = 168          # 7 days of 1h bars
ATR_WINDOW = 24
REBALANCE = 168         # 7 days
STOP_ATR = 1.5

# Pre-registered, strategy-specific policies. These were fixed before the
# extended results were read; they are not swept here.
POLICIES = {
    'M1_time_series': {'stop_atr': 1.5, 'trail_atr': 3.0, 'max_bars': 168},
    'M2_cross_sectional': {'stop_atr': 2.0, 'trail_atr': None, 'max_bars': 168},
    'M3_rank_plus_trend': {'stop_atr': 2.0, 'trail_atr': 2.5, 'max_bars': 168},
    'H4_range_reversion': {'stop_atr': 1.5, 'trail_atr': None,
                           'max_bars': 72, 'mean_ema': 'ema20'},
    'H5_vol_expansion': {'stop_atr': 1.5, 'trail_atr': 2.0, 'max_bars': 120},
    'Benchmark_always_long': {'stop_atr': 2.0, 'trail_atr': None,
                              'max_bars': 168},
}


def _frame(raw):
    d = raw.copy()
    d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.sort_values('timestamp').reset_index(drop=True)
    c = d['close'].astype(float)
    h, l = d['high'].astype(float), d['low'].astype(float)
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    d['atr'] = tr.rolling(ATR_WINDOW).mean()
    d['ema'] = c.ewm(span=200, adjust=False).mean()
    d['ema20'] = c.ewm(span=20, adjust=False).mean()
    d['ret'] = c.pct_change(LOOKBACK)
    d['next_open'] = d['open'].astype(float).shift(-1)
    d['hh24'] = h.rolling(24).max().shift(1)
    d['ll24'] = l.rolling(24).min().shift(1)
    d['atr_rank'] = d['atr'].rolling(200).apply(
        lambda s: float((s[-1] >= s).mean()), raw=True)
    return d


def _trade(signal_row, entry_row, exit_row, side, fee=FEE):
    """Compatibility helper: risk distance from the signal bar only."""
    ent = float(entry_row['open'])
    ex = float(exit_row['open'])
    risk = max(float(signal_row['atr']) * STOP_ATR, ent * 1e-6)
    gross = (ex - ent) / risk * (1 if side == 'LONG' else -1)
    fee_r = (ent + ex) * fee / risk
    ent_ts = entry_row['timestamp'] if 'timestamp' in entry_row else entry_row.name
    out_ts = exit_row['timestamp'] if 'timestamp' in exit_row else exit_row.name
    return {'side': side, 'entry': ent, 'exit': ex, 'r': gross - fee_r,
            'risk0': risk, 'entry_dt': str(ent_ts), 'dt': str(out_ts),
            'bars': 0}


def _simulate_position(d, signal_i, entry_i, side, policy, fee=FEE, pair='PAIR'):
    """Execute one position against real OHLC after a next-bar-open entry.

    The signal bar supplies ATR. The entry bar is checked for the stop but not
    for the target, matching a market/limit fill partway through a bar. From
    the next bar onward, a stop gap fills at the open, otherwise at the stop;
    the stop wins if stop and target are both touched.
    """
    srow = d.iloc[signal_i]
    erow = d.iloc[entry_i]
    ent = float(erow['open'])
    atr = float(srow['atr'])
    if not (math.isfinite(ent) and math.isfinite(atr) and ent > 0 and atr > 0):
        return None
    d0 = 1.0 if side == 'LONG' else -1.0
    stop0 = ent - d0 * float(policy['stop_atr']) * atr
    risk0 = abs(ent - stop0)
    if risk0 <= 0:
        return None
    stop = stop0
    best = ent
    trail_atr = policy.get('trail_atr')
    mean_ema = policy.get('mean_ema')
    max_bars = int(policy.get('max_bars') or 168)
    target_atr = policy.get('target_atr')

    def finish(j, px, why):
        gross = (px - ent) * d0 * 1.0
        fees = (ent + px) * fee
        t = {'side': side, 'entry': ent, 'exit': float(px),
             'r': (gross - fees) / risk0, 'risk0': risk0,
             'entry_dt': str(erow['timestamp']),
             'dt': str(d.iloc[j]['timestamp']),
             'exit_available_dt': str(pd.Timestamp(d.iloc[j]['timestamp']) +
                                      pd.Timedelta(seconds=3600)),
             'exit_bar_dt': str(d.iloc[j]['timestamp']), 'bars': int(j - entry_i),
             'reason': why, 'pair': pair, 'signal_i': int(signal_i),
             'entry_i': int(entry_i), 'stop0': stop0, 'stop_final': stop,
             'be': False, 'funding_r': 0.0}
        return t

    # Entry bar: a resting stop can be hit after the fill, but a target is not
    # credited on the fill bar. A gap through the stop fills at the open.
    j = entry_i
    bar = d.iloc[j]
    op, hi, lo, cl = (float(bar['open']), float(bar['high']),
                      float(bar['low']), float(bar['close']))
    if side == 'LONG':
        if op <= stop:
            return finish(j, op, 'Stop Loss')
        if lo <= stop:
            return finish(j, stop, 'Stop Loss')
    else:
        if op >= stop:
            return finish(j, op, 'Stop Loss')
        if hi >= stop:
            return finish(j, stop, 'Stop Loss')

    for j in range(entry_i + 1, len(d)):
        bar = d.iloc[j]
        op, hi, lo, cl = (float(bar['open']), float(bar['high']),
                          float(bar['low']), float(bar['close']))
        if not all(math.isfinite(x) for x in (op, hi, lo, cl)):
            break
        # Stops before targets, and gaps before intrabar touches.
        if side == 'LONG':
            if op <= stop:
                return finish(j, op, 'Stop Loss')
            if lo <= stop:
                return finish(j, stop, 'Stop Loss')
        else:
            if op >= stop:
                return finish(j, op, 'Stop Loss')
            if hi >= stop:
                return finish(j, stop, 'Stop Loss')

        if target_atr is not None:
            target = ent + d0 * float(target_atr) * atr
            if side == 'LONG':
                if op >= target:
                    return finish(j, op, 'Take Profit')
                if hi >= target:
                    return finish(j, target, 'Take Profit')
            else:
                if op <= target:
                    return finish(j, op, 'Take Profit')
                if lo <= target:
                    return finish(j, target, 'Take Profit')

        if mean_ema:
            mean = float(bar[mean_ema])
            if math.isfinite(mean):
                if side == 'LONG' and cl >= mean:
                    return finish(j, cl, 'Mean Exit')
                if side == 'SHORT' and cl <= mean:
                    return finish(j, cl, 'Mean Exit')

        if j - entry_i >= max_bars:
            return finish(j, cl, 'Time Exit')

        # Amend the trail only after this bar closes; it applies to the next
        # bar, so the current high/low cannot set and hit the same stop.
        if trail_atr is not None and math.isfinite(float(bar['atr'])):
            if side == 'LONG':
                best = max(best, hi)
                stop = max(stop, best - float(trail_atr) * float(bar['atr']))
            else:
                best = min(best, lo)
                stop = min(stop, best + float(trail_atr) * float(bar['atr']))

    if len(d) > entry_i:
        return finish(len(d) - 1, float(d.iloc[-1]['close']), 'Data End')
    return None


def _trade_at(d, i, side, policy, fee=FEE, pair='PAIR'):
    if i + 1 >= len(d):
        return None
    return _simulate_position(d, i, i + 1, side, policy, fee=fee, pair=pair)


def m1(frames):
    out = []
    p = POLICIES['M1_time_series']
    for pair, d in frames.items():
        for i in range(220, len(d) - 1):
            row = d.iloc[i]
            need = ('atr', 'ema', 'ret')
            if not all(math.isfinite(float(row[k])) for k in need):
                continue
            if row['close'] > row['ema'] and row['ret'] > 0:
                side = 'LONG'
            elif row['close'] < row['ema'] and row['ret'] < 0:
                side = 'SHORT'
            else:
                continue
            t = _trade_at(d, i, side, p, pair=pair)
            if t:
                out.append(t)
    return out


def _cross_section(frames, name, trend_filter=False):
    out = []
    p = POLICIES[name]
    pairs = sorted(frames)
    idx = {x: frames[x].set_index('timestamp') for x in pairs}
    all_ts = sorted(set().union(*[set(v.index) for v in idx.values()]))
    for k in range(220, len(all_ts) - 1, REBALANCE):
        now = all_ts[k]
        ranked = []
        for x in pairs:
            v = idx[x]
            if now not in v.index:
                continue
            row = v.loc[now]
            if math.isfinite(float(row['ret'])):
                ranked.append((float(row['ret']), x))
        if len(ranked) < 8:
            continue
        ranked.sort()
        picks = [(ranked[0][1], 'SHORT'), (ranked[1][1], 'SHORT'),
                 (ranked[-1][1], 'LONG'), (ranked[-2][1], 'LONG')]
        for x, side in picks:
            v = idx[x]
            if now not in v.index:
                continue
            row = v.loc[now]
            if trend_filter:
                trend_long = row['close'] > row['ema'] and row['ret'] > 0
                trend_short = row['close'] < row['ema'] and row['ret'] < 0
                if (side == 'LONG' and not trend_long) or \
                        (side == 'SHORT' and not trend_short):
                    continue
            i = int(v.index.get_loc(now))
            t = _trade_at(frames[x], i, side, p, pair=x)
            if t:
                out.append(t)
    return out


def m2(frames):
    """7-day cross-sectional long/short; the 168-bar rebalance is the exit."""
    return _cross_section(frames, 'M2_cross_sectional')


def m3(frames):
    """M2 ranking plus own 7-day trend confirmation, with a 2.5 ATR trail."""
    return _cross_section(frames, 'M3_rank_plus_trend', trend_filter=True)


def h4_range_reversion(frames):
    """Fade a >2 ATR stretch from EMA20 in a range; exit at EMA20 or 72h."""
    out = []
    p = POLICIES['H4_range_reversion']
    for pair, d in frames.items():
        for i in range(240, len(d) - 1):
            row = d.iloc[i]
            need = ('atr', 'ema', 'ema20', 'close')
            if not all(math.isfinite(float(row[k])) for k in need):
                continue
            if abs(float(row['close']) - float(row['ema'])) > float(row['atr']):
                continue
            if row['close'] < row['ema20'] - 2.0 * row['atr']:
                side = 'LONG'
            elif row['close'] > row['ema20'] + 2.0 * row['atr']:
                side = 'SHORT'
            else:
                continue
            t = _trade_at(d, i, side, p, pair=pair)
            if t:
                out.append(t)
    return out


def h5_vol_expansion(frames):
    """Volatility contraction then a 24-bar breakout; 2 ATR trail, max 120h."""
    out = []
    p = POLICIES['H5_vol_expansion']
    for pair, d in frames.items():
        for i in range(240, len(d) - 1):
            row = d.iloc[i]
            need = ('atr', 'atr_rank', 'hh24', 'll24')
            if not all(math.isfinite(float(row[k])) for k in need):
                continue
            if float(row['atr_rank']) > 0.35:
                continue
            if row['close'] > row['hh24']:
                side = 'LONG'
            elif row['close'] < row['ll24']:
                side = 'SHORT'
            else:
                continue
            t = _trade_at(d, i, side, p, pair=pair)
            if t:
                out.append(t)
    return out


def benchmark_always_long(frames):
    """Simple long-only benchmark: one long per pair every 7 days, same costs."""
    out = []
    p = POLICIES['Benchmark_always_long']
    for pair, d in frames.items():
        for i in range(220, len(d) - 1, REBALANCE):
            if not math.isfinite(float(d.iloc[i]['atr'])):
                continue
            t = _trade_at(d, i, 'LONG', p, pair=pair)
            if t:
                out.append(t)
    return out


def buy_hold(frames):
    """Equal-weight buy-and-hold reference, no stop, costs not double-counted."""
    rows = []
    for pair, d in frames.items():
        if len(d) < 2:
            continue
        a, b = float(d.iloc[0]['close']), float(d.iloc[-1]['close'])
        if a > 0:
            rows.append({'pair': pair, 'return_pct': (b / a - 1) * 100.0})
    if not rows:
        return None
    return {'pairs': rows,
            'equal_weight_return_pct': round(sum(x['return_pct'] for x in rows) / len(rows), 3)}


def audit_funding(pair, events, first_ms, last_ms, venue='gateio'):
    """Verify coverage, 4/8h settlement cadence and sane rates.

    Missing events or an interval gap makes the pair's evidence invalid. A
    funding call that returns an empty list is never interpreted as zero cost.
    """
    errors = []
    ev = sorted((int(t), float(r)) for t, r in (events or []))
    if not ev:
        return {'pair': pair, 'n': 0, 'complete': False,
                'errors': ['no funding history']}
    # A repeated settlement timestamp is either a duplicated row (double
    # debit/credit when summed) or two conflicting records for one settlement.
    # Either way the series cannot be called complete.
    seen = {}
    for ts, rate in ev:
        if ts in seen and seen[ts] != rate:
            errors.append(f'conflicting funding rates at {ts}')
            break
        if ts in seen:
            errors.append(f'duplicate funding settlement at {ts}')
            break
        seen[ts] = rate
    diffs = [(b[0] - a[0]) / 3600000.0 for a, b in zip(ev, ev[1:])]
    interval = float(pd.Series(diffs).median()) if diffs else 0.0
    max_gap = max(diffs) if diffs else 0.0
    if not (3.5 <= interval <= 8.5):
        errors.append(f'unexpected settlement interval {interval:.2f}h')
    if max_gap > max(12.0, interval * 1.5):
        errors.append(f'funding gap {max_gap:.2f}h')
    if ev[0][0] > first_ms + interval * 1.5 * 3600000:
        errors.append('funding starts after first entry')
    if ev[-1][0] < last_ms - interval * 1.5 * 3600000:
        errors.append('funding ends before last exit')
    for ts, rate in ev:
        if not math.isfinite(rate) or abs(rate) > 0.05:
            errors.append(f'implausible rate at {ts}: {rate}')
            break
    return {'pair': pair, 'n': len(ev), 'first': ev[0][0], 'last': ev[-1][0],
            'median_interval_hours': round(interval, 3),
            'max_gap_hours': round(max_gap, 3), 'complete': not errors,
            'errors': errors}


def _raw_span_ms(raw):
    """First/last candle OPEN time in milliseconds, never numpy ns."""
    first = int(pd.Timestamp(int(raw['ts'].iloc[0]), unit='ms', tz='UTC').timestamp() * 1000)
    last = int(pd.Timestamp(int(raw['ts'].iloc[-1]), unit='ms', tz='UTC').timestamp() * 1000)
    return first, last


def _load_frames(args):
    raws, frames = {}, {}
    pairs = DEFAULT_PAIRS[:args.pairs]
    if args.source == 'extended':
        manifest = json.load(open(args.manifest))
        ext = str(args.exchange).lower()
        avail = {d.get('pair'): d for d in manifest.get('datasets', [])
                 if d.get('exchange') == ext and d.get('path') and not d.get('error')}
        for p in pairs:
            d = avail.get(p)
            if not d:
                print(f'{p}: not in extended {ext} dataset')
                continue
            try:
                raws[p] = pd.read_csv(d['path']).tail(args.bars).reset_index(drop=True)
                frames[p] = _frame(raws[p])
            except Exception as e:
                print(f'{p}: extended load failed ({type(e).__name__})')
    else:
        for p in pairs:
            try:
                raws[p] = load_cached(p, '1h', args.bars, refresh=not args.cached)
                frames[p] = _frame(raws[p])
            except Exception as e:
                print(f'{p}: unavailable ({type(e).__name__})')
    return raws, frames


def _adaptive_baseline(raws, config, fee, funding_by_pair):
    """Run the real frozen AdaptiveStrategy on exactly the same candles."""
    if 'BTC/USDT:USDT' not in raws:
        return None
    from core.adaptive_strategy import AdaptiveStrategy
    from strategy_replay import htf_frame
    from strategy_matrix import replay_pair
    out = []
    model = AdaptiveStrategy(config)
    leader = raws['BTC/USDT:USDT']
    for pair, raw in raws.items():
        try:
            htf = htf_frame(raw, config.get('htf_timeframe', '4h'))
            tr = replay_pair(model, 'adaptive', raw, htf, leader, config,
                             fee, pair=pair)
        except Exception:
            continue
        for t in tr:
            entry_ms = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
            exit_ms = int(pd.Timestamp(t['dt']).timestamp() * 1000)
            fr = funding_cost_r(t['side'], float(t['entry']), float(t['risk0']),
                                entry_ms, exit_ms,
                                funding_by_pair.get(pair, []))
            t['funding_r'] = fr
            t['r'] = float(t['r']) - fr
            out.append(t)
    return out


def _summary(trades):
    return metrics(trades) if trades else None


def _apply_funding(tr, funding_by_pair):
    for t in tr:
        entry_ms = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
        exit_ms = int(pd.Timestamp(t.get('exit_available_dt', t['dt'])).timestamp() * 1000)
        fr = funding_cost_r(t['side'], float(t['entry']), float(t['risk0']),
                            entry_ms, exit_ms, funding_by_pair.get(t['pair'], []))
        t['funding_r'] = fr
        t['r'] = float(t['r']) - fr
    return tr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--json', default='/tmp/ve/momentum.json')
    ap.add_argument('--cached', action='store_true')
    ap.add_argument('--allow-partial-funding', action='store_true',
                    help='write inspection output even when funding is incomplete')
    ap.add_argument('--allow-incomplete-data', action='store_true',
                    help='write inspection output even when candle marks are incomplete')
    ap.add_argument('--no-portfolio', action='store_true')
    ap.add_argument('--no-baseline', action='store_true')
    ap.add_argument('--source', choices=('gate', 'extended'), default='gate')
    ap.add_argument('--exchange', choices=('binance', 'gate'), default='gate')
    ap.add_argument('--manifest', default='/tmp/ve-extended/manifest.json')
    ap.add_argument('--fee', type=float, default=FEE)
    args = ap.parse_args()

    raws, frames = _load_frames(args)
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'pairs': list(frames), 'bars': args.bars, 'fee_per_side': args.fee,
           'source': args.source, 'exchange': args.exchange,
           'lookback_bars': LOOKBACK, 'rebalance_bars': REBALANCE,
           'policies': POLICIES, 'strategies': {}, 'funding_errors': [],
           'funding_audit': {}, 'portfolio_errors': [],
           'benchmarks': {}, 'baseline': {}}

    funding_by_pair, funding_errors = {}, []
    for p, raw in raws.items():
        try:
            start, end = _raw_span_ms(raw)
            rows = load_funding(p, start, end,
                                venue='binance' if args.exchange == 'binance' else 'gateio')
            if not rows:
                raise ValueError('empty funding history')
            funding_by_pair[p] = rows
        except Exception as e:
            print(f'{p}: funding unavailable ({type(e).__name__})')
            funding_by_pair[p] = []
            funding_errors.append(f'{p}: {type(e).__name__}: {str(e)[:120]}')
    out['funding_errors'] = funding_errors
    out['funding_valid'] = not funding_errors

    if not args.no_baseline and raws:
        try:
            base = _adaptive_baseline(raws, __import__('yaml').safe_load(
                open(os.path.join(ROOT, 'config.yaml'))), args.fee, funding_by_pair)
            if base:
                out['baseline'] = {'adaptive': {'pooled': _summary(base),
                                                'trades': base}}
                print('Adaptive baseline:', out['baseline']['adaptive']['pooled'])
        except Exception as e:
            out['baseline'] = {'error': f'{type(e).__name__}: {str(e)[:160]}'}
            print('Adaptive baseline unavailable:', out['baseline']['error'])

    for name, fn in (('M1_time_series', m1), ('M2_cross_sectional', m2),
                     ('M3_rank_plus_trend', m3),
                     ('H4_range_reversion', h4_range_reversion),
                     ('H5_vol_expansion', h5_vol_expansion),
                     ('Benchmark_always_long', benchmark_always_long)):
        tr = fn(frames)
        _apply_funding(tr, funding_by_pair)
        if tr:
            by_pair = {}
            for t in tr:
                by_pair.setdefault(t['pair'], []).append(t)
            for pair, rows in by_pair.items():
                first = min(int(pd.Timestamp(t['entry_dt']).timestamp() * 1000) for t in rows)
                last = max(int(pd.Timestamp(t.get('exit_available_dt', t['dt'])).timestamp() * 1000) for t in rows)
                audit = audit_funding(pair, funding_by_pair.get(pair, []), first, last,
                                      venue='binance' if args.exchange == 'binance' else 'gateio')
                out['funding_audit'][f'{name}:{pair}'] = audit
                if not audit['complete']:
                    funding_errors.extend(f'{name}:{pair}: {x}' for x in audit['errors'])
        if args.no_portfolio:
            p_trades, p_result = tr, None
            out['portfolio_errors'].append(f'{name}: portfolio disabled')
        else:
            from portfolio_sim import simulate
            p_result = simulate(tr, candles=frames,
                                require_complete_data=not args.allow_incomplete_data,
                                max_drawdown_percent=15.0,
                                daily_loss_limit_percent=10.0)
            p_trades = p_result['trades']
            if p_result.get('validation_ok') is False:
                out['portfolio_errors'].extend(
                    f'{name}: {x}' for x in p_result.get('data_errors', []))
        out['strategies'][name] = {
            'pooled': _summary(p_trades), 'raw_pooled': _summary(tr),
            'raw_trades': tr, 'trades': p_trades,
            'portfolio': {k: v for k, v in (p_result or {}).items()
                          if k not in ('trades', 'equity_curve')},
        }
        print(name, 'raw=', _summary(tr), 'portfolio=', _summary(p_trades))

    out['benchmarks']['buy_hold'] = buy_hold(frames)
    out['funding_valid'] = not funding_errors
    out['portfolio_valid'] = not out['portfolio_errors']
    out['validation_ok'] = bool(out['funding_valid'] and out['portfolio_valid'])
    out['funding_errors'] = funding_errors
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json)
    if not out['validation_ok'] and not (args.allow_partial_funding or
                                          args.allow_incomplete_data):
        print('RESEARCH EVIDENCE INCOMPLETE — results are NOT fully validated')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
