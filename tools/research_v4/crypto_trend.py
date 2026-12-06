"""H8 — 4h Donchian-20 trend following on crypto, all-in costs (pre-registered).

Rule (frozen in PREREGISTRATION_V4.md AMENDMENT 1, identical to the gold/oil
rule already used):
    long  : 4h close > previous 20-bar 4h high AND EMA50 > EMA200
    short : 4h close < previous 20-bar 4h low  AND EMA50 < EMA200
    entry : next 4h bar open (taker)
    stop  : 3 % (taker)   target: 10 % (maker)
    stop wins when one bar prints both; a gap through a level fills at the open.

Costs: venue fees, half-spread by tier, square-root impact on the sized
notional, and the venue's real funding settlements over the holding period.

This module is rule-driven and reuses `gold_oil_lab.simulate` for the
signal/exit engine, so the behaviour cannot drift from the gold study.

    python -m tools.research_v4.crypto_trend --venue binance --pairs 8 \
        --json docs/research_v4/evidence/crypto_trend_v4.json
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

from gold_oil_lab import indicators, simulate              # noqa: E402
from tools.research_v4 import analyze, dataset              # noqa: E402
from tools.research_v4.replay import execution_costs        # noqa: E402
from tools.strategy_replay import funding_cost_r            # noqa: E402

SL_PCT = 0.03
BARS_TRIM = 0  # optional common-window truncation for breadth runs
DATA_TAG = ''  # cache tag for a disjoint era (e.g. 'pre2022')
TP_PCT = 0.10
TF = 4
EQUITY = 1000.0
RISK_PCT = 1.0


def resample_4h(raw):
    """1h -> 4h with incomplete buckets dropped.

    A bucket is usable only if all four 1h bars are present. The final bucket
    of a live feed is normally partial; keeping it would feed a 1-3 bar
    "4h" candle into the Donchian/EMA decision and could create or veto a
    signal on data that had not closed yet.
    """
    d = raw.copy()
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.set_index('dt')
    g = d['close'].resample('4h')
    o = pd.DataFrame({
        'o': d['open'].resample('4h').first(),
        'h': d['high'].resample('4h').max(),
        'l': d['low'].resample('4h').min(),
        'c': g.last(),
        'v': d['volume'].resample('4h').sum(),
        'n': g.count(),
    }).dropna()
    dropped = int((o['n'] != TF).sum())
    o = o[o['n'] == TF].drop(columns=['n']).reset_index()
    o['ts'] = o['dt'].astype('int64') // 10 ** 6
    o.attrs['dropped_incomplete'] = dropped
    return o


def funding_covers(funding, entry_ms, exit_ms):
    """True only when settled events span the whole holding period.

    A trade that enters before the first known settlement or exits after the
    last one may have paid funding that is not in the series. Its net R cannot
    be validated and it must be excluded, not assumed free.
    """
    if not funding:
        return False
    return int(funding[0][0]) <= int(entry_ms) and int(funding[-1][0]) >= int(exit_ms)


def run_pair(venue, pair, equity=EQUITY, risk_pct=RISK_PCT):
    raw = dataset.load_candles(venue, pair, tag=DATA_TAG)
    if BARS_TRIM:
        raw = raw.tail(int(BARS_TRIM)).reset_index(drop=True)
    df = resample_4h(raw)
    funding, _ = dataset.fetch_funding(venue, pair, int(df.ts.iloc[0]),
                                       int(df.ts.iloc[-1]) + TF * 3600000,
                                       tag=DATA_TAG)
    audit = dataset.audit_funding(pair, funding, int(df.ts.iloc[0]),
                                  int(df.ts.iloc[-1]), venue)
    base = simulate(indicators(df), sl_pct=SL_PCT, tp_pct=TP_PCT, fee=0.0,
                    pair_tag=pair)
    rows = []
    for _, t in base.iterrows():
        side = int(t['side'])
        entry, risk0 = float(t['entry']), float(t['risk0'])
        stop_lvl = entry * (1 - SL_PCT * side)
        exit_px = float(t['exit'])
        is_stop = (exit_px <= stop_lvl * (1 + 1e-9)) if side == 1 \
            else (exit_px >= stop_lvl * (1 - 1e-9))
        reason = 'Stop Loss' if is_stop else 'Take Profit'
        j = df.index[df['dt'] == pd.Timestamp(t['entry_dt'])]
        # Impact must use the SIGNAL bar's quote volume, known when the
        # decision was made; the entry/exit bar volumes are future data.
        sig_i = max(0, int(j[0]) - 1) if len(j) else None
        hour_vol = (float(df.v.iloc[sig_i]) * float(df.c.iloc[sig_i]) / TF
                    if sig_i is not None else None)
        costs = execution_costs(pair, entry, exit_px, risk0 / entry, hour_vol,
                                equity, risk_pct,
                                entry_is_maker=False,
                                exit_is_maker=(reason == 'Take Profit'),
                                venue=venue)
        entry_ms = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
        exit_ms = int(pd.Timestamp(t['exit_available_dt']).timestamp() * 1000)
        fr = funding_cost_r('LONG' if side == 1 else 'SHORT', entry, risk0,
                            entry_ms, exit_ms, funding) if funding else 0.0
        covered = funding_covers(funding, entry_ms, exit_ms)
        r_gross = float(t['r'])
        rows.append({
            'pair': pair, 'venue': venue, 'side': side, 'entry': entry,
            'exit': exit_px, 'risk0': risk0, 'r': r_gross - costs['cost_r'] - fr,
            'r_gross': r_gross, 'cost_r': costs['cost_r'],
            'slippage_r': costs['slippage_r'], 'fee_r': costs['fee_r'],
            'funding_r': fr, 'reason': reason,
            'entry_dt': str(t['entry_dt']),
            'exit_available_dt': str(t['exit_available_dt']),
            'bars': int(t['bars']),
            'funding_complete': bool(covered),
            'stress_r': {k: r_gross - costs['fee_r'] - costs['slippage_r'] * k - fr
                         for k in (1.0, 2.0, 3.0)},
        })
    return rows, audit, len(df), df.attrs.get('dropped_incomplete', 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--venue', default='binance')
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--json', default=None)
    ap.add_argument('--policies', action='store_true',
                    help='run H10/H11 exit variants instead of the base report')
    ap.add_argument('--out', default=None)
    ap.add_argument('--regime-filter', action='store_true',
                    help='H13: require daily close vs 200-day EMA alignment')
    ap.add_argument('--quality-filter', action='store_true',
                    help='H14/H15: participation and trend-separation filters')
    ap.add_argument('--quality-mode', default='full', choices=('full', 'vol_ema'),
                    help="H14='full' (adds decisive close), H15='vol_ema'")
    ap.add_argument('--bars', type=int, default=0,
                    help='truncate every pair to the last N 1h bars (common window)')
    ap.add_argument('--data-tag', default='',
                    help="cache tag for a disjoint era (e.g. pre2022)")
    args = ap.parse_args()
    global BARS_TRIM, DATA_TAG
    BARS_TRIM = args.bars
    DATA_TAG = args.data_tag
    if args.quality_filter:
        run_policies(args.venue, args.pairs, [('base_quality', 'base', 2.0)],
                     json_path=args.out or args.json, quality_filter=True,
                     quality_mode=args.quality_mode)
        return
    if args.policies and args.regime_filter:
        run_policies(args.venue, args.pairs, [('base_daily_filter', 'base', 2.0)],
                     json_path=args.out or args.json, regime_filter=True)
        return
    if args.policies:
        run_policies(args.venue, args.pairs, [
            ('base', 'base', 2.0),
            ('trail_atr2.0', 'trail', 2.0),
            ('hybrid_atr2.0', 'hybrid', 2.0),
            ('trail_atr1.5', 'trail', 1.5),
            ('trail_atr3.0', 'trail', 3.0),
        ], json_path=args.out or args.json)
        return
    from strategy_replay import DEFAULT_PAIRS
    plist = DEFAULT_PAIRS[:args.pairs]
    out = {'venue': args.venue, 'rule': {'donchian': 20, 'sl': SL_PCT, 'tp': TP_PCT},
           'pairs': {}, 'trades': []}
    all_rows = []
    for pair in plist:
        rows, audit, bars, dropped = run_pair(args.venue, pair)
        funded = [r for r in rows if r['funding_complete']]
        excluded = len(rows) - len(funded)
        all_rows.extend(funded)
        m = analyze.metrics(funded)
        out['pairs'][pair] = {'bars_4h': bars, 'metrics': m,
                              'funding': audit,
                              'dropped_incomplete_4h': dropped,
                              'signals': len(rows),
                              'excluded_unfunded': excluded,
                              'metrics_by_window': {w: analyze.metrics(
                                  analyze.in_window(funded, w))
                                  for w in ('development', 'validation', 'holdout')}}
        print(f'{pair:18} 4h={bars:5d} n={m["n"]:3d} exp={m["expectancy_r"]:+.3f} '
              f'PF={m["pf"]} tot={m["total_r"]:+.1f} '
              f'funded={len(funded)}/{len(rows)} dropped4h={dropped} '
              f'funding_ok={audit["complete"]}')
    out['trades'] = all_rows
    out['combined'] = analyze.metrics(all_rows)
    out['by_window'] = {w: analyze.metrics(analyze.in_window(all_rows, w))
                        for w in ('development', 'validation', 'holdout')}
    out['concentration'] = analyze.concentration(all_rows)
    out['stress'] = {str(k): analyze.metrics(
        [{'r': t['stress_r'][k], 'entry_dt': t['entry_dt']} for t in all_rows])
        for k in (1.0, 2.0, 3.0)}
    print('COMBINED', out['combined'])
    for w, m in out['by_window'].items():
        print(' ', w, m)
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)



# ---------------------------------------------------------------------------
# H10/H11 — exit variants on the identical H8 entries.
# ---------------------------------------------------------------------------

def _atr(df, n=14):
    import ta
    return ta.volatility.average_true_range(df['h'], df['l'], df['c'], window=n)


def _daily_trend_ok(d, i, side, ema_len=200):
    """Multi-timeframe alignment (H13): the last CLOSED daily bar's close vs
    its 200-day EMA. Uses only daily bars that finished before the 4h entry bar
    opens, so no future information enters the decision."""
    t = pd.Timestamp(d['dt'].iloc[i + 1])
    daily = d.set_index('dt')['c'].resample('1D').last().dropna()
    daily = daily[daily.index + pd.Timedelta(days=1) <= t]
    if len(daily) < ema_len:
        return False
    ema = daily.ewm(span=ema_len, adjust=False).mean().iloc[-1]
    last = daily.iloc[-1]
    return (last > ema) if side == 1 else (last < ema)


def simulate_policy(venue, pair, policy='base', trail_atr=2.0, fee=0.0,
                    equity=EQUITY, risk_pct=RISK_PCT, regime_filter=False,
                    quality_filter=False, quality_mode='full'):
    """H8 entries under an exit policy. `base` reproduces `simulate()`.

    Policies: base (fixed 10 % target), trail (no target, 2xATR trail),
    hybrid (10 % target + 2xATR trail that only tightens).
    """
    raw = dataset.load_candles(venue, pair, tag=DATA_TAG)
    if BARS_TRIM:
        raw = raw.tail(int(BARS_TRIM)).reset_index(drop=True)
    df = resample_4h(raw)
    d = indicators(df)
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    funding, _ = dataset.fetch_funding(venue, pair, int(d.ts.iloc[0]),
                                       int(d.ts.iloc[-1]) + TF * 3600000,
                                       tag=DATA_TAG)
    audit = dataset.audit_funding(pair, funding, int(d.ts.iloc[0]),
                                  int(d.ts.iloc[-1]), venue)
    up = d['ema50'] > d['ema200']
    dn = d['ema50'] < d['ema200']
    long_sig = up & (d['c'] > d['dc20h'])
    short_sig = dn & (d['c'] < d['dc20l'])
    n = len(d)
    rows = []
    i = 210
    while i < n - 1:
        side = 1 if long_sig.iloc[i] else (-1 if short_sig.iloc[i] else 0)
        if not side:
            i += 1
            continue
        if regime_filter and not _daily_trend_ok(d, i, side):
            i += 1
            continue
        if quality_filter:
            # H14, frozen before its independent pre-2022 read. All inputs
            # are from the CLOSED signal bar i; the entry is i+1's open.
            hi_i, lo_i = float(d['h'].iloc[i]), float(d['l'].iloc[i])
            rng = hi_i - lo_i
            close_pos = ((float(d['c'].iloc[i]) - lo_i) / rng) if rng > 0 else 0.0
            if quality_mode == 'full':
                if side == 1 and close_pos < 0.90:
                    i += 1
                    continue
                if side == -1 and (1.0 - close_pos) < 0.90:
                    i += 1
                    continue
            vr = float(d['vol_ratio'].iloc[i]) if pd.notna(d['vol_ratio'].iloc[i]) else None
            atr_i = float(d['atr'].iloc[i]) if pd.notna(d['atr'].iloc[i]) else 0.0
            ema_i = float(d['ema50'].iloc[i])
            if vr is None or not (1.2 <= vr < 2.0):
                i += 1
                continue
            if atr_i <= 0 or abs(float(d['c'].iloc[i]) - ema_i) < 2.0 * atr_i:
                i += 1
                continue
        entry = float(d['o'].iloc[i + 1])
        stop = entry * (1 - SL_PCT * side)
        target = None if policy == 'trail' else entry * (1 + TP_PCT * side)
        # ATR is known at the signal close, not on the entry bar.
        atr = float(d['atr'].iloc[i])
        best = entry
        exit_px = exit_i = why = None
        for j in range(i + 1, n):
            op, hi, lo = float(d['o'].iloc[j]), float(d['h'].iloc[j]), float(d['l'].iloc[j])
            if (op <= stop) if side == 1 else (op >= stop):
                exit_px, exit_i, why = op, j, 'Stop Loss'
                break
            if target is not None and ((op >= target) if side == 1 else (op <= target)):
                exit_px, exit_i, why = op, j, 'Take Profit'
                break
            if (lo <= stop) if side == 1 else (hi >= stop):
                exit_px, exit_i, why = stop, j, 'Stop Loss'
                break
            if target is not None and ((hi >= target) if side == 1 else (lo <= target)):
                exit_px, exit_i, why = target, j, 'Take Profit'
                break
            best = max(best, hi) if side == 1 else min(best, lo)
            if policy in ('trail', 'hybrid') and atr > 0:
                trail = best - side * trail_atr * atr
                stop = max(stop, trail) if side == 1 else min(stop, trail)
        if exit_px is None:
            exit_i = n - 1
            exit_px, why = float(d['c'].iloc[exit_i]), 'End of data'
        risk0 = abs(entry - (entry * (1 - SL_PCT * side)))
        # Signal-bar quote volume, not the exit bar's future volume.
        hour_vol = float(d.v.iloc[i]) * float(d.c.iloc[i]) / TF
        costs = execution_costs(pair, entry, exit_px, risk0 / entry, hour_vol,
                                equity, risk_pct,
                                entry_is_maker=False,
                                exit_is_maker=(why == 'Take Profit'),
                                venue=venue)
        entry_dt = pd.Timestamp(d['dt'].iloc[i + 1])
        exit_dt = pd.Timestamp(d['dt'].iloc[exit_i]) + pd.Timedelta(hours=TF)
        entry_ms = int(entry_dt.timestamp() * 1000)
        exit_ms = int(exit_dt.timestamp() * 1000)
        covered = funding_covers(funding, entry_ms, exit_ms)
        fr = funding_cost_r('LONG' if side == 1 else 'SHORT', entry, risk0,
                            entry_ms, exit_ms, funding) if funding else 0.0
        r_gross = (side * (exit_px - entry) / entry - 2 * fee) / SL_PCT
        rows.append({
            'pair': pair, 'venue': venue, 'side': side, 'entry': entry,
            'exit': exit_px, 'risk0': risk0, 'r': r_gross - costs['cost_r'] - fr,
            'r_gross': r_gross, 'cost_r': costs['cost_r'],
            'slippage_r': costs['slippage_r'], 'fee_r': costs['fee_r'],
            'funding_r': fr, 'reason': why, 'entry_dt': str(entry_dt),
            'exit_available_dt': str(exit_dt), 'bars': exit_i - i,
            'funding_complete': bool(covered),
            'stress_r': {k: r_gross - costs['fee_r'] - costs['slippage_r'] * k - fr
                         for k in (1.0, 2.0, 3.0)},
        })
        i = exit_i + 1
    return rows


def run_policies(venue, pairs, policies, json_path=None, regime_filter=False,
                 quality_filter=False, quality_mode='full'):
    from strategy_replay import DEFAULT_PAIRS
    plist = DEFAULT_PAIRS[:pairs]
    out = {'venue': venue, 'regime_filter': regime_filter, 'policies': {}, 'trades': {}}
    for label, policy, atr in policies:
        rows = []
        raw_n = 0
        for pair in plist:
            pr = simulate_policy(venue, pair, policy=policy, trail_atr=atr,
                                 regime_filter=regime_filter,
                                 quality_filter=quality_filter,
                                 quality_mode=quality_mode)
            raw_n += len(pr)
            rows.extend(r for r in pr if r.get('funding_complete'))
        rows.sort(key=lambda r: r['entry_dt'])
        out['trades'][label] = rows
        out['policies'][label] = {
            'metrics': analyze.metrics(rows),
            'signals': raw_n,
            'excluded_unfunded': raw_n - len(rows),
            'by_window': {w: analyze.metrics(analyze.in_window(rows, w))
                          for w in ('development', 'validation', 'holdout')},
            'concentration': analyze.concentration(rows),
            'stress': {str(k): analyze.metrics(
                [{'r': t['stress_r'][k], 'entry_dt': t['entry_dt']} for t in rows])
                for k in (1.0, 2.0, 3.0)},
        }
        m = out['policies'][label]['metrics']
        if not m:
            print(f'{label:14} no trades')
            continue
        print(f'{label:14} n={m["n"]:4d} exp={m["expectancy_r"]:+.3f} PF={m["pf"]} '
              f'tot={m["total_r"]:+.1f} DD={m["maxdd_r"]:+.1f}')
        for w, wm in out['policies'][label]['by_window'].items():
            if not wm:
                print(f'   {w:12} (outside this era)')
                continue
            print(f'   {w:12} n={wm["n"]:4d} exp={wm["expectancy_r"]:+.3f} '
                  f'PF={wm["pf"]} tot={wm["total_r"]:+.1f}')
    if json_path:
        import json
        os.makedirs(os.path.dirname(json_path), exist_ok=True)
        json.dump(out, open(json_path, 'w'), indent=2, default=str)
        print('written', json_path)
    return out


if __name__ == '__main__':
    main()
