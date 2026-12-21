#!/usr/bin/env python3
"""Shared, read-only helpers for the P23-REGIME investigation.

No strategy, config, risk, paper state or service is modified. All functions
use only the pre-registered causal definitions and verified unified panel.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RESEARCH = Path('/home/ubuntu/edge-research-v4')
for p in (str(ROOT), str(RESEARCH), str(RESEARCH / 'tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

EVID = ROOT / 'research/external_tech/evidence/p23'
UNIFIED = Path('/tmp/ve-p23/unified')
PAIRS = [
    'BTC/USDT:USDT', 'ETH/USDT:USDT', 'SOL/USDT:USDT', 'XRP/USDT:USDT',
    'DOGE/USDT:USDT', 'ADA/USDT:USDT', 'BNB/USDT:USDT', 'LTC/USDT:USDT',
    'AVAX/USDT:USDT', 'LINK/USDT:USDT', 'DOT/USDT:USDT', 'BCH/USDT:USDT',
    'TRX/USDT:USDT', 'NEAR/USDT:USDT', 'APT/USDT:USDT', 'ARB/USDT:USDT',
    'OP/USDT:USDT', 'SUI/USDT:USDT', 'INJ/USDT:USDT', 'ATOM/USDT:USDT',
]
HOUR_MS = 3_600_000
TF4_MS = 14_400_000
SEED = 20261221


def tag(pair):
    return pair.replace('/', '_').replace(':', '-')


_CACHE = {}


def load_1h(pair):
    key = ('1h', pair)
    if key not in _CACHE:
        p = UNIFIED / f'binance_{tag(pair)}_1h.csv.gz'
        d = pd.read_csv(p)
        d = d.sort_values('ts').reset_index(drop=True)
        _CACHE[key] = d
    return _CACHE[key]


def load_funding(pair):
    key = ('funding', pair)
    if key not in _CACHE:
        p = UNIFIED / f'binance_{tag(pair)}_funding.csv'
        f = pd.read_csv(p)
        _CACHE[key] = sorted((int(r.ts), float(r.rate))
                             for r in f.itertuples())
    return _CACHE[key]


def load_funding_df(pair):
    key = ('funding_df', pair)
    if key not in _CACHE:
        p = UNIFIED / f'binance_{tag(pair)}_funding.csv'
        _CACHE[key] = pd.read_csv(p)
    return _CACHE[key]


def resample_4h(raw):
    """Exact frozen V4 resampler (complete 4-bar buckets only)."""
    from tools.research_v4.crypto_trend import resample_4h as _r
    return _r(raw)


def c2_state(pair, raw=None):
    """Build the exact frozen C2 state columns from unified 1h data."""
    import ta
    from gold_oil_lab import indicators
    from tools.research_v4.crypto_trend import _atr
    if raw is None:
        raw = load_1h(pair)
    df = resample_4h(raw)
    d = indicators(df)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    return raw, d, load_funding(pair)


def _trend_labels(close, ema50, ema200, slope6):
    out = []
    for c, e50, e200, sl in zip(close, ema50, ema200, slope6):
        if pd.isna(e50) or pd.isna(e200) or pd.isna(sl):
            out.append('unknown')
        elif c > e50 > e200 and sl > 0:
            out.append('bull')
        elif c < e50 < e200 and sl < 0:
            out.append('bear')
        else:
            out.append('range')
    return out


def build_market_context():
    """Causal 4h BTC market regime + pair-local trend context frames."""
    key = ('market_context',)
    if key in _CACHE:
        return _CACHE[key]
    import ta
    from tools.research_v4.crypto_trend import _atr
    # BTC frame
    btc = load_1h('BTC/USDT:USDT')
    b4 = resample_4h(btc)
    c = b4['c'].astype(float)
    h, l = b4['h'].astype(float), b4['l'].astype(float)
    b4['ema50'] = c.ewm(span=50, adjust=False).mean()
    b4['ema200'] = c.ewm(span=200, adjust=False).mean()
    b4['atr'] = _atr(b4)
    b4['atr_pct'] = b4['atr'] / c
    b4['slope6'] = b4['ema50'] - b4['ema50'].shift(6)
    b4['trend'] = _trend_labels(c, b4['ema50'], b4['ema200'], b4['slope6'])
    rank = []
    av = b4['atr_pct'].to_numpy()
    for i in range(len(b4)):
        lo = max(0, i - 199)
        win = av[lo:i + 1]
        win = win[np.isfinite(win)]
        if len(win) >= 20 and np.isfinite(av[i]):
            rank.append(float((win <= av[i]).mean()))
        else:
            rank.append(np.nan)
    b4['vol_rank'] = rank
    b4['vol_bucket'] = ['unknown' if not np.isfinite(x) else
                        ('high' if x >= 0.70 else ('low' if x <= 0.30 else 'mid'))
                        for x in b4['vol_rank']]
    rev = []
    for i in range(len(b4)):
        if i < 30 or b4['trend'].iloc[i] == 'unknown' or b4['trend'].iloc[i - 30] == 'unknown':
            rev.append('unknown')
        elif b4['trend'].iloc[i] == b4['trend'].iloc[i - 30]:
            rev.append('stable')
        elif b4['trend'].iloc[i] == 'bull' and b4['trend'].iloc[i - 30] != 'bull':
            rev.append('reversal_up')
        elif b4['trend'].iloc[i] == 'bear' and b4['trend'].iloc[i - 30] != 'bear':
            rev.append('reversal_down')
        else:
            rev.append('other')
    b4['reversal'] = rev
    b4['ret_7d'] = c / c.shift(42) - 1.0
    b4['ret_30d'] = c / c.shift(180) - 1.0
    btc_ctx = b4[['ts', 'dt', 'c', 'ema50', 'ema200', 'atr', 'atr_pct',
                  'vol_rank', 'trend', 'vol_bucket', 'reversal',
                  'ret_7d', 'ret_30d']].copy()
    btc_ctx.rename(columns={'c': 'close'}, inplace=True)
    # Pair-local trend frames
    pair_ctx = {}
    for p in PAIRS:
        raw = load_1h(p)
        d4 = resample_4h(raw)
        cc = d4['c'].astype(float)
        e50 = cc.ewm(span=50, adjust=False).mean()
        e200 = cc.ewm(span=200, adjust=False).mean()
        sl = e50 - e50.shift(6)
        frame = pd.DataFrame({
            'ts': d4['ts'].astype('int64'),
            'close': cc,
            'ema50': e50,
            'ema200': e200,
            'pair_trend': _trend_labels(cc, e50, e200, sl),
            'ret_7d': cc / cc.shift(42) - 1.0,
            'ret_30d': cc / cc.shift(180) - 1.0,
        })
        pair_ctx[p] = frame
    out = {'btc': btc_ctx, 'pairs': pair_ctx}
    _CACHE[key] = out
    return out


def _at_closed_bar(frame, ts_ms):
    """Latest 4h bar closed by ts_ms: bar ts + 4h <= ts_ms."""
    if frame is None or frame.empty:
        return None
    cutoff = int(ts_ms) - TF4_MS
    ts = frame['ts'].to_numpy()
    j = int(np.searchsorted(ts, cutoff, side='right')) - 1
    if j < 0:
        return None
    return frame.iloc[j]


def context_for_trade(pair, entry_ms):
    ctx = build_market_context()
    b = _at_closed_bar(ctx['btc'], entry_ms)
    p = _at_closed_bar(ctx['pairs'].get(pair), entry_ms)
    out = {
        'ctx_bar_ts': None if b is None else int(b['ts']),
        'btc_trend': None if b is None else b['trend'],
        'btc_vol': None if b is None else b['vol_bucket'],
        'btc_vol_rank': None if b is None else (None if not np.isfinite(b['vol_rank']) else round(float(b['vol_rank']), 4)),
        'btc_reversal': None if b is None else b['reversal'],
        'btc_ret_7d': None if b is None or pd.isna(b['ret_7d']) else round(float(b['ret_7d']), 6),
        'btc_ret_30d': None if b is None or pd.isna(b['ret_30d']) else round(float(b['ret_30d']), 6),
        'pair_trend': None if p is None else p['pair_trend'],
        'pair_ret_7d': None if p is None or pd.isna(p['ret_7d']) else round(float(p['ret_7d']), 6),
        'pair_ret_30d': None if p is None or pd.isna(p['ret_30d']) else round(float(p['ret_30d']), 6),
    }
    return out


def hold_returns(pair, entry_ms, exit_ms):
    """Ex-post pair and BTC return over hold (not an entry feature)."""
    out = {}
    for label, p in (('pair', pair), ('btc', 'BTC/USDT:USDT')):
        try:
            bars = load_1h(p)
            e = bars[(bars.ts >= entry_ms) & (bars.ts < exit_ms)]
            if len(e):
                a = float(e['open'].iloc[0])
                b = float(e['close'].iloc[-1])
                out[f'{label}_hold_return_pct'] = round((b / a - 1.0) * 100.0, 4) if a else None
            else:
                out[f'{label}_hold_return_pct'] = None
        except Exception:
            out[f'{label}_hold_return_pct'] = None
    return out


def excursions_1h(pair, entry_ms, exit_ms, side, entry, risk0):
    """MFE/MAE in R from unified 1h bars [entry_ms, exit_ms)."""
    bars = load_1h(pair)
    sub = bars[(bars.ts >= int(entry_ms)) & (bars.ts < int(exit_ms))]
    if not len(sub) or not risk0:
        return {'mfe_r': 0.0, 'mae_r': 0.0, 'time_to_mfe_bars': None,
                'time_to_mae_bars': None, 'mfe_timeframe': '1h',
                'mfe_bars_used': int(len(sub))}
    sgn = 1 if str(side).upper() == 'LONG' else -1
    if sgn == 1:
        fav = (sub['high'].to_numpy(float) - entry) / risk0
        adv = (sub['low'].to_numpy(float) - entry) / risk0
    else:
        fav = (entry - sub['low'].to_numpy(float)) / risk0
        adv = (entry - sub['high'].to_numpy(float)) / risk0
    i_f = int(np.argmax(fav))
    i_a = int(np.argmin(adv))
    return {
        'mfe_r': round(float(fav[i_f]), 4),
        'mae_r': round(float(adv[i_a]), 4),
        'time_to_mfe_bars': int(i_f),
        'time_to_mae_bars': int(i_a),
        'mfe_timeframe': '1h',
        'mfe_bars_used': int(len(sub)),
    }


def excursions_bars(bars, bar_ms, entry_ms, exit_ms, side, entry, risk0):
    sub = bars[(bars.ts >= int(entry_ms)) & (bars.ts < int(exit_ms))]
    if not len(sub) or not risk0:
        return {'mfe_r': 0.0, 'mae_r': 0.0, 'time_to_mfe_bars': None,
                'time_to_mae_bars': None, 'mfe_timeframe': f'{bar_ms // 3600000}h',
                'mfe_bars_used': int(len(sub))}
    sgn = 1 if str(side).upper() == 'LONG' else -1
    if sgn == 1:
        fav = (sub['high'].to_numpy(float) - entry) / risk0
        adv = (sub['low'].to_numpy(float) - entry) / risk0
    else:
        fav = (entry - sub['low'].to_numpy(float)) / risk0
        adv = (entry - sub['high'].to_numpy(float)) / risk0
    i_f = int(np.argmax(fav)); i_a = int(np.argmin(adv))
    return {'mfe_r': round(float(fav[i_f]), 4), 'mae_r': round(float(adv[i_a]), 4),
            'time_to_mfe_bars': int(i_f), 'time_to_mae_bars': int(i_a),
            'mfe_timeframe': f'{bar_ms // 3600000}h',
            'mfe_bars_used': int(len(sub))}


def prior_close_before(entry_ms, pair):
    bars = load_1h(pair)
    i = int(np.searchsorted(bars['ts'].to_numpy(), int(entry_ms), side='left')) - 1
    return float(bars['close'].iloc[i]) if i >= 0 else None


def enrich_trade(t, stream, entry_ms=None, exit_ms=None, mfe_override=None,
                 mae_override=None, bars_df=None, bar_ms=HOUR_MS,
                 compute_mfe=True):
    """Attach causal context, hold returns and P23 trade-quality metrics."""
    side = str(t['side']).upper()
    sgn = 1 if side == 'LONG' else -1
    entry = float(t['entry']); exit_px = float(t.get('exit', t.get('exit_price', 0.0)) or 0.0)
    risk0 = float(t.get('risk0') or abs(entry - float(t.get('stop', entry))))
    r = float(t['r'])
    entry_ms = int(entry_ms if entry_ms is not None else
                   pd.Timestamp(t['entry_dt']).timestamp() * 1000)
    if exit_ms is None:
        exit_ms = int(pd.Timestamp(t.get('exit_available_dt', t.get('exit_dt', t.get('dt')))).timestamp() * 1000)
    if compute_mfe:
        if bars_df is not None:
            ex = excursions_bars(bars_df, bar_ms, entry_ms, exit_ms, side, entry, risk0)
        else:
            ex = excursions_1h(t['pair'], entry_ms, exit_ms, side, entry, risk0)
    else:
        ex = {'mfe_r': None, 'mae_r': None, 'time_to_mfe_bars': None,
              'time_to_mae_bars': None, 'mfe_timeframe': 'unavailable',
              'mfe_bars_used': 0}
    if mfe_override is not None:
        ex['mfe_r'] = float(mfe_override)
        ex['mfe_timeframe'] = '1m_committed_replay'
    if mae_override is not None:
        ex['mae_r'] = float(mae_override)
    mfe = ex['mfe_r']; mae = ex['mae_r']
    capture = (r / mfe) if (mfe is not None and mfe > 0) else None
    giveback = (max(0.0, mfe - r) if mfe is not None else None)
    giveback_share = (giveback / mfe if (giveback is not None and mfe and mfe > 0) else None)
    pc = None
    try:
        if bars_df is not None:
            prior = bars_df[bars_df.ts < int(entry_ms)]
            if len(prior):
                pc = float(prior['close'].iloc[-1])
        else:
            pc = prior_close_before(entry_ms, t['pair'])
    except Exception:
        pc = None
    gap_bp = (sgn * (entry / pc - 1.0) * 10000.0) if pc else None
    ctx = context_for_trade(t['pair'], entry_ms)
    hold = hold_returns(t['pair'], entry_ms, exit_ms)
    if bars_df is not None and len(bars_df):
        # pair-local causal trend/returns for non-crypto instruments
        try:
            bdf = bars_df.sort_values('ts').reset_index(drop=True)
            cc = bdf['close'].astype(float)
            e50 = cc.ewm(span=50, adjust=False).mean()
            e200 = cc.ewm(span=200, adjust=False).mean()
            sl = e50 - e50.shift(6)
            sub = bdf[bdf.ts <= int(entry_ms) - int(bar_ms)]
            if len(sub):
                j = len(sub) - 1
                c0, a50, a200, s0 = float(cc.iloc[j]), float(e50.iloc[j]), float(e200.iloc[j]), float(sl.iloc[j])
                if pd.isna(a50) or pd.isna(a200) or pd.isna(s0):
                    ctx['pair_trend'] = 'unknown'
                elif c0 > a50 > a200 and s0 > 0:
                    ctx['pair_trend'] = 'bull'
                elif c0 < a50 < a200 and s0 < 0:
                    ctx['pair_trend'] = 'bear'
                else:
                    ctx['pair_trend'] = 'range'
                for lag, key in ((42, 'pair_ret_7d'), (180, 'pair_ret_30d')):
                    if j - lag >= 0 and float(cc.iloc[j - lag]) != 0:
                        ctx[key] = round((float(cc.iloc[j]) / float(cc.iloc[j - lag]) - 1.0), 6)
            hold_bars = bdf[(bdf.ts >= int(entry_ms)) & (bdf.ts < int(exit_ms))]
            if len(hold_bars):
                a = float(hold_bars['open'].iloc[0]); b = float(hold_bars['close'].iloc[-1])
                hold['pair_hold_return_pct'] = round((b / a - 1.0) * 100.0, 4) if a else None
        except Exception:
            pass
    target_r = None
    if t.get('target') is not None and risk0:
        target_r = abs(float(t['target']) - entry) / risk0
    out = {
        'stream': stream,
        'trade_id': t.get('trade_id') or t.get('id') or
                    f"{t['pair']}:{entry_ms}:{side}",
        'pair': t['pair'], 'side': side, 'side_sign': sgn,
        'entry': entry, 'exit': exit_px, 'risk0': risk0,
        'entry_ms': entry_ms, 'exit_ms': exit_ms,
        'entry_time': pd.Timestamp(entry_ms, unit='ms', tz='UTC').isoformat(),
        'exit_time': pd.Timestamp(exit_ms, unit='ms', tz='UTC').isoformat(),
        'r': round(r, 6),
        'r_gross': None if t.get('r_gross') is None else round(float(t['r_gross']), 6),
        'cost_r': None if t.get('cost_r') is None else round(float(t['cost_r']), 6),
        'funding_r': None if t.get('funding_r') is None else round(float(t['funding_r']), 6),
        'reason': t.get('reason') or t.get('exit_reason'),
        'bars_held': t.get('bars', t.get('bars_1m_post_entry')),
        'regime_rule': t.get('regime'),
        'mode': t.get('mode'),
        'book': t.get('book'),
        'mfe_r': mfe, 'mae_r': mae,
        'time_to_mfe_bars': ex['time_to_mfe_bars'],
        'time_to_mae_bars': ex['time_to_mae_bars'],
        'mfe_timeframe': ex['mfe_timeframe'],
        'mfe_bars_used': ex['mfe_bars_used'],
        'capture_ratio': None if capture is None else round(float(capture), 4),
        'giveback_r': None if giveback is None else round(float(giveback), 4),
        'giveback_share_mfe': None if giveback_share is None else round(float(giveback_share), 4),
        'mfe_ge_0p5r': bool(mfe is not None and mfe >= 0.5),
        'mfe_ge_1r': bool(mfe is not None and mfe >= 1.0),
        'mfe_ge_2r': bool(mfe is not None and mfe >= 2.0),
        'mfe_positive_but_loss': bool(mfe is not None and mfe > 0 and r <= 0),
        'winner_with_mae_le_neg1r': bool(mae is not None and r > 0 and mae <= -1.0),
        'target_r': None if target_r is None else round(target_r, 4),
        'exit_efficiency_tp': (round(r / target_r, 4)
                               if (target_r and t.get('reason') in
                                   ('Take Profit', 'TP') and target_r > 0) else None),
        'entry_gap_bp': None if gap_bp is None else round(float(gap_bp), 4),
        'entry_fill_delay_s': t.get('entry_fill_delay_s'),
        'entry_price_vs_bar_open_bp': t.get('entry_price_vs_bar_open_bp'),
        'entry_price_vs_bar_open_r': t.get('entry_price_vs_bar_open_r'),
        'first_touch': t.get('first_touch'),
        'gap_through_stop': t.get('gap_through_stop'),
        'funding_rate_entry': t.get('funding_rate_entry'),
        'carry_entry': t.get('carry_entry'),
        'year': int(pd.Timestamp(entry_ms, unit='ms', tz='UTC').year),
        'quarter': f"{pd.Timestamp(entry_ms, unit='ms', tz='UTC').year}Q{(pd.Timestamp(entry_ms, unit='ms', tz='UTC').month - 1)//3 + 1}",
    }
    out.update(ctx)
    out.update(hold)
    return out


def stats_summary(rs):
    r = np.asarray([x for x in rs if x is not None and np.isfinite(x)], float)
    if not len(r):
        return {'n': 0}
    wins = r[r > 0].sum()
    losses = -r[r < 0].sum()
    eq = np.concatenate([[0.0], np.cumsum(r)])
    peak = np.maximum.accumulate(eq)
    return {
        'n': int(len(r)),
        'wins': int((r > 0).sum()), 'losses': int((r < 0).sum()),
        'win_pct': round(float((r > 0).mean() * 100), 2),
        'expectancy_r': round(float(r.mean()), 4),
        'total_r': round(float(r.sum()), 4),
        'profit_factor': round(float(wins / losses), 4) if losses > 0 else None,
        'max_drawdown_r': round(float(np.max(peak - eq)), 4),
        'std_r': round(float(r.std(ddof=1)), 4) if len(r) > 1 else None,
        'median_r': round(float(np.median(r)), 4),
        'best_r': round(float(r.max()), 4), 'worst_r': round(float(r.min()), 4),
    }


def _optimal_block(r):
    try:
        from tools.mc_robustness import optimal_block_length
        return max(1.0, float(optimal_block_length(np.asarray(r, float))['stationary']))
    except Exception:
        return 1.0


def stationary_bootstrap_means(r, block, reps=2000, seed=SEED):
    r = np.asarray(r, float)
    n = len(r)
    if n == 0:
        return np.array([])
    rng = np.random.default_rng(seed)
    bl = max(1, int(round(block)))
    means = np.empty(reps)
    for k in range(reps):
        # circular stationary/circular block bootstrap
        starts = rng.integers(0, n, size=int(np.ceil(n / bl)))
        idx = (starts[:, None] + np.arange(bl)[None, :]).ravel()[:n] % n
        means[k] = r[idx].mean()
    return means


def bootstrap_ci(r, reps=2000, seed=SEED):
    r = np.asarray([x for x in r if x is not None and np.isfinite(x)], float)
    if len(r) < 2:
        return None
    block = _optimal_block(r)
    means = stationary_bootstrap_means(r, block, reps=reps, seed=seed)
    return {'ci95_low': round(float(np.percentile(means, 2.5)), 4),
            'ci95_high': round(float(np.percentile(means, 97.5)), 4),
            'block': round(block, 3), 'reps': reps, 'seed': seed}


def permutation_anova_p(vals, labels, n_perm=10000, seed=SEED):
    """Permutation test of between-group variance of group means."""
    vals = np.asarray(vals, float)
    labels = np.asarray(labels, object)
    keep = np.isfinite(vals) & np.array([x not in (None, '', 'unknown') for x in labels])
    vals = vals[keep]; labels = labels[keep]
    if len(vals) < 6:
        return {'p_value': None, 'n': int(len(vals)), 'statistic': None,
                'note': 'insufficient n'}
    cats = sorted(set(labels.tolist()))
    if len(cats) < 2:
        return {'p_value': None, 'n': int(len(vals)), 'statistic': None,
                'note': 'fewer than 2 categories'}
    code = np.array([cats.index(x) for x in labels], dtype=np.int64)
    k = len(cats)
    cnts = np.bincount(code, minlength=k).astype(float)
    if (cnts == 0).any():
        return {'p_value': None, 'n': int(len(vals)), 'statistic': None,
                'note': 'empty category'}
    total = vals.sum(); n = len(vals)
    base = total * total / n

    def stat(lab):
        sums = np.bincount(lab, weights=vals, minlength=k)
        return float(np.sum(sums * sums / cnts) - base)
    obs = stat(code)
    rng = np.random.default_rng(seed)
    ge = 0
    for _ in range(int(n_perm)):
        if stat(rng.permutation(code)) >= obs - 1e-12:
            ge += 1
    return {'p_value': (ge + 1) / (n_perm + 1), 'n': int(len(vals)),
            'statistic': round(obs, 4), 'categories': cats,
            'category_counts': {c: int(cnts[i]) for i, c in enumerate(cats)},
            'per_perm': int(n_perm), 'seed': seed}


def permutation_diff_means(vals, labels, group, n_perm=10000, seed=SEED):
    """Two-sided permutation test for mean R group vs rest."""
    vals = np.asarray(vals, float)
    labels = np.asarray(labels, object)
    keep = np.isfinite(vals) & np.array([x not in (None, '', 'unknown') for x in labels])
    vals = vals[keep]; labels = labels[keep]
    mask = labels == group
    if mask.sum() == 0 or (~mask).sum() == 0:
        return {'p_value': None, 'n': int(len(vals)), 'group_n': int(mask.sum())}
    obs = abs(vals[mask].mean() - vals[~mask].mean())
    rng = np.random.default_rng(seed)
    ge = 0
    for _ in range(int(n_perm)):
        perm = rng.permutation(mask)
        if abs(vals[perm].mean() - vals[~perm].mean()) >= obs - 1e-12:
            ge += 1
    return {'p_value': (ge + 1) / (n_perm + 1), 'n': int(len(vals)),
            'group_n': int(mask.sum()), 'group_mean': round(float(vals[mask].mean()), 4),
            'rest_mean': round(float(vals[~mask].mean()), 4),
            'diff': round(float(vals[mask].mean() - vals[~mask].mean()), 4),
            'per_perm': int(n_perm), 'seed': seed}
