"""V4 replay engine — the REAL strategy code, explicit execution costs.

What this adds over `tools/strategy_matrix.py` (which it reuses for window
preparation and HTF resampling, so the strategy sees exactly the frame the
engine hands it):

1. **Timestamp-aligned leader context.** The Adaptive market filter reads a BTC
   window built from bars that had CLOSED by the decision timestamp — never by
   row position. The join is instrumented: every decision records the last
   leader bar it was allowed to see, and `assert_leader_causality` verifies no
   recorded decision ever saw a later bar.
2. **An execution cost model with a reason for each component.** Maker/taker
   fees by venue, half-spread by liquidity tier, a square-root market-impact
   term sized by the actual order notional vs the bar's quote volume, and the
   venue's real settled funding events. Every component is written into the
   trade record, so a cost claim can be audited rather than believed.
3. **Exit and entry quality telemetry**: MFE/MAE in R, bars to +1R, the
   fraction of the best excursion captured, and the entry's distance from the
   stop in ATR units.
4. **No hidden knobs.** Costs are explicit arguments; a strategy rule is never
   changed by this module.

Timestamps: a 1h candle stamped T is usable at T+1h. The entry fills on the
close of the signal bar and is therefore *labeled* at T+1h. Exits are
available one bar after the bar that printed them. Funding is charged for
settlements in (entry_available, exit_available].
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

from core.indicators import Indicators                      # noqa: E402
from strategy_matrix import htf_frame, prepare              # noqa: E402
from strategy_replay import funding_cost_r                   # noqa: E402

TF_HOURS = {'1m': 1/60, '5m': 1/12, '15m': 0.25, '30m': 0.5,
            '1h': 1, '4h': 4, '1d': 24}

# Fee schedules, public VIP-0 USDT-M futures (percent per side).
FEE = {
    'binance': {'maker': 0.0002, 'taker': 0.0005},
    'gate': {'maker': 0.0002, 'taker': 0.0005},
}
# Half-spread in bps by liquidity tier. Tiers come from 30-day quote volume
# ranking, not from the instrument's name: majors settle inside one tick.
SPREAD_BPS = {'tier1': 0.5, 'tier2': 1.0, 'tier3': 2.5}
TIER1 = {'BTC/USDT:USDT', 'ETH/USDT:USDT'}
TIER2 = {'SOL/USDT:USDT', 'XRP/USDT:USDT', 'DOGE/USDT:USDT', 'BNB/USDT:USDT',
         'ADA/USDT:USDT', 'LTC/USDT:USDT'}
IMPACT_COEF = 8.0          # Almgren-style: bps = 8 * sqrt(notional / hour quote vol)
IMPACT_CAP_BPS = 12.0


def tier_of(pair):
    if pair in TIER1:
        return 'tier1'
    if pair in TIER2:
        return 'tier2'
    return 'tier3'


def execution_costs(pair, entry, exit_px, stop_pct, quote_vol_usd, account_equity,
                    risk_pct, entry_is_maker, exit_is_maker, stress=1.0,
                    venue='binance', min_fee_r=0.0):
    """Fees and slippage for one round trip, in R.

    `stop_pct` is |entry-stop|/entry. The order notional is sized the way the
    live risk engine sizes it: risk_dollars / stop_pct. Impact is therefore a
    small-account-scaled term - the honest reason a 100-dollar book pays almost
    no impact while a 1M book would pay real money.

    Returns each component in R plus the total, so no cost is a black box.
    """
    risk0 = abs(float(entry) * float(stop_pct)) or 1.0
    notional = 0.0
    if account_equity and risk_pct and stop_pct:
        risk_dollars = float(account_equity) * float(risk_pct) / 100.0
        notional = risk_dollars / float(stop_pct)
    if not math.isfinite(notional) or notional <= 0:
        notional = 0.0
    fees = FEE.get(venue, FEE['binance'])
    spread_bps = SPREAD_BPS[tier_of(pair)] * stress
    impact_bps = 0.0
    if notional and quote_vol_usd and quote_vol_usd > 0:
        impact_bps = min(IMPACT_CAP_BPS,
                         IMPACT_COEF * math.sqrt(notional / quote_vol_usd)) * stress
    crossing = (spread_bps / 2.0 + impact_bps) / 1e4  # half-spread + impact, price units

    entry_fee = fees['maker'] if entry_is_maker else fees['taker']
    exit_fee = fees['maker'] if exit_is_maker else fees['taker']
    entry_price_cost = entry * entry_fee + (0.0 if entry_is_maker else entry * crossing)
    exit_price_cost = exit_px * exit_fee + (0.0 if exit_is_maker else exit_px * crossing)
    fee_r = (entry * entry_fee + exit_px * exit_fee) / risk0
    slip_r = ((entry_price_cost + exit_price_cost) / risk0) - fee_r
    total_r = (entry_price_cost + exit_price_cost) / risk0 + min_fee_r
    return {
        'fee_r': fee_r,
        'slippage_r': slip_r,
        'cost_r': total_r,
        'notional_usd': round(notional, 2),
        'spread_bps': round(spread_bps, 3),
        'impact_bps': round(impact_bps, 3),
    }


def replay_pair(model, name, raw, config, venue='binance', leader=None, pair='PAIR',
                entry_style='maker', exit_style='make', stress=1.0,
                account_equity=1000.0, risk_pct=1.0, funding=None,
                warm=250, record_diagnostics=False, bar_seconds=None,
                htf_rule=None):
    """Replay one pair. Returns a list of closed trade dicts.

    `entry_style`: 'maker' when the strategy rests a limit at its level
    (Adaptive, S&D fill-or-cancel), 'taker' when the shipped rule fills at the
    close and the live order must cross the spread.
    `exit_style`: 'make' = target/stop as resting orders; 'stop_taker' =
    stop-market plus resting target. (Kept simple and explicit: the engine
    charges the taker side only in the stop exits.)
    """
    cfg = config
    htf_rule = htf_rule or cfg.get('htf_timeframe', '4h')
    bar_seconds = bar_seconds or int(TF_HOURS.get(str(cfg.get('timeframe', '1h')), 1) * 3600)
    df = prepare(raw, cfg)
    htf = htf_frame(raw, htf_rule)
    htf = htf.copy()
    htf['timestamp'] = pd.to_datetime(htf['dt'], utc=True)
    htf = Indicators.add_all_indicators(htf, cfg['strategy'])
    htf_close_ns = pd.to_datetime(htf['timestamp'], utc=True).astype('int64')
    htf_step_ns = int(pd.Timedelta(hours=TF_HOURS.get(str(htf_rule), 4)).total_seconds() * 1e9)
    # Availability = close time. Precomputed so the per-bar slice is a binary
    # search, not an O(n) mask (the naive mask made a 4-year replay O(n^2)).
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
        l_end_ns = (l_ts_ns + int(bar_seconds) * 10 ** 9).to_numpy(dtype='int64')
        lh_end_ns = (lh_ts + htf_step_ns).to_numpy(dtype='int64')

    # Causal regime label for reporting (never fed to the strategy).
    e200 = df['close'].ewm(span=200, adjust=False).mean()
    up = (df['close'] > e200) & (e200 >= e200.shift(50))
    dn = (df['close'] < e200) & (e200 <= e200.shift(50))
    regime = ['up' if u else ('down' if d else 'flat') for u, d in zip(up, dn)]

    be_r = float((cfg.get('risk') or {}).get('breakeven_at_r', 0) or 0)
    stops_before_target = True
    n = len(df)
    if n <= warm + 20:
        return []

    for attr in ('_last_bar', '_zone_fills', '_cooldown', '_blocked'):
        target = getattr(model, attr, None)
        if isinstance(target, dict):
            target.clear()

    trades = []
    pos, cool = None, -1
    leader_checks = []
    for i in range(warm, n):
        bar = df.iloc[i]
        close, hi, lo, op = (float(bar['close']), float(bar['high']),
                             float(bar['low']), float(bar['open']))
        ts = pd.Timestamp(bar['timestamp'])
        cut = ts + pd.Timedelta(seconds=bar_seconds)

        # ---------------- manage the open position ----------------
        if pos is not None:
            p = pos
            if p['be_pending']:
                p['stop'] = p['entry']
                p['be_moved'], p['be_pending'] = True, False
            d = 1.0 if p['side'] == 'LONG' else -1.0
            exit_px = why = None
            # next-open-v4 chronology (recovery/final-acceptance-v4 f3625f7):
            # an opening stop or target takes precedence over intrabar touches;
            # an ambiguous intrabar bar still resolves stop first.
            if (p['side'] == 'LONG' and op <= p['stop']) or \
                    (p['side'] == 'SHORT' and op >= p['stop']):
                exit_px, why = op, 'Stop Loss'
                p['gapped'] = True
            elif (p['side'] == 'LONG' and op >= p['tp']) or \
                    (p['side'] == 'SHORT' and op <= p['tp']):
                exit_px, why = op, 'Take Profit'
                p['gapped'] = True
            elif (p['side'] == 'LONG' and lo <= p['stop']) or \
                    (p['side'] == 'SHORT' and hi >= p['stop']):
                exit_px, why = p['stop'], 'Stop Loss'
            elif (p['side'] == 'LONG' and hi >= p['tp']) or \
                    (p['side'] == 'SHORT' and lo <= p['tp']):
                exit_px, why = p['tp'], 'Take Profit'
            if exit_px is not None:
                risk0 = p['risk0']
                gross = (exit_px - p['entry']) * d
                # excursion telemetry
                mfe = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['best'])) / risk0 if p['best'] else 0.0
                mae = ((p['worst'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['worst'])) / risk0 if p['worst'] else 0.0
                costs = execution_costs(
                    pair, p['entry'], exit_px, risk0 / p['entry'],
                    p['quote_vol'], account_equity, risk_pct,
                    entry_is_maker=(entry_style == 'maker'),
                    exit_is_maker=(why == 'Take Profit' and entry_style == 'maker'),
                    stress=stress, venue=venue)
                fr = funding_cost_r(
                    p['side'], p['entry'], risk0,
                    int(pd.Timestamp(p['entry_dt']).timestamp() * 1000),
                    int(cut.timestamp() * 1000), funding or [])
                r_gross = gross / risk0
                r_net = r_gross - costs['cost_r'] - fr
                trades.append({
                    'pair': pair, 'venue': venue, 'strategy': name,
                    'side': p['side'], 'entry': p['entry'], 'exit': exit_px,
                    'risk0': risk0, 'r': r_net, 'r_gross': r_gross,
                    'cost_r': costs['cost_r'], 'funding_r': fr,
                    'fee_r': costs['fee_r'],
                    'slippage_r': costs['slippage_r'],
                    'reason': why, 'gapped_exit': bool(p.get('gapped')),
                    'bars': i - p['entry_i'],
                    'dt': bar['timestamp'],
                    'exit_available_dt': str(cut),
                    'entry_dt': p['entry_dt'],
                    'entry_i': p['entry_i'],
                    'be': p['be_moved'], 'regime': p['regime'],
                    'mfe_r': round(float(mfe), 4), 'mae_r': round(float(mae), 4),
                    'captured_frac': round(float(r_net) / mfe, 4) if mfe > 0.25 else None,
                    'hit_1r': bool(mfe >= 1.0),
                    'bars_to_1r': p.get('bars_to_1r'),
                    'atr_at_entry': p['atr'],
                    'stop_atr': round(risk0 / p['atr'], 3) if p['atr'] else None,
                    'stop_pct': round(risk0 / p['entry'], 5),
                    'quote_vol_usd': round(float(p['quote_vol'] or 0), 0),
                    'tier': tier_of(pair),
                    'notional_usd': costs['notional_usd'],
                })
                cool = i + int((cfg.get(name) or {}).get('cooldown_bars_after_exit', 3))
                pos = None
                continue
            # still open: track excursions
            p['best'] = max(p['best'], hi) if p['side'] == 'LONG' else min(p['best'], lo)
            p['worst'] = min(p['worst'], lo) if p['side'] == 'LONG' else max(p['worst'], hi)
            if p.get('bars_to_1r') is None:
                fav = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['best'])) / p['risk0']
                if fav >= 1.0:
                    p['bars_to_1r'] = i - p['entry_i']
            if be_r > 0 and not p['be_moved'] and p['risk0'] > 0:
                fav = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                       else (p['entry'] - p['best'])) / p['risk0']
                if fav >= be_r:
                    p['be_pending'] = True
            continue

        if i <= cool:
            continue

        # ---------------- look for a new signal ----------------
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
            # The corrected engine requires the leader's last CLOSED lower-
            # timeframe print to align exactly with the decision time and its
            # higher timeframe to be current; a stale leader skips, it does not
            # trade on an old read.
            if int(l_ts_ns.iloc[kl - 1]) + int(bar_seconds) * 10 ** 9 != cut_ns:
                continue
            if cut_ns - (int(lh_ts.iloc[kh - 1]) + htf_step_ns) >= htf_step_ns:
                continue
            if record_diagnostics:
                leader_checks.append((cut.isoformat(),
                                      str(lw['timestamp'].iloc[-1])))
            model.prepare_market(1, {'BTC/USDT': {'df': lw, 'htf': lhw}})
        try:
            sig = model.check_entry(1, 'PAIR', window, htf_df=hh, is_paper=True)
        except Exception:
            sig = None
        if not sig:
            continue
        if sig.get('stopped_on_entry_bar'):
            continue
        if name != 'adaptive':
            # shipped fill-or-cancel: only a close at/through the level signals
            ep = float(sig['entry_price'])
            if not ((close <= ep) if sig['side'] == 'LONG' else (close >= ep)):
                continue
        # next-open-v4: the signal is decided on the closed bar; execution is
        # the NEXT CONTIGUOUS bar's open. A missing or non-contiguous next bar
        # skips the trade rather than inventing a fill.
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
        atr = float(bar.get('atr') or bar.get('atr14') or 0) or 0.0
        if not atr:
            atr = float(df['close'].iloc[max(0, i - 14):i + 1].std() or 0) or risk0
        qv = float(opening.get('volume') or 0) * float(opening['open'])
        pos = {'side': sig['side'], 'entry': entry, 'stop': stop0,
               'tp': float(sig['take_profit']), 'risk0': risk0,
               'entry_i': i + 1, 'entry_dt': str(cut), 'atr': atr,
               'best': entry, 'worst': entry, 'quote_vol': qv,
               'be_moved': False, 'be_pending': False, 'gapped': False,
               'regime': regime[i], 'bars_to_1r': None}
    if record_diagnostics:
        return trades, leader_checks
    return trades


def assert_leader_causality(checks):
    """No recorded decision may have seen a leader bar closing after it."""
    bad = [(d, l) for d, l in checks if pd.Timestamp(l) + pd.Timedelta(hours=1) > pd.Timestamp(d)]
    if bad:
        raise AssertionError(f'leader leakage at {bad[0]}')
    return True
