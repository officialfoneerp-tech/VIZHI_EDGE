"""Shared market-intelligence layer for the platform.

This module is deliberately read-only: it never places, sizes or closes an
order. It turns exchange OHLCV into a comparable view of regime, trend,
volatility, liquidity and structure; scores a signal; monitors realised
strategy quality; detects degradation; proposes a shadow-only AUTO route; and
resolves/limits exposure when several strategies speak at once.

Every function uses only bars whose close is known at the decision time. No
future bar, no exchange-private endpoint and no database write are used here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

import math
import pandas as pd

REGIMES = ('TREND_UP', 'TREND_DOWN', 'RANGE', 'TRANSITION')


@dataclass(frozen=True)
class MarketIntel:
    symbol: str
    regime: str
    trend_strength: float
    volatility_pct: float
    volatility_regime: str
    liquidity_quote: float
    liquidity_regime: str
    structure: str
    structure_bias: str
    price: float
    atr: float
    bars: int
    as_of: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            'symbol': self.symbol, 'regime': self.regime,
            'trend_strength': round(self.trend_strength, 4),
            'volatility_pct': round(self.volatility_pct, 6),
            'volatility_regime': self.volatility_regime,
            'liquidity_quote': round(self.liquidity_quote, 2),
            'liquidity_regime': self.liquidity_regime,
            'structure': self.structure, 'structure_bias': self.structure_bias,
            'price': self.price, 'atr': self.atr, 'bars': self.bars,
            'as_of': self.as_of,
        }


def _atr(df: pd.DataFrame, period: int = 14) -> float:
    h, l, c = df['high'], df['low'], df['close']
    tr = pd.concat([(h - l).abs(), (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    v = float(tr.rolling(period).mean().iloc[-1]) if len(tr) >= period else float(tr.mean())
    return v if math.isfinite(v) else 0.0


def _adx(df: pd.DataFrame, period: int = 14) -> float:
    h, l, c = df['high'], df['low'], df['close']
    up = h.diff()
    dn = -l.diff()
    plus = ((up > dn) & (up > 0)) * up
    minus = ((dn > up) & (dn > 0)) * dn
    tr = pd.concat([(h - l).abs(), (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(period).mean()
    pdi = 100 * plus.rolling(period).mean() / atr.replace(0, float('nan'))
    mdi = 100 * minus.rolling(period).mean() / atr.replace(0, float('nan'))
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, float('nan'))
    v = float(dx.rolling(period).mean().iloc[-1]) if len(dx) >= period else float(dx.mean())
    return v if math.isfinite(v) else 0.0


def _structure(df: pd.DataFrame, lookback: int = 5) -> tuple[str, str]:
    """Return (structure label, bias) from confirmed swing pivots.

    A swing high/low needs ``lookback`` bars on BOTH sides, so the last
    ``lookback`` bars cannot create a pivot using information not yet closed.
    """
    if len(df) < lookback * 2 + 3:
        return 'INSUFFICIENT', 'NEUTRAL'
    highs, lows = [], []
    for i in range(lookback, len(df) - lookback):
        h = df['high'].iloc[i]
        l = df['low'].iloc[i]
        if h >= df['high'].iloc[i - lookback:i + lookback + 1].max():
            highs.append(float(h))
        if l <= df['low'].iloc[i - lookback:i + lookback + 1].min():
            lows.append(float(l))
    if len(highs) < 2 or len(lows) < 2:
        # A clean monotonic series has no interior pivot. Fall back to the
        # direction of the last short swing rather than declaring blindness.
        tail = df.tail(max(6, lookback * 2))
        if (float(tail['high'].iloc[-1]) > float(tail['high'].iloc[0]) and
                float(tail['low'].iloc[-1]) > float(tail['low'].iloc[0])):
            return 'HH_HL', 'BULLISH'
        if (float(tail['high'].iloc[-1]) < float(tail['high'].iloc[0]) and
                float(tail['low'].iloc[-1]) < float(tail['low'].iloc[0])):
            return 'LH_LL', 'BEARISH'
        return 'INSUFFICIENT', 'NEUTRAL'
    hh = highs[-1] > highs[-2]
    hl = lows[-1] > lows[-2]
    lh = highs[-1] < highs[-2]
    ll = lows[-1] < lows[-2]
    if hh and hl:
        return 'HH_HL', 'BULLISH'
    if lh and ll:
        return 'LH_LL', 'BEARISH'
    if not hh and not lh and not hl and not ll:
        return 'RANGE', 'NEUTRAL'
    return 'MIXED', 'NEUTRAL'


def analyze_market(symbol: str, df: pd.DataFrame, quote_volume: float = 0.0,
                   *, atr_period: int = 14, trend_period: int = 34,
                   volatility_period: int = 100) -> MarketIntel:
    """Classify a market from closed candles only.

    ``df`` must be chronological and end at the latest CLOSED bar. The last row
    is treated as observable; no shift into the future is made.
    """
    if df is None or len(df) < max(atr_period + 2, 20):
        raise ValueError('not enough candles for market intelligence')
    need = ('open', 'high', 'low', 'close')
    if any(c not in df.columns for c in need):
        raise ValueError('OHLC columns are required')
    d = df[list(need)].astype(float).dropna()
    if len(d) < 20:
        raise ValueError('not enough valid candles for market intelligence')
    price = float(d['close'].iloc[-1])
    atr = _atr(d, atr_period)
    adx = _adx(d, atr_period)
    ema_fast = d['close'].ewm(span=max(3, atr_period // 2), adjust=False).mean()
    ema_slow = d['close'].ewm(span=max(5, trend_period), adjust=False).mean()
    fast = float(ema_fast.iloc[-1])
    slow = float(ema_slow.iloc[-1])
    slope = float(ema_slow.iloc[-1] - ema_slow.iloc[-min(len(ema_slow), 5)])
    if adx >= 20 and fast > slow and slope > 0:
        regime = 'TREND_UP'
    elif adx >= 20 and fast < slow and slope < 0:
        regime = 'TREND_DOWN'
    elif adx < 15:
        regime = 'RANGE'
    else:
        regime = 'TRANSITION'

    vol_pct = atr / price if price > 0 else 0.0
    hist = (d['high'] - d['low']).rolling(max(5, volatility_period)).mean()
    med = float(hist.median()) if len(hist.dropna()) else 0.0
    cur = float(hist.iloc[-1]) if len(hist.dropna()) else 0.0
    vol_regime = ('HIGH' if med > 0 and cur > med * 1.5 else
                  'LOW' if med > 0 and cur < med * 0.6 else 'NORMAL')
    liq = float(quote_volume or 0.0)
    liq_regime = 'HIGH' if liq >= 50_000_000 else 'MEDIUM' if liq >= 5_000_000 else 'LOW'
    structure, bias = _structure(d)
    return MarketIntel(symbol=str(symbol), regime=regime,
                       trend_strength=adx, volatility_pct=vol_pct,
                       volatility_regime=vol_regime, liquidity_quote=liq,
                       liquidity_regime=liq_regime, structure=structure,
                       structure_bias=bias, price=price, atr=atr, bars=len(d),
                       as_of=datetime.now(timezone.utc).isoformat(timespec='seconds'))


def score_signal(signal: Dict[str, Any], intel: MarketIntel,
                 strategy: Optional[str] = None) -> Dict[str, Any]:
    """0-100 quality view of one signal against the shared market view.

    This is an evaluator, not a gate: it explains quality and never mutates or
    blocks the caller's signal by itself.
    """
    entry = float(signal.get('entry_price') or 0)
    stop = float(signal.get('stop_loss') or 0)
    target = float(signal.get('take_profit') or 0)
    side = str(signal.get('side') or '').upper()
    risk = abs(entry - stop)
    reward = abs(target - entry)
    rr = reward / risk if risk > 0 else 0.0
    score = 0.0
    reasons: List[str] = []

    score += min(25.0, max(0.0, rr * 8.0))
    if rr < 1.0:
        reasons.append(f'RR_BELOW_1({rr:.2f})')
    if intel.regime in ('TREND_UP', 'TREND_DOWN'):
        aligned = ((side == 'LONG' and intel.regime == 'TREND_UP') or
                   (side == 'SHORT' and intel.regime == 'TREND_DOWN'))
        score += 25.0 if aligned else 8.0
        if not aligned:
            reasons.append('REGIME_NOT_ALIGNED')
    elif intel.regime == 'RANGE':
        score += 12.0
        reasons.append('RANGE_REGIME')
    else:
        score += 8.0
        reasons.append('TRANSITION_REGIME')
    score += {'BULLISH': 15.0 if side == 'LONG' else 4.0,
              'BEARISH': 15.0 if side == 'SHORT' else 4.0}.get(intel.structure_bias, 6.0)
    score += 10.0 if intel.volatility_regime == 'NORMAL' else 5.0
    if intel.volatility_regime == 'HIGH':
        reasons.append('HIGH_VOLATILITY')
    score += {'HIGH': 15.0, 'MEDIUM': 9.0, 'LOW': 3.0}[intel.liquidity_regime]
    if intel.liquidity_regime == 'LOW':
        reasons.append('LOW_LIQUIDITY')
    strategy_score = signal.get('signal_score')
    if strategy_score is not None:
        try:
            score += min(10.0, max(0.0, float(strategy_score) / 10.0))
        except (TypeError, ValueError):
            pass
    score = max(0.0, min(100.0, score))
    grade = 'A' if score >= 80 else 'B' if score >= 65 else 'C' if score >= 50 else 'D'
    return {'quality_score': round(score, 2), 'grade': grade,
            'rr': round(rr, 4), 'side': side, 'strategy': strategy,
            'reasons': reasons}


def strategy_performance(r_values: Iterable[float], *,
                         baseline_expectancy: Optional[float] = None,
                         min_trades: int = 20) -> Dict[str, Any]:
    """Realised R-multiple statistics and a conservative degradation verdict."""
    rs = [float(x) for x in r_values if x is not None and math.isfinite(float(x))]
    n = len(rs)
    if n == 0:
        return {'n': 0, 'status': 'INSUFFICIENT', 'reason': 'no closed trades',
                'win_rate': None, 'expectancy': None, 'pf': None, 'max_dd_r': None}
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r < 0]
    exp = sum(rs) / n
    pf = (sum(wins) / abs(sum(losses))) if losses else (None if not wins else float('inf'))
    eq = 0.0
    peak = 0.0
    maxdd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        maxdd = min(maxdd, eq - peak)
    status = 'HEALTHY'
    reason = 'sample within expected range'
    if n < min_trades:
        status, reason = 'INSUFFICIENT', f'{n} closed trades < {min_trades}'
    elif exp <= 0:
        status, reason = 'DEGRADED', 'non-positive realised expectancy'
    elif baseline_expectancy is not None and exp < baseline_expectancy * 0.5:
        status, reason = 'DEGRADED', 'expectancy below 50 % of frozen baseline'
    return {'n': n, 'status': status, 'reason': reason,
            'win_rate': round(len(wins) / n * 100.0, 3),
            'expectancy': round(exp, 6), 'pf': (round(pf, 4) if pf not in (None, float('inf')) else pf),
            'total_r': round(sum(rs), 6), 'max_dd_r': round(maxdd, 6),
            'baseline_expectancy': baseline_expectancy}


def resolve_conflicts(candidates: List[Dict[str, Any]], *,
                      max_same_side: int = 2,
                      max_per_pair: int = 1) -> Dict[str, Any]:
    """Deterministically choose among signals from several strategies.

    Higher ``quality_score`` wins; ties prefer higher R:R, then strategy name
    for reproducibility. Opposite sides on the same pair are a hard conflict:
    one is accepted, the other is rejected with ``OPPOSITE_SIGNAL``.
    Same-side exposure is capped globally.
    """
    ranked = sorted(candidates, key=lambda s: (
        -float(s.get('quality_score') or 0),
        -float(s.get('rr') or 0),
        str(s.get('strategy') or ''), str(s.get('pair') or '')))
    accepted: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    pair_side: Dict[str, str] = {}
    pair_count: Dict[str, int] = {}
    side_count = {'LONG': 0, 'SHORT': 0}
    for s in ranked:
        pair = str(s.get('pair') or '')
        side = str(s.get('side') or '').upper()
        if pair in pair_side and pair_side[pair] != side:
            rejected.append({**s, 'reject_reason': 'OPPOSITE_SIGNAL'})
            continue
        if pair_count.get(pair, 0) >= max_per_pair:
            rejected.append({**s, 'reject_reason': 'PAIR_CAP'})
            continue
        if max_same_side > 0 and side_count.get(side, 0) >= max_same_side:
            rejected.append({**s, 'reject_reason': 'SIDE_CAP'})
            continue
        accepted.append(s)
        pair_side[pair] = side
        pair_count[pair] = pair_count.get(pair, 0) + 1
        side_count[side] = side_count.get(side, 0) + 1
    return {'accepted': accepted, 'rejected': rejected,
            'accepted_count': len(accepted), 'rejected_count': len(rejected)}


@dataclass
class ExposureLimits:
    max_same_side: int = 3
    max_pair: int = 1
    max_total_margin_pct: float = 80.0
    max_total_stop_risk_pct: float = 10.0


@dataclass
class PortfolioExposure:
    """Aggregate open exposure; accounting only, no order placement."""
    limits: ExposureLimits = field(default_factory=ExposureLimits)
    equity: float = 0.0
    used_margin: float = 0.0
    open_stop_risk: float = 0.0
    side_counts: Dict[str, int] = field(default_factory=lambda: {'LONG': 0, 'SHORT': 0})
    pair_counts: Dict[str, int] = field(default_factory=dict)

    def can_accept(self, side: str, pair: str, margin: float = 0.0,
                   stop_risk: float = 0.0) -> tuple[bool, List[str]]:
        reasons: List[str] = []
        side = str(side).upper()
        if self.limits.max_same_side > 0 and self.side_counts.get(side, 0) >= self.limits.max_same_side:
            reasons.append('SIDE_CAP')
        if self.pair_counts.get(pair, 0) >= self.limits.max_pair:
            reasons.append('PAIR_CAP')
        if self.equity > 0:
            if (self.used_margin + margin) / self.equity * 100.0 > self.limits.max_total_margin_pct:
                reasons.append('MARGIN_CAP')
            if (self.open_stop_risk + stop_risk) / self.equity * 100.0 > self.limits.max_total_stop_risk_pct:
                reasons.append('STOP_RISK_CAP')
        return not reasons, reasons

    def add(self, side: str, pair: str, margin: float = 0.0, stop_risk: float = 0.0) -> None:
        side = str(side).upper()
        self.side_counts[side] = self.side_counts.get(side, 0) + 1
        self.pair_counts[pair] = self.pair_counts.get(pair, 0) + 1
        self.used_margin += float(margin or 0.0)
        self.open_stop_risk += float(stop_risk or 0.0)


class AutoRouterShadow:
    """VIZHI AUTO proposal engine — shadow only, by construction.

    It may recommend and explain, but it cannot place an order. Callers that
    want live routing must implement a separate, owner-approved path; this
    class always reports ``shadow=True`` and ``executed=False``.
    """
    mode = 'shadow'

    def __init__(self, min_quality: float = 65.0):
        self.min_quality = float(min_quality)

    def propose(self, candidates: List[Dict[str, Any]],
                performance: Optional[Dict[str, Dict[str, Any]]] = None,
                exposure: Optional[PortfolioExposure] = None,
                max_same_side: int = 3) -> Dict[str, Any]:
        performance = performance or {}
        eligible = []
        for s in candidates:
            name = str(s.get('strategy') or '')
            p = performance.get(name) or {}
            if p.get('status') == 'DEGRADED':
                continue
            if float(s.get('quality_score') or 0) < self.min_quality:
                continue
            eligible.append(s)
        resolved = resolve_conflicts(eligible, max_same_side=max_same_side)
        if exposure is not None:
            keep = []
            for s in resolved['accepted']:
                ok, why = exposure.can_accept(s.get('side', ''), s.get('pair', ''),
                                              s.get('margin', 0), s.get('stop_risk', 0))
                if ok:
                    keep.append(s)
                else:
                    resolved['rejected'].append({**s, 'reject_reason': ';'.join(why)})
            resolved['accepted'] = keep
            resolved['accepted_count'] = len(keep)
            resolved['rejected_count'] = len(resolved['rejected'])
        return {'mode': 'shadow', 'shadow': True, 'executed': False,
                'accepted': resolved['accepted'],
                'rejected': resolved['rejected'],
                'accepted_count': resolved['accepted_count'],
                'rejected_count': resolved['rejected_count'],
                'note': 'proposal only; manual strategy selection remains authoritative'}
