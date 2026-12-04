"""Non-overlapping walk-forward test on instruments not used for candidate design.

The conservative Adaptive profile was observed on the original 8 pairs. To
avoid calling that evidence "unseen", this tool uses the remaining 12 current
liquid Binance perps and splits their common 1h history into four contiguous,
non-overlapping test windows. Only 250 bars immediately before each test window
are used for indicator warm-up; no trade is taken outside its own window.

    .venv/bin/python tools/adaptive_walkforward.py --exchange binance --strict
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

from core.adaptive_strategy import AdaptiveStrategy  # noqa: E402
from core.risk_profiles import portfolio_kwargs  # noqa: E402
from momentum_lab import audit_funding  # noqa: E402
from strategy_matrix import metrics, replay_pair  # noqa: E402
from strategy_replay import DEFAULT_PAIRS, funding_cost_r, htf_frame, load_funding  # noqa: E402

MANIFEST = '/tmp/ve-extended/manifest.json'
FEE = 0.0007
PROFILES = ('adaptive_baseline_v1', 'adaptive_conservative_v1', 'production')


def _load(exchange, bars):
    manifest = json.load(open(MANIFEST))
    avail = {d['pair']: d for d in manifest.get('datasets', [])
             if d.get('exchange') == exchange and d.get('path') and not d.get('error')}
    out = {}
    for pair in DEFAULT_PAIRS:
        d = avail.get(pair)
        if not d:
            continue
        raw = pd.read_csv(d['path']).tail(bars).reset_index(drop=True)
        if len(raw) > 500:
            out[pair] = raw
    return out


def _funding_for(pair, raw, exchange):
    start = int(pd.Timestamp(int(raw['ts'].iloc[0]), unit='ms', tz='UTC').timestamp() * 1000)
    end = int(pd.Timestamp(int(raw['ts'].iloc[-1]), unit='ms', tz='UTC').timestamp() * 1000)
    rows = load_funding(pair, start, end, venue=exchange)
    audit = audit_funding(pair, rows, start, end, venue=exchange)
    return rows, audit


def _fold_trades(model, cfg, pair, raw, htf, leader, funding, fee,
                 lo, hi, warm=250):
    """Replay one fold and keep entries inside its calendar window.

    The window starts `warm` bars before the fold so indicators are warm on
    the first fold too. The leader (BTC) is joined on TIMESTAMP, not by row
    index: two pairs can have different history lengths, and an index slice
    silently hands Adaptive another day's trend.
    """
    s0 = max(0, lo - warm)
    window = raw.iloc[s0:hi].reset_index(drop=True)
    lead = None
    if leader is not None and len(leader):
        lead = pd.merge_asof(
            window[['ts']], leader.sort_values('ts'),
            on='ts', direction='backward')
    tr = replay_pair(model, 'adaptive', window, htf, lead, cfg, fee,
                     pair=pair, warm=warm)
    start = pd.Timestamp(int(raw['ts'].iloc[lo]), unit='ms', tz='UTC')
    end = pd.Timestamp(int(raw['ts'].iloc[hi - 1]), unit='ms', tz='UTC')
    kept = []
    for t in tr:
        dt = pd.Timestamp(t['entry_dt'])
        if not (start <= dt <= end):
            continue
        ent = int(dt.timestamp() * 1000)
        ext = int(pd.Timestamp(t.get('exit_available_dt', t['dt'])).timestamp() * 1000)
        fr = funding_cost_r(t['side'], float(t['entry']), float(t['risk0']),
                            ent, ext, funding)
        t['funding_r'] = fr
        t['r'] = float(t['r']) - fr
        kept.append(t)
    return kept, window


def common_fold_bounds(raws, folds, warm=250):
    """Fold boundaries on the calendar window every pair shares.

    Returns ``(bounds_ms, lo0, hi0, base_ts)`` where ``bounds_ms`` has
    ``folds + 1`` UTC timestamps and ``lo0``/``hi0`` are indices into the
    reference pair. Warm-up bars are excluded from the first fold, so fold 1
    is evaluated on warm indicators exactly like the later folds.
    """
    first = next(iter(raws))
    common_start = max(int(r['ts'].iloc[0]) for r in raws.values())
    common_end = min(int(r['ts'].iloc[-1]) for r in raws.values())
    base = raws[first]['ts'].astype('int64').to_numpy()
    lo0 = int(base.searchsorted(common_start, 'left')) + warm
    hi0 = int(base.searchsorted(common_end, 'right')) - 1
    if hi0 - lo0 < (folds + 1) * 50:
        raise ValueError('not enough common history for warm-up + folds')
    span = hi0 - lo0
    bounds = [int(base[lo0 + round(i * span / folds)]) for i in range(folds + 1)]
    return bounds, lo0, hi0, base


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exchange', choices=('binance', 'gate'), default='binance')
    ap.add_argument('--bars', type=int, default=12000)
    ap.add_argument('--folds', type=int, default=4)
    ap.add_argument('--json', default=None)
    ap.add_argument('--fee', type=float, default=FEE)
    ap.add_argument('--warmup', type=int, default=250,
                    help='bars of warm-up before each fold (equal for all folds)')
    ap.add_argument('--strict', action='store_true',
                    help='require complete funding and portfolio data (exit 2 otherwise)')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    raws = _load(args.exchange, args.bars)
    unseen = {p: r for p, r in raws.items() if p not in DEFAULT_PAIRS[:8]}
    if not unseen:
        print('no unseen pairs available')
        return 2
    lengths = [len(r) for r in unseen.values()]
    n = min(lengths)
    warm = int(args.warmup)
    if warm < 0:
        print('--warmup must be >= 0')
        return 2
    funding, audits, errors = {}, {}, []
    for pair, raw in unseen.items():
        try:
            rows, audit = _funding_for(pair, raw, args.exchange)
            audits[pair] = audit
            if not audit.get('complete'):
                raise ValueError('; '.join(audit.get('errors') or []))
            funding[pair] = rows
        except Exception as e:
            errors.append(f'{pair}: {type(e).__name__}: {str(e)[:160]}')
    leader = raws.get('BTC/USDT:USDT')
    # Calendar-time folds on the COMMON window every unseen pair shares.
    # Index-aligned folds used to give each pair a different date range and
    # started fold 1 at the first available bar, i.e. with no warm-up at all.
    # `--warmup 0` reproduces that old, unequal layout for comparison.
    try:
        bounds, lo0, hi0, base = common_fold_bounds(unseen, args.folds, warm)
    except ValueError as e:
        print(e)
        return 2
    folds = []
    for k in range(args.folds):
        lo_ts, hi_ts = bounds[k], bounds[k + 1]
        trades, candles, coverage = [], {}, {}
        for pair, raw in unseen.items():
            if pair not in funding:
                continue
            ts = raw['ts'].astype('int64').to_numpy()
            lo = int(ts.searchsorted(lo_ts, 'left'))
            hi = int(ts.searchsorted(hi_ts, 'left'))
            if hi - lo < 50:
                errors.append(f'{pair} fold {k}: only {hi - lo} bars in window')
                continue
            try:
                htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
                tr, window = _fold_trades(
                    AdaptiveStrategy(cfg), cfg, pair, raw, htf, leader,
                    funding[pair], args.fee, lo, hi, warm=warm)
            except Exception as e:
                errors.append(f'{pair} fold {k}: {type(e).__name__}: {str(e)[:120]}')
                continue
            trades.extend(tr)
            d = window.copy()
            d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
            candles[pair] = d
            coverage[pair] = {'lo': int(ts[lo]), 'hi': int(ts[hi - 1]),
                              'warmup_bars': min(warm, lo)}
        from portfolio_sim import simulate
        runs = {}
        for name in PROFILES:
            out = simulate(trades, candles=candles, require_complete_data=True,
                           **portfolio_kwargs(name, cfg))
            runs[name] = {kk: vv for kk, vv in out.items()
                          if kk not in ('trades', 'equity_curve')}
        folds.append({
            'fold': k + 1,
            'start': str(pd.Timestamp(bounds[k], unit='ms', tz='UTC')),
            'end': str(pd.Timestamp(bounds[k + 1] - 1, unit='ms', tz='UTC')),
            'start_ms': bounds[k], 'end_ms': bounds[k + 1],
            'warmup_bars': warm,
            'coverage': coverage,
            'trades': len(trades), 'raw': metrics(trades),
            'profiles': runs,
        })
        print(f"fold {k+1}: {folds[-1]['start']} .. {folds[-1]['end']} "
              f"trades={len(trades)} " + ' '.join(
                  f"{p}={runs[p].get('return_pct'):+.2f}%/DD{runs[p].get('max_drawdown_pct'):.2f}%"
                  for p in PROFILES))
    disjoint = all(folds[i]['end_ms'] <= folds[i + 1]['start_ms']
                   for i in range(len(folds) - 1))
    result = {
        'generated': datetime.now(timezone.utc).isoformat(),
        'exchange': args.exchange, 'bars': args.bars,
        'unseen_pairs': list(unseen),
        'design': '12 current liquid perps outside the original 8; 4 contiguous, '
                  'calendar-time aligned, non-overlapping windows on their common '
                  'history; equal warm-up reserved before fold 1',
        'warmup_bars': warm,
        'fold_alignment': 'calendar-time (common UTC window)',
        'folds_disjoint': bool(disjoint),
        'funding_errors': errors,
        'funding_audits': audits,
        'funding_valid': not errors,
        'folds': folds,
        'profiles': list(PROFILES),
    }
    result['validation_ok'] = bool(
        disjoint and not errors and all(f['raw'] for f in folds) and
        all(r.get('validation_ok') for f in folds for r in f['profiles'].values()))
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(result, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0 if (result['validation_ok'] or not args.strict) else 2


if __name__ == '__main__':
    sys.exit(main())
