"""Signal capture and exit-policy simulation.

Why two stages: an entry decision and an exit rule are separate economic
questions. Capturing every signal the strategy's own `check_entry()` produces
(expensive: the 250-bar frame per bar) and then simulating different exit
policies on that frozen stream (cheap) means an exit hypothesis is tested
against EXACTLY the same entries - no re-selection, no drift between variants.

The cost model, fill semantics and event ordering are identical to
`replay.replay_pair`; `base` exits reproduce its output on the same stream,
which `tests/test_research_v4.py` pins.

Exit policies here are deliberately few and economically motivated, not a
grid: fixed target + break-even (the shipped rule), ATR trailing stop, a
time-based exit, and a partial-profit rule. Any addition must be declared in
the pre-registration before it is run.
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from strategy_matrix import prepare  # noqa: E402
from strategy_replay import funding_cost_r  # noqa: E402
from tools.research_v4.replay import execution_costs, tier_of  # noqa: E402

BAR_SECONDS = 3600


def capture_signals(model, name, raw, config, venue='binance', leader=None,
                    warm=250, funding=None, entry_style='maker', pair='PAIR',
                    record_diagnostics=False):
    """Every entry signal the strategy emits, with the bar it was emitted on.

    No position management happens here: overlaps are resolved by the exit
    simulator, exactly as a rule change would resolve them in a fresh run.
    """
    cfg = config
    htf_rule = cfg.get('htf_timeframe', '4h')
    df = prepare(raw, cfg)
    from strategy_matrix import htf_frame
    from core.indicators import Indicators
    htf = htf_frame(raw, htf_rule)
    htf = htf.copy()
    htf['timestamp'] = pd.to_datetime(htf['dt'], utc=True)
    htf = Indicators.add_all_indicators(htf, cfg['strategy'])
    htf_close_ns = pd.to_datetime(htf['timestamp'], utc=True).astype('int64')
    htf_step_ns = int(pd.Timedelta(hours={'1h': 1, '4h': 4, '1d': 24}.get(htf_rule, 4))
                     .total_seconds() * 1e9)
    htf_end_ns = (htf_close_ns + htf_step_ns).to_numpy(dtype='int64')
    ldf = lhtf = None
    l_ts_ns = lh_ts = None
    if leader is not None:
        ldf = prepare(leader, cfg)
        lh = htf_frame(leader, htf_rule)
        lh = lh.copy()
        lh['timestamp'] = pd.to_datetime(lh['dt'], utc=True)
        lhtf = Indicators.add_all_indicators(lh, cfg['strategy'])
        l_ts_ns = pd.to_datetime(ldf['timestamp'], utc=True).astype('int64')
        lh_ts = pd.to_datetime(lhtf['timestamp'], utc=True).astype('int64')
        l_end_ns = (l_ts_ns + BAR_SECONDS * 10 ** 9).to_numpy(dtype='int64')
        lh_end_ns = (lh_ts + htf_step_ns).to_numpy(dtype='int64')

    for attr in ('_last_bar', '_zone_fills', '_cooldown', '_blocked'):
        target = getattr(model, attr, None)
        if isinstance(target, dict):
            target.clear()

    out, checks = [], []
    n = len(df)
    for i in range(warm, n):
        bar = df.iloc[i]
        cut = pd.Timestamp(bar['timestamp']) + pd.Timedelta(seconds=BAR_SECONDS)
        window = df.iloc[max(0, i - warm + 1):i + 1].reset_index(drop=True)
        cut_ns = int(cut.value)
        k = int(np.searchsorted(htf_end_ns, cut_ns, side='right'))
        if k <= 0:
            continue
        hh = htf.iloc[:k].copy()
        if leader is not None:
            kl = int(np.searchsorted(l_end_ns, cut_ns, side='right'))
            kh = int(np.searchsorted(lh_end_ns, cut_ns, side='right'))
            lw = ldf.iloc[max(0, kl - 300):kl].reset_index(drop=True)
            lhw = lhtf.iloc[max(0, kh - 300):kh].reset_index(drop=True)
            if not len(lw) or not len(lhw):
                continue
            # Matches the corrected engine: the leader's last closed lower
            # timeframe print must align with the decision time exactly.
            if int(l_ts_ns.iloc[kl - 1]) + BAR_SECONDS * 10 ** 9 != cut_ns:
                continue
            if cut_ns - (int(lh_ts.iloc[kh - 1]) + htf_step_ns) >= htf_step_ns:
                continue
            if record_diagnostics:
                checks.append((cut.isoformat(), str(lw['timestamp'].iloc[-1])))
            model.prepare_market(1, {'BTC/USDT': {'df': lw, 'htf': lhw}})
        try:
            sig = model.check_entry(1, 'PAIR', window, htf_df=hh, is_paper=True)
        except Exception:
            sig = None
        if not sig or sig.get('stopped_on_entry_bar'):
            continue
        close = float(bar['close'])
        ep = float(sig['entry_price'])
        if name != 'adaptive':
            through = (close <= ep) if sig['side'] == 'LONG' else (close >= ep)
            if not through:
                continue
        if i + 1 >= n:
            continue
        opening = df.iloc[i + 1]
        entry = float(opening['open'])
        if pd.Timestamp(opening['timestamp']) != cut or not math.isfinite(entry) or entry <= 0:
            continue
        stop0 = float(sig['stop_loss'])
        risk0 = abs(entry - stop0)
        if risk0 <= 0:
            continue
        atr = float(bar.get('atr') or 0) or risk0
        # Entry-time features, all computed from the SAME closed window the
        # strategy saw. They exist so entry-quality hypotheses (H6 extension,
        # H7 funding, volatility regime) can be tested on this frozen stream
        # without another expensive pass - and without any chance of a
        # different decision frame.
        try:
            prev = window.iloc[-21:-1]
            dc20h = float(prev['high'].max())
            dc20l = float(prev['low'].min())
        except Exception:
            dc20h, dc20l = entry, entry
        ext_atr = ((entry - dc20h) if sig['side'] == 'LONG'
                   else (dc20l - entry)) / atr if atr else None
        out.append({
            'pair': pair, 'venue': venue, 'strategy': name, 'i': i + 1,
            'side': sig['side'], 'entry': entry, 'stop0': stop0,
            'tp': float(sig['take_profit']), 'risk0': risk0,
            'entry_dt': str(cut), 'atr': atr,
            'quote_vol': float(opening.get('volume') or 0) * entry,
            'entry_style': entry_style,
            'signal_dt': str(bar['timestamp']),
            'rsi': float(bar['rsi']) if 'rsi' in bar and pd.notna(bar['rsi']) else None,
            'rvol': float(bar['rvol']) if 'rvol' in bar and pd.notna(bar['rvol']) else None,
            'adx': float(bar['adx']) if 'adx' in bar and pd.notna(bar['adx']) else None,
            'atr_pct': round(atr / close, 5) if close else None,
            'ext20_atr': round(float(ext_atr), 3) if ext_atr is not None else None,
            'dc20h': dc20h, 'dc20l': dc20l,
        })
    if record_diagnostics:
        return out, checks
    return out


def simulate_exit_policy(signals, raw, config, policy='base', cooldown_bars=3,
                         funding=None, stress=1.0, account_equity=1000.0,
                         risk_pct=1.0, be_r=None, trail_atr=2.0, time_bars=0,
                         tp_r_override=None, survey_after_stop_bars=0):
    """Replay one pair's signal stream under an exit policy. Returns trades.

    Policies (all stop-before-target inside a bar, gap fills at the open):
      base    : shipped fixed TP, break-even at `risk.breakeven_at_r`.
      trail   : ATR trailing stop from the best excursion, no fixed target.
      hybrid  : fixed TP as base, plus an ATR trail that only tightens.
      time    : shipped TP/BE, plus an exit at `time_bars` bars.
    `tp_r_override` replaces the shipped target distance (in R) - used only for
    pre-registered sensitivity, never to fit.
    """
    df = raw
    if 'timestamp' not in df.columns:
        df = df.copy()
        df['timestamp'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
    bar_seconds = BAR_SECONDS
    policy_trail = (policy == 'trail')
    policy_hybrid = (policy == 'hybrid')
    policy_has_time = (policy == 'time' and bool(time_bars))
    if be_r is None:
        be_r = float((config.get('risk') or {}).get('breakeven_at_r', 0) or 0)
    n = len(df)
    positions = []
    trades = []
    sig_by_bar = {}
    for s in signals:
        sig_by_bar.setdefault(int(s['i']), []).append(s)
    open_pos = None
    cool_until = -1
    for i in range(len(df)):
        bar = df.iloc[i]
        op, hi, lo, close = (float(bar['open']), float(bar['high']),
                             float(bar['low']), float(bar['close']))
        cur = pd.Timestamp(bar['timestamp']) + pd.Timedelta(seconds=bar_seconds)
        if open_pos is not None:
            p = open_pos
            if p['be_pending']:
                p['stop'] = max(p['stop'], p['entry']) if p['side'] == 'LONG' \
                    else min(p['stop'], p['entry'])
                p['be_moved'], p['be_pending'] = True, False
            d = 1.0 if p['side'] == 'LONG' else -1.0
            exit_px = why = None
            gapped = False
            if (p['side'] == 'LONG' and op <= p['stop']) or \
                    (p['side'] == 'SHORT' and op >= p['stop']):
                exit_px, why, gapped = op, 'Stop Loss', True
            elif (p['side'] == 'LONG' and op >= p['tp']) or \
                    (p['side'] == 'SHORT' and op <= p['tp']):
                exit_px, why, gapped = op, 'Take Profit', True
            elif (p['side'] == 'LONG' and lo <= p['stop']) or \
                    (p['side'] == 'SHORT' and hi >= p['stop']):
                exit_px, why = p['stop'], 'Stop Loss'
            elif p.get('tp') is not None and (
                    (p['side'] == 'LONG' and hi >= p['tp']) or
                    (p['side'] == 'SHORT' and lo <= p['tp'])):
                exit_px, why = p['tp'], 'Take Profit'
            if exit_px is None and policy_has_time and p.get('time_limit'):
                if i - p['entry_i'] >= p['time_limit']:
                    exit_px, why = close, 'Time'
            if exit_px is not None:
                risk0 = p['risk0']
                costs = execution_costs(
                    p['pair'], p['entry'], exit_px, risk0 / p['entry'],
                    p['quote_vol'], account_equity, risk_pct,
                    entry_is_maker=(p['entry_style'] == 'maker'),
                    exit_is_maker=(why == 'Take Profit' and p['entry_style'] == 'maker'),
                    stress=stress, venue=p['venue'])
                fr = funding_cost_r(p['side'], p['entry'], risk0,
                                    int(pd.Timestamp(p['entry_dt']).timestamp() * 1000),
                                    int(cur.timestamp() * 1000), funding or [])
                r_gross = ((exit_px - p['entry']) * d) / risk0
                mfe = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['best'])) / risk0
                mae = ((p['worst'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['worst'])) / risk0
                r_net = r_gross - costs['cost_r'] - fr
                trades.append({
                    'pair': p['pair'], 'venue': p['venue'], 'strategy': p['strategy'],
                    'side': p['side'], 'entry': p['entry'], 'exit': exit_px,
                    'risk0': risk0, 'r': r_net, 'r_gross': r_gross,
                    'cost_r': costs['cost_r'], 'funding_r': fr,
                    'fee_r': costs['fee_r'], 'slippage_r': costs['slippage_r'],
                    'reason': why, 'exit_policy': policy,
                    'gapped_exit': gapped, 'bars': i - p['entry_i'],
                    'dt': bar['timestamp'], 'exit_available_dt': str(cur),
                    'entry_dt': p['entry_dt'], 'entry_i': p['entry_i'],
                    'be': p['be_moved'], 'regime': p.get('regime'),
                    'mfe_r': round(mfe, 4), 'mae_r': round(mae, 4),
                    'captured_frac': round(r_net / mfe, 4) if mfe > 0.25 else None,
                    'hit_1r': bool(mfe >= 1.0),
                    'stop_pct': round(risk0 / p['entry'], 5),
                    'stop_atr': round(risk0 / p['atr'], 3) if p['atr'] else None,
                    'tier': tier_of(p['pair']),
                    'notional_usd': costs['notional_usd'],
                })
                cool_until = i + int(cooldown_bars)
                open_pos = None
                continue
            p['best'] = max(p['best'], hi) if p['side'] == 'LONG' else min(p['best'], lo)
            p['worst'] = min(p['worst'], lo) if p['side'] == 'LONG' else max(p['worst'], hi)
            if policy_trail:
                fav = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['best']))
                if fav > 0:
                    trail = p['best'] - d * trail_atr * p['atr']
                    if p['side'] == 'LONG':
                        p['stop'] = max(p['stop'], trail)
                    else:
                        p['stop'] = min(p['stop'], trail)
            if policy_hybrid:
                # Only tighten beyond break-even, never below the initial stop.
                fav = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['best']))
                if fav > 0:
                    trail = p['best'] - d * trail_atr * p['atr']
                    p['stop'] = max(p['stop'], trail) if p['side'] == 'LONG' \
                        else min(p['stop'], trail)
            if be_r > 0 and not p['be_moved'] and p['risk0'] > 0:
                fav = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['best'])) / p['risk0']
                if fav >= be_r:
                    p['be_pending'] = True
            continue
        if i <= cool_until:
            continue
        for s in sig_by_bar.get(i, []):
            if open_pos is not None:
                break
            tp = s['tp']
            if tp_r_override is not None:
                tp = s['entry'] + (1 if s['side'] == 'LONG' else -1) * \
                    float(tp_r_override) * s['risk0']
            open_pos = {
                'pair': s['pair'], 'venue': s['venue'], 'strategy': s['strategy'],
                'side': s['side'], 'entry': s['entry'], 'stop': s['stop0'],
                'tp': None if policy == 'trail' else tp,
                'risk0': s['risk0'], 'entry_i': i, 'entry_dt': s['entry_dt'],
                'atr': s['atr'], 'quote_vol': s['quote_vol'],
                'entry_style': s['entry_style'],
                'best': s['entry'], 'worst': s['entry'],
                'be_moved': False, 'be_pending': False,
                'regime': None, 'time_limit': time_bars or None,
            }
            break
    return trades


def metrics(trades):
    if not trades:
        return None
    t = pd.DataFrame(trades)
    r = t['r'].astype(float)
    eq = r.cumsum()
    dd = float((eq - eq.cummax()).min())
    neg = abs(float(r[r < 0].sum()))
    pos = float(r[r > 0].sum())
    return {'n': int(len(t)), 'win': float((r > 0).mean() * 100),
            'exp': float(r.mean()), 'tot': float(r.sum()),
            'pf': float(pos / neg) if neg else None,
            'maxdd_r': dd,
            'avg_bars': float(t['bars'].mean()) if 'bars' in t else None,
            'avg_cost_r': float(t['cost_r'].mean()) if 'cost_r' in t else None,
            'avg_funding_r': float(t['funding_r'].mean()) if 'funding_r' in t else None,
            'avg_r_gross': float(t['r_gross'].mean()) if 'r_gross' in t else None}

