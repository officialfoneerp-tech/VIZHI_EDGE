#!/usr/bin/env python3
"""V24-T4 frozen AdaptiveStrategy next-open replay engine (research-only).

Replicates the frozen research_v4 next-open replay semantics on fresh data,
with the pre-registered fee-only 7 bps/side cost model (2x/3x stress by
re-costing the same trades), settled funding over the hold, and the single
fixed C1 high-BTC-volatility entry veto for the candidate stream.

The frozen strategy object (`core.adaptive_strategy.AdaptiveStrategy`) and its
`_setup` / market-filter methods are used unmodified.  To keep a two-year,
eight-pair replay tractable the rolling window frame is built once over the
full causal series (identical pivot/regime values for every decision bar as
the frozen 250-bar rolling frame) and per-bar setups are memoised.  No
strategy rule is changed; no config/risk/paper state is touched.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from core.adaptive_strategy import AdaptiveStrategy, _pivot_indices  # noqa: E402
from core.indicators import Indicators                       # noqa: E402
from tools import v24_t4_common as c                         # noqa: E402

HOUR_MS = c.HOUR_MS
TF4_MS = c.TF4_MS
WARM = 250

_ADX_CACHE: dict[int, float] = {}


def make_config() -> dict:
    with open(ROOT / 'config.yaml') as fh:
        return yaml.safe_load(fh)


def prepare_df(raw: pd.DataFrame, config: dict) -> pd.DataFrame:
    d = raw.copy()
    d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    return Indicators.add_all_indicators(d, config['strategy'])


def _htf_with_indicators(raw: pd.DataFrame, config: dict) -> pd.DataFrame:
    htf = c.htf_frame_raw(raw, '4h')
    htf = htf.copy()
    htf['timestamp'] = pd.to_datetime(htf['dt'], utc=True)
    return Indicators.add_all_indicators(htf, config['strategy'])


def c1_gate(btc_ctx: pd.DataFrame):
    """Fixed C1 rule: allow entry only when decision-time btc_vol == high."""
    ts = btc_ctx['ts'].to_numpy(dtype='int64')
    vol_rank = btc_ctx['vol_rank'].to_numpy(dtype=float)
    vol_label = btc_ctx['btc_vol'].astype(str).to_numpy()

    def gate(decision_ms: int) -> dict:
        idx = int(np.searchsorted(ts + TF4_MS, int(decision_ms), side='right')) - 1
        if idx < 0 or idx + 1 < 200:
            return {'allow': False, 'label': 'undefined', 'rank': None,
                    'bar_ts': None}
        rank = vol_rank[idx]
        label = vol_label[idx]
        if not np.isfinite(rank):
            label = 'undefined'
        return {
            'allow': bool(label == 'high'),
            'label': str(label),
            'rank': None if not np.isfinite(rank) else float(rank),
            'bar_ts': int(ts[idx]),
        }
    return gate


class FastFrame:
    """Numpy view of the causal series with the exact attributes/methods
    AdaptiveStrategy._setup/_structure/_target/_regime read from a _Frame."""

    def __init__(self, df: pd.DataFrame, htf: pd.DataFrame,
                 pivot_left: int, pivot_right: int, trend_ema: int):
        self.n = len(df)
        self.ts = df['timestamp']
        self.h = df['high'].astype(float).to_numpy()
        self.l = df['low'].astype(float).to_numpy()
        self.c = df['close'].astype(float).to_numpy()

        def col(name):
            return df[name].astype(float).to_numpy() if name in df else None
        self.atr, self.adx, self.rsi = col('atr'), col('adx'), col('rsi')
        self.rvol, self.macd_h, self.ema = col('rvol'), col('macd_histogram'), col('ema_long')
        self.pivot_right = max(1, int(pivot_right))
        self.piv_hi, self.piv_lo = _pivot_indices(
            self.h, self.l, pivot_left, pivot_right)
        self.close_ns = self._close_times(self.ts)
        self.h_close = self.h_ema = self.h_close_ns = None
        if htf is not None and len(htf) and 'close' in htf:
            hc = htf['close'].astype(float)
            self.h_close = hc.to_numpy()
            self.h_ema = hc.ewm(span=trend_ema, adjust=False).mean().to_numpy()
            if 'timestamp' in htf:
                self.h_close_ns = self._close_times(htf['timestamp'])

    @staticmethod
    def _close_times(ts):
        try:
            opened = pd.DatetimeIndex(ts).as_unit('ns').asi8
            if len(opened) < 2:
                return None
            return opened + int(np.median(np.diff(opened)))
        except Exception:
            return None

    def htf_rows(self, e):
        if self.h_close is None:
            return 0
        if self.h_close_ns is not None and self.close_ns is not None:
            return int(np.searchsorted(self.h_close_ns, self.close_ns[e], side='right'))
        return len(self.h_close) if e == self.n - 1 else 0


def _leader_market_state(kh: int, kl: int, ldf_close: np.ndarray,
                         lhtf: pd.DataFrame, mf_adx_period: int,
                         direction_bars: int, leader: str,
                         cache_prefix: tuple | int = 0) -> tuple[dict, dict]:
    """Exact AdaptiveStrategy.prepare_market() state from the closed slices."""
    htf_len = min(300, int(kh))
    df_len = min(300, int(kl))
    state = {'adx': None, 'direction': None, 'why': 'leader data unavailable'}
    ctx = {}
    try:
        if htf_len < mf_adx_period * 4:
            state['why'] = f'{leader} higher-timeframe candles unavailable'
        elif df_len <= direction_bars:
            state['why'] = f'{leader} candles unavailable'
        else:
            ck = (cache_prefix, int(kh))
            adx = _ADX_CACHE.get(ck)
            if adx is None:
                import ta
                sl = lhtf.iloc[max(0, kh - 300):kh]
                adx = float(ta.trend.ADXIndicator(
                    sl['high'].astype(float), sl['low'].astype(float),
                    sl['close'].astype(float), window=mf_adx_period
                ).adx().iloc[-1])
                _ADX_CACHE[ck] = adx
            now = float(ldf_close[kl - 1])
            then = float(ldf_close[kl - 1 - direction_bars])
            if math.isfinite(adx) and adx > 0 and then > 0 and math.isfinite(now):
                state = {'adx': adx, 'why': None,
                         'direction': 'LONG' if now > then else ('SHORT' if now < then else None)}
            else:
                state['why'] = f'{leader} reading unusable'
            ctx = {'now': now, 'then': then, 'adx': adx}
    except Exception as exc:                             # noqa: BLE001
        state['why'] = f'{leader} could not be read ({type(exc).__name__})'
    return state, ctx


def replay_pair(
    pair: str,
    raw: pd.DataFrame,
    funding_df: pd.DataFrame,
    funding_rows: list[tuple[int, float]],
    leader_raw1h: pd.DataFrame,
    btc_ctx: pd.DataFrame,
    cfg: dict,
    start_ms: int,
    end_ms: int,
    gate=None,
    fee_bps: float = 7.0,
    include_end: bool = True,
    warm: int = WARM,
    model: AdaptiveStrategy | None = None,
    precomputed: dict | None = None,
    setup_cache: dict | None = None,
) -> tuple[list[dict], dict]:
    """Replay one pair with frozen AdaptiveStrategy next-open semantics."""
    pre = precomputed or {}
    df = pre.get('df') if pre.get('df') is not None else prepare_df(raw, cfg)
    htf = pre.get('htf') if pre.get('htf') is not None else _htf_with_indicators(raw, cfg)
    if leader_raw1h is not None and len(leader_raw1h):
        ldf = pre.get('ldf') if pre.get('ldf') is not None else prepare_df(leader_raw1h, cfg)
        lhtf = pre.get('lhtf') if pre.get('lhtf') is not None else _htf_with_indicators(leader_raw1h, cfg)
    else:
        ldf = lhtf = None

    bar_seconds = 3600
    htf_step_ns = int(pd.Timedelta(hours=4).total_seconds() * 1e9)
    htf_close_ns = pd.to_datetime(htf['timestamp'], utc=True).astype('int64')
    htf_end_ns = (htf_close_ns + htf_step_ns).to_numpy(dtype='int64')

    ldf_close = None
    l_ts_ns = lh_ts = l_end_ns = lh_end_ns = None
    if ldf is not None:
        l_ts_ns = pd.to_datetime(ldf['timestamp'], utc=True).astype('int64')
        lh_ts = pd.to_datetime(lhtf['timestamp'], utc=True).astype('int64')
        l_ts_arr = l_ts_ns.to_numpy(dtype='int64')
        lh_ts_arr = lh_ts.to_numpy(dtype='int64')
        l_end_ns = l_ts_arr + int(bar_seconds) * 10 ** 9
        lh_end_ns = lh_ts_arr + htf_step_ns
        ldf_close = ldf['close'].astype(float).to_numpy()
        leader_cache_prefix = (len(lhtf), int(lh_ts_arr[0]) if len(lh_ts_arr) else 0)
    else:
        leader_cache_prefix = 0

    model = model or AdaptiveStrategy(cfg)
    for attr in ('_last_bar', '_zone_fills', '_cooldown', '_blocked', '_market_state'):
        target = getattr(model, attr, None)
        if isinstance(target, dict):
            target.clear()

    fee = float(fee_bps) / 10000.0
    n = len(df)
    ts_arr = df['ts'].to_numpy(dtype='int64')
    first_i = max(warm, int(np.searchsorted(ts_arr, int(start_ms) - HOUR_MS, side='left')))
    cooldown_bars = int((cfg.get('adaptive') or {}).get('cooldown_bars_after_exit', 3))
    fr = pre.get('fr')
    if fr is None:
        fr = FastFrame(df, htf, model.pivot_left, model.pivot_right, model.trend_ema)
    min_bars = model._min_bars
    ttl = int(model.setup_ttl_bars)
    if setup_cache is None:
        setup_cache = {}
    reaches = model._reaches

    def get_setup(k: int):
        if k not in setup_cache:
            setup_cache[k] = model._setup(fr, k)
        return setup_cache[k]

    def paper_fill(i: int):
        k = max(i - ttl, min_bars - 1)
        while k < i:
            setup = get_setup(k)
            placed = (setup is not None
                      and not reaches(fr, k, setup['side'], setup['stop_loss']))
            if not placed:
                k += 1
                continue
            side = setup['side']
            lvl = setup['entry_price']
            filled = None
            for j in range(k + 1, i + 1):
                if reaches(fr, j, side, lvl):
                    filled = j
                    break
            if filled is None:
                return None
            if filled == i:
                return setup, k
            k = filled + 1
        return None

    trades = []
    vetoed = []
    excluded_incomplete_funding = 0
    pos = None
    cool = -1
    last_i = -1
    mf_enabled = bool(getattr(model, 'mf_enabled', True))
    mf_leader = str(getattr(model, 'mf_leader', 'BTC/USDT'))
    mf_min_adx = float(getattr(model, 'mf_min_adx', 35.0))
    mf_adx_period = int(getattr(model, 'mf_adx_period', 14))
    mf_require_direction = bool(getattr(model, 'mf_require_direction', True))
    mf_direction_bars = int(getattr(model, 'mf_direction_bars', 168))

    def try_market_allows(side: str) -> bool:
        if not mf_enabled:
            return True
        st = model._market_state.get(1)
        if not st or st.get('adx') is None:
            return False
        if st['adx'] < mf_min_adx:
            return False
        if mf_require_direction and st.get('direction') != side:
            return False
        return True

    for i in range(first_i, n):
        last_i = i
        bar = df.iloc[i]
        close, hi, lo, op = (float(bar['close']), float(bar['high']),
                             float(bar['low']), float(bar['open']))
        ts = pd.Timestamp(bar['timestamp'])
        cut = ts + pd.Timedelta(seconds=bar_seconds)
        cut_ms = int(cut.timestamp() * 1000)

        # ---------------- manage an open position ----------------
        if pos is not None:
            p = pos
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
            elif (p['side'] == 'LONG' and hi >= p['tp']) or \
                    (p['side'] == 'SHORT' and lo <= p['tp']):
                exit_px, why = p['tp'], 'Take Profit'
            if exit_px is not None:
                risk0 = p['risk0']
                gross = (exit_px - p['entry']) * d
                exit_ms = cut_ms
                cov = c.funding_hold_complete(funding_df, p['entry_ms'], exit_ms)
                if not cov['complete']:
                    excluded_incomplete_funding += 1
                    pos = None
                    cool = i + cooldown_bars
                    continue
                total_rate, used_ts = c.funding_rows_in_hold(
                    funding_rows, p['entry_ms'], exit_ms)
                funding_r = d * p['entry'] * total_rate / risk0
                fee_r = (p['entry'] + exit_px) * fee / risk0
                r_gross = gross / risk0
                r_net = r_gross - fee_r - funding_r
                mfe = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['best'])) / risk0 if p['best'] else 0.0
                mae = ((p['worst'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['worst'])) / risk0 if p['worst'] else 0.0
                trades.append({
                    'trial': c.TRIAL_ID,
                    'stream': 'T4-C1' if gate is not None else 'T4-BASE',
                    'pair': pair, 'side': p['side'],
                    'entry': float(p['entry']), 'exit': float(exit_px),
                    'stop': float(p['stop']), 'target': float(p['tp']),
                    'risk0': float(risk0),
                    'r_gross': round(float(r_gross), 10),
                    'fee_r': round(float(fee_r), 10),
                    'cost_r': round(float(fee_r), 10),
                    'funding_r': round(float(funding_r), 10),
                    'r': round(float(r_net), 10),
                    'reason': why,
                    'gapped_exit': bool(gapped),
                    'gap_through_stop': bool(gapped and why == 'Stop Loss'),
                    'bars': int(i - p['entry_i']),
                    'entry_dt': p['entry_dt'], 'entry_ms': int(p['entry_ms']),
                    'exit_dt': cut.isoformat(),
                    'exit_available_dt': cut.isoformat(),
                    'exit_ms': int(exit_ms),
                    'entry_i': int(p['entry_i']), 'exit_i': int(i),
                    'signal_bar_ts': p['signal_bar_ts_ms'],
                    'signal_bar_ts_ms': int(p['signal_bar_ts_ms']),
                    'mfe_r': round(float(mfe), 6), 'mae_r': round(float(mae), 6),
                    'funding_settlements': int(len(used_ts)),
                    'funding_complete': True,
                    'btc_vol_at_decision': p['btc_vol'],
                    'btc_vol_rank_at_decision': p['btc_vol_rank'],
                    'adaptive_mode': p.get('adaptive_mode'),
                    'signal_score': p.get('signal_score'),
                    'btc_trend': p.get('btc_trend'),
                    'btc_reversal': p.get('btc_reversal'),
                    'pair_trend': p.get('pair_trend'),
                })
                cool = i + cooldown_bars
                pos = None
                continue
            p['best'] = max(p['best'], hi) if p['side'] == 'LONG' else min(p['best'], lo)
            p['worst'] = min(p['worst'], lo) if p['side'] == 'LONG' else max(p['worst'], hi)
            continue

        if i <= cool:
            continue

        # ---------------- look for a new signal ----------------
        cut_ns = int(cut.value)
        k = int(np.searchsorted(htf_end_ns, cut_ns, side='right'))
        if k <= 0:
            continue
        if ldf is not None:
            kl = int(np.searchsorted(l_end_ns, cut_ns, side='right'))
            kh = int(np.searchsorted(lh_end_ns, cut_ns, side='right'))
            if kl <= 0 or kh <= 0:
                continue
            if int(l_ts_arr[kl - 1]) + int(bar_seconds) * 10 ** 9 != cut_ns:
                continue
            if cut_ns - (int(lh_ts_arr[kh - 1]) + htf_step_ns) >= htf_step_ns:
                continue
            state, _ = _leader_market_state(
                kh, kl, ldf_close, lhtf, mf_adx_period,
                mf_direction_bars, mf_leader, leader_cache_prefix)
            model._market_state[1] = state

        found = paper_fill(i)
        if found is None:
            continue
        setup, k_setup = found
        side = setup['side']
        stop0 = float(setup['stop_loss'])
        tp0 = float(setup['take_profit'])
        # Frozen replay skips a paper setup whose fill bar already runs the stop.
        if reaches(fr, i, side, stop0):
            continue
        if not try_market_allows(side):
            continue
        if i + 1 >= n:
            continue
        opening = df.iloc[i + 1]
        entry = float(opening['open'])
        if pd.Timestamp(opening['timestamp']) != cut or \
                not math.isfinite(entry) or entry <= 0:
            continue
        risk0 = abs(entry - stop0)
        if risk0 <= 0:
            continue
        if cut_ms < int(start_ms) or cut_ms >= int(end_ms):
            continue
        decision_ctx = c.volatility_label_at(btc_ctx, cut_ms)
        if gate is not None:
            gate_info = gate(cut_ms)
            if not gate_info.get('allow'):
                vetoed.append({
                    'pair': pair, 'decision_ms': int(cut_ms),
                    'decision_dt': cut.isoformat(), 'side': side,
                    'btc_vol': gate_info.get('label'),
                    'btc_vol_rank': gate_info.get('rank'),
                })
                continue
        atr = float(bar.get('atr') or 0) or 0.0
        if not atr:
            atr = float(df['close'].iloc[max(0, i - 14):i + 1].std() or 0) or risk0
        qv = float(opening.get('volume') or 0) * float(opening['open'])
        pos = {
            'side': side, 'entry': entry, 'stop': stop0, 'tp': tp0,
            'risk0': risk0, 'entry_i': i + 1, 'entry_dt': cut.isoformat(),
            'entry_ms': int(cut_ms),
            'signal_bar_ts': ts.isoformat(),
            'signal_bar_ts_ms': int(ts.timestamp() * 1000),
            'atr': atr, 'quote_vol': qv, 'best': entry, 'worst': entry,
            'btc_vol': decision_ctx.get('label'),
            'btc_vol_rank': decision_ctx.get('rank'),
            'btc_trend': decision_ctx.get('btc_trend'),
            'btc_reversal': decision_ctx.get('btc_reversal'),
            'pair_trend': None,
            'adaptive_mode': setup.get('adaptive_mode'),
            'signal_score': setup.get('signal_score'),
        }

    # ---------------- End-of-data truncation convention ----------------
    if pos is not None and include_end and last_i >= 0:
        bar = df.iloc[last_i]
        close = float(bar['close'])
        ts_last = pd.Timestamp(bar['timestamp'])
        cut = ts_last + pd.Timedelta(seconds=bar_seconds)
        exit_ms = int(cut.timestamp() * 1000)
        p = pos
        d = 1.0 if p['side'] == 'LONG' else -1.0
        risk0 = p['risk0']
        cov = c.funding_hold_complete(funding_df, p['entry_ms'], exit_ms)
        if not cov['complete']:
            excluded_incomplete_funding += 1
        else:
            total_rate, used_ts = c.funding_rows_in_hold(
                funding_rows, p['entry_ms'], exit_ms)
            funding_r = d * p['entry'] * total_rate / risk0
            fee_r = (p['entry'] + close) * fee / risk0
            r_gross = ((close - p['entry']) * d) / risk0
            r_net = r_gross - fee_r - funding_r
            mfe = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                   else (p['entry'] - p['best'])) / risk0 if p['best'] else 0.0
            mae = ((p['worst'] - p['entry']) if p['side'] == 'LONG'
                   else (p['entry'] - p['worst'])) / risk0 if p['worst'] else 0.0
            trades.append({
                'trial': c.TRIAL_ID,
                'stream': 'T4-C1' if gate is not None else 'T4-BASE',
                'pair': pair, 'side': p['side'],
                'entry': float(p['entry']), 'exit': float(close),
                'stop': float(p['stop']), 'target': float(p['tp']),
                'risk0': float(risk0),
                'r_gross': round(float(r_gross), 10),
                'fee_r': round(float(fee_r), 10),
                'cost_r': round(float(fee_r), 10),
                'funding_r': round(float(funding_r), 10),
                'r': round(float(r_net), 10),
                'reason': 'End', 'gapped_exit': False, 'gap_through_stop': False,
                'bars': int(last_i - p['entry_i']),
                'entry_dt': p['entry_dt'], 'entry_ms': int(p['entry_ms']),
                'exit_dt': cut.isoformat(), 'exit_available_dt': cut.isoformat(),
                'exit_ms': int(exit_ms),
                'entry_i': int(p['entry_i']), 'exit_i': int(last_i),
                'signal_bar_ts': p['signal_bar_ts_ms'],
                'signal_bar_ts_ms': int(p['signal_bar_ts_ms']),
                'mfe_r': round(float(mfe), 6), 'mae_r': round(float(mae), 6),
                'funding_settlements': int(len(used_ts)),
                'funding_complete': True,
                'btc_vol_at_decision': p['btc_vol'],
                'btc_vol_rank_at_decision': p['btc_vol_rank'],
                'adaptive_mode': p.get('adaptive_mode'),
                'signal_score': p.get('signal_score'),
                'btc_trend': p.get('btc_trend'),
                'btc_reversal': p.get('btc_reversal'),
                'pair_trend': p.get('pair_trend'),
            })

    trades.sort(key=lambda x: (x['entry_ms'], x['pair'], x['side']))
    meta = {
        'pair': pair, 'n': len(trades), 'n_vetoed': len(vetoed),
        'excluded_incomplete_funding': int(excluded_incomplete_funding),
        'n_end': int(sum(1 for t in trades if t['reason'] == 'End')),
        'vetoed': vetoed,
        'first_decision_ms': int(start_ms),
        'last_bar_ms': int(ts_arr[-1]) if len(ts_arr) else None,
    }
    return trades, meta


def replay_pair_with_regimes(pair, raw, funding_df, funding_rows,
                             leader_raw1h, btc_ctx, cfg, start_ms, end_ms,
                             gate=None, **kw):
    trades, meta = replay_pair(
        pair, raw, funding_df, funding_rows, leader_raw1h, btc_ctx, cfg,
        start_ms, end_ms, gate=gate, **kw)
    pt = c.pair_trend_frame(raw)
    for t in trades:
        t['pair_trend'] = c.context_at_4h(pt, t['entry_ms'], 'pair_trend')
    return trades, meta


def recost(trades: list[dict], fee_mult: float) -> list[float]:
    out = []
    for t in trades:
        r = t['r_gross'] - fee_mult * t['cost_r'] - t['funding_r']
        out.append(float(r))
    return out
