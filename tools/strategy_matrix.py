"""Strategy matrix — S&D V1, S&D V2, Unified and Adaptive on the same candles.

The point is a like-for-like comparison: one universe, one data window, one
cost model, one exit rule, and each strategy's REAL `check_entry()` code. Nothing
is fitted on the tested period.

Execution assumptions (identical for every strategy):
  * the entry is only taken when the strategy returns it on the bar being
    judged; V1/V2 use the shipped fill-or-cancel close-through rule, Adaptive
    uses its own resting-fill replay (`_paper_fill`) and enters at the setup
    level it reports;
  * the stop is checked before the target inside a bar;
  * break-even (`risk.breakeven_at_r`) is chronological;
  * 0.07 % per side (0.05 % Gate taker + 0.02 % slippage), results in R.

Data: Gate.io USDT perpetual 1h candles, cached under /tmp/ve-replay.

Run:
    .venv/bin/python tools/strategy_matrix.py --pairs 20 --bars 3000
    .venv/bin/python tools/strategy_matrix.py --pairs 20 --bars 3000 --cached
"""
import argparse
import hashlib
import json
import math
import os
import sys
import time
from datetime import datetime, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.adaptive_strategy import AdaptiveStrategy        # noqa: E402
from core.indicators import Indicators                     # noqa: E402
from core.supply_demand import SupplyDemand                # noqa: E402
from core.supply_demand_v2 import SupplyDemandV2           # noqa: E402
from core.supply_demand_unified import SupplyDemandUnified # noqa: E402
from strategy_replay import (DEFAULT_PAIRS, htf_frame, load_cached, metrics,
                             load_funding, funding_cost_r)  # noqa: E402

TF_HOURS = {'1m': 1/60, '5m': 1/12, '15m': 0.25, '30m': 0.5,
            '1h': 1, '4h': 4, '1d': 24}


def prepare(df, config):
    d = df.copy()
    d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    return Indicators.add_all_indicators(d, config['strategy'])


def regime_series(df):
    e = df['close'].ewm(span=200, adjust=False).mean()
    up = (df['close'] > e) & (e >= e.shift(50))
    dn = (df['close'] < e) & (e <= e.shift(50))
    return ['up' if u else ('down' if d else 'flat') for u, d in zip(up, dn)]


def _legacy_fill_ok(model, sig, close):
    """V1/V2 shipped fill-or-cancel: only a close at/through the level."""
    ep = float(sig['entry_price'])
    return (close <= ep) if sig['side'] == 'LONG' else (close >= ep)


def replay_pair(model, name, df, htf, leader, config, fee=0.0007, warm=250,
                pair='PAIR'):
    """Replay one pair with one model. Returns closed trades."""
    df = prepare(df, config)
    htf = htf.copy()
    htf['timestamp'] = pd.to_datetime(htf['dt'], utc=True)
    htf = Indicators.add_all_indicators(htf, config['strategy'])
    ht = htf['timestamp']
    htf_close_ns = pd.to_datetime(ht, utc=True).astype('int64')
    step = int(pd.Timedelta(hours=TF_HOURS.get(str(config.get('htf_timeframe', '4h')), 4))
               .total_seconds() * 1e9)
    bar_seconds = int(TF_HOURS.get(str(config.get('timeframe', '1h')), 1) * 3600)

    # Leader series for Adaptive's market filter, prepared once.
    ldf = None
    lhtf = None
    if leader is not None:
        ldf = prepare(leader, config)
        lh = htf_frame(leader, config.get('htf_timeframe', '4h'))
        lh['timestamp'] = pd.to_datetime(lh['dt'], utc=True)
        lhtf = Indicators.add_all_indicators(lh, config['strategy'])
        lh_ts = pd.to_datetime(lhtf['timestamp'], utc=True).astype('int64')
        lh_step = int(pd.Timedelta(hours=TF_HOURS.get(
            str(config.get('htf_timeframe', '4h')), 4)).total_seconds() * 1e9)
        # The 1h leader window must be clipped by TIME like the htf one:
        # position indices assume the leader's bars line up with the pair's,
        # which breaks the moment the leader series is offset, gapped or
        # listed later - the window would then hand the model leader bars
        # that close AFTER the decision being made.
        l_ts_ns = pd.to_datetime(ldf['timestamp'], utc=True).astype('int64') \
            if 'timestamp' in ldf.columns else \
            pd.to_datetime(pd.to_datetime(ldf['ts'], unit='ms', utc=True)).astype('int64')
        l_step_ns = int(pd.Timedelta(seconds=bar_seconds).value)

    reg = regime_series(df)
    be_r = float((config.get('risk') or {}).get('breakeven_at_r', 0) or 0)
    n = len(df)
    if n <= warm + 20:
        return []
    model._last_bar.clear()
    model._zone_fills.clear()
    model._cooldown.clear()
    if hasattr(model, '_blocked'):
        model._blocked.clear()

    trades, pos, cool = [], None, -1
    for i in range(warm, n):
        bar = df.iloc[i]
        close, hi, lo = float(bar['close']), float(bar['high']), float(bar['low'])

        if pos is not None:
            p = pos
            if p['be_pending']:
                p['stop'] = p['entry']
                p['be_moved'], p['be_pending'] = True, False
            d = 1.0 if p['side'] == 'LONG' else -1.0
            op = float(bar['open'])
            ex = why = None
            # A stop already crossed at the OPEN fills at the open, not at the
            # stop: the print the venue would have executed is the opening
            # price, and booking the stop price turns a -20R gap into -1R.
            if (p['side'] == 'LONG' and op <= p['stop']) or \
                    (p['side'] == 'SHORT' and op >= p['stop']):
                ex, why = op, 'Stop Loss'
            elif (p['side'] == 'LONG' and op >= p['tp']) or (
                    p['side'] == 'SHORT' and op <= p['tp']):
                ex, why = op, 'Take Profit'
            elif (p['side'] == 'LONG' and lo <= p['stop']) or \
                    (p['side'] == 'SHORT' and hi >= p['stop']):
                ex, why = p['stop'], 'Stop Loss'
            elif (p['side'] == 'LONG' and hi >= p['tp']) or \
                    (p['side'] == 'SHORT' and lo <= p['tp']):
                ex, why = p['tp'], 'Take Profit'
            if ex is not None:
                gross = (ex - p['entry']) * d
                fees = (p['entry'] + ex) * fee
                trades.append({'pair': pair, 'side': p['side'],
                               'r': (gross - fees) / p['risk0'],
                               'reason': why, 'bars': i - p['entry_i'],
                               'dt': bar['timestamp'],
                               'exit_available_dt': str(bar['timestamp'] +
                                                        pd.Timedelta(seconds=bar_seconds)),
                               'exit_bar_dt': str(bar['timestamp']), 'be': p['be_moved'],
                               'regime': p['regime'], 'entry': p['entry'],
                               'exit': ex, 'risk0': p['risk0'],
                               'entry_dt': p['entry_dt']})
                cool = i + int((config.get(name) or {}).get('cooldown_bars_after_exit', 3))
                pos = None
                continue
            if p['best'] is None:
                p['best'] = hi if p['side'] == 'LONG' else lo
            elif p['side'] == 'LONG':
                p['best'] = max(p['best'], hi)
            else:
                p['best'] = min(p['best'], lo)
            if be_r > 0 and not p['be_moved'] and p['risk0'] > 0:
                fav = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['best'])) / p['risk0']
                if fav >= be_r:
                    p['be_pending'] = True
            continue

        if i <= cool:
            continue

        window = df.iloc[max(0, i - warm + 1):i + 1].reset_index(drop=True)
        cut = bar['timestamp'] + pd.Timedelta(hours=TF_HOURS.get(
            str(config.get('timeframe', '1h')), 1))
        h = htf[htf_close_ns + step <= int(cut.value)]
        if not len(h):
            continue
        hh = h.copy()
        if leader is not None:
            # Causal fixed-length leader windows: long enough for the 168-bar
            # direction lookback and the ADX warm-up.
            lw = ldf[(l_ts_ns + l_step_ns <= int(cut.value))]
            lw = lw.iloc[max(0, len(lw) - 300):].reset_index(drop=True)
            lhw = lhtf[lh_ts + lh_step <= int(cut.value)].tail(300).reset_index(drop=True)
            if lw.empty or lhw.empty:
                continue
            if l_ts_ns[l_ts_ns + l_step_ns <= int(cut.value)].iloc[-1] + l_step_ns != int(cut.value):
                continue
            last_htf_close = lh_ts[lh_ts + lh_step <= int(cut.value)].iloc[-1] + lh_step
            if int(cut.value) - last_htf_close >= lh_step:
                continue
            model.prepare_market(1, {'BTC/USDT': {'df': lw, 'htf': lhw}})
        try:
            sig = model.check_entry(1, 'PAIR', window, htf_df=hh, is_paper=True)
        except Exception:
            sig = None
        if not sig:
            continue
        if sig.get('stopped_on_entry_bar') or (
                name != 'adaptive' and not _legacy_fill_ok(model, sig, close)):
            continue
        if i + 1 >= n:
            continue
        opening = df.iloc[i + 1]
        entry_dt = bar['timestamp'] + pd.Timedelta(seconds=bar_seconds)
        entry = float(opening['open'])
        if opening['timestamp'] != entry_dt or not math.isfinite(entry) or entry <= 0:
            continue
        stop0 = float(sig['stop_loss'])
        risk0 = abs(entry - stop0)
        if risk0 <= 0:
            continue
        pos = {'side': sig['side'], 'entry': entry, 'stop': stop0,
               'tp': float(sig['take_profit']), 'risk0': risk0,
               'entry_i': i + 1,
               'entry_dt': entry_dt,
               'best': None,
               'be_moved': False, 'be_pending': False, 'regime': reg[i]}
    return trades


def run(args):
    cfg = __import__('yaml').safe_load(open(os.path.join(ROOT, 'config.yaml')))
    pairs = DEFAULT_PAIRS[:args.pairs]
    models = {
        'supply_demand': SupplyDemand(cfg),
        'supply_demand_v2': SupplyDemandV2(cfg),
        'supply_demand_unified': SupplyDemandUnified(cfg),
        'adaptive': AdaptiveStrategy(cfg),
    }
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'bars': args.bars, 'fee_per_side': args.fee,
           'funding': not args.no_funding, 'pairs': pairs,
           'funding_errors': [], 'validation_ok': True,
           'strategies': {}}
    data = {}
    for p in pairs:
        try:
            data[p] = (load_cached(p, '1h', args.bars, refresh=not args.cached), None)
        except Exception as e:
            print(f'{p:20} data unavailable: {type(e).__name__}: {str(e)[:80]}')
    leader_pair = 'BTC/USDT:USDT'
    if leader_pair not in data:
        try:
            data[leader_pair] = (load_cached(leader_pair, '1h', args.bars, refresh=not args.cached), None)
        except Exception:
            pass

    if args.holdout_end and args.holdout_start:
        start, end = (pd.to_datetime(value, utc=True) for value in
                      (args.holdout_start, args.holdout_end))
        if end <= start:
            raise ValueError('holdout bounds must be strictly ordered')
        sources = {}
        for pair, (raw, _) in data.items():
            times = pd.to_datetime(raw['ts'], unit='ms', utc=True)
            if times.min() > start or times.max() < end:
                raise ValueError(f'{pair}: candles do not bound the requested holdout')
            sources[pair] = hashlib.sha256(raw.to_csv(index=False).encode()).hexdigest()
        if not sources:
            raise ValueError('no sources available for the holdout')
        out['dataset_manifest'] = {
            'semantics': 'next-open-v4',
            'holdout_start': start.isoformat(),
            'holdout_end': end.isoformat(),
            'crossing_policy': 'both_entry_and_exit_inside',
            'source_sha256': sources,
        }

    for name, model in models.items():
        all_tr = []
        print(f'\n=== {name} ===')
        for p in pairs:
            if p not in data:
                continue
            raw, _ = data[p]
            htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
            leader = data.get(leader_pair, (None,))[0] if name == 'adaptive' else None
            funding = [] if args.no_funding else load_funding(
                p, int(pd.Timestamp(raw['ts'].iloc[0], unit='ms', tz='UTC').timestamp() * 1000),
                int(pd.Timestamp(raw['ts'].iloc[-1], unit='ms', tz='UTC').timestamp() * 1000))
            if not args.no_funding and not funding:
                out['funding_errors'].append(f'{p}: funding unavailable or empty')
                print(f'{p:20} funding unavailable — pair excluded from validated result')
                continue
            t0 = time.time()
            try:
                tr = replay_pair(model, name, raw, htf, leader, cfg, args.fee, pair=p)
                if funding:
                    for t in tr:
                        fr = funding_cost_r(
                            t['side'], float(t['entry']), float(t['risk0']),
                            int(pd.Timestamp(t['entry_dt']).timestamp() * 1000),
                            int(pd.Timestamp(t.get('exit_available_dt', t['dt'])).timestamp() * 1000),
                            funding)
                        t['r'] = float(t['r']) - fr
                        t['funding_r'] = fr
            except Exception as e:
                print(f'{p:20} replay failed: {type(e).__name__}: {str(e)[:120]}')
                continue
            m = metrics(tr)
            if m:
                print(f"{p:20} {m['n']:3d} win={m['win']:5.1f}% exp={m['exp']:+.3f}R "
                      f"tot={m['tot']:+7.1f}R pf={m['pf']:4.2f} ({time.time()-t0:.1f}s)")
                all_tr.extend(tr)
            else:
                print(f'{p:20} no trades ({time.time()-t0:.1f}s)')
        all_tr.sort(key=lambda t: (str(t['dt']), str(t.get('pair'))))
        m = metrics(all_tr)
        print(f"  POOLED: {m}" if m else '  POOLED: no trades')
        out['strategies'][name] = {'pooled': m, 'trades': all_tr}
    out['validation_ok'] = not args.no_funding and not out['funding_errors']
    if args.json:
        json.dump(out, open(args.json, 'w'), default=str, indent=2)
        print('written:', args.json)
    if not out['validation_ok']:
        print('FUNDING DATA INCOMPLETE — results are NOT fully validated')
        return 2
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--fee', type=float, default=0.0007)
    ap.add_argument('--cached', action='store_true')
    ap.add_argument('--json', default=None)
    ap.add_argument('--no-funding', action='store_true',
                    help='omit funding settlements (default: include them)')
    ap.add_argument('--holdout-start', help='inclusive UTC holdout start')
    ap.add_argument('--holdout-end', help='exclusive UTC holdout end')
    args = ap.parse_args()
    if bool(args.holdout_start) != bool(args.holdout_end):
        ap.error('both holdout boundaries are required')
    return run(args)


if __name__ == '__main__':
    sys.exit(main())
