"""S&D rejection hypothesis: wait for a confirmed rejection after a zone tap.

The rejected V1/V2/unified family entered when price merely reached a zone
edge. This candidate tests a different economic claim: the zone must first be
tapped, then the bar must close back out of the zone against the tap, and only
then is the trade taken at that rejection close. It is a research candidate,
not a registered or live strategy.

The zone book, quality scores, structure and stops come from the already
tested V2 engine; only the entry trigger changes.
"""
from __future__ import annotations

from core.supply_demand_unified import SupplyDemandUnified

STRATEGY_NAME = 'supply_demand_rejection'
CONFIG_KEY = STRATEGY_NAME


class SupplyDemandRejection(SupplyDemandUnified):
    """Unified BOS candidate + tap-then-close-back rejection trigger."""

    def __init__(self, config):
        merged = dict(config or {})
        c = dict((merged.get(CONFIG_KEY) or {}))
        c.setdefault('entry_mode', 'rejection')
        c.setdefault('rejection_wick_fraction', 0.35)
        merged[CONFIG_KEY] = c
        super().__init__(merged)
        self.rejection_wick_fraction = float(
            c.get('rejection_wick_fraction', 0.35))

    @staticmethod
    def rejection_geometry(sig, df, wick_fraction=0.35):
        """Return ``(ok, entry, reason)`` for the last row of ``df``.

        LONG: the bar's low tapped the demand zone, but the close is back above
        the zone top and in the upper part of the bar (a rejection wick).
        SHORT: the bar's high tapped the supply zone, but the close is back
        below the zone bottom and in the lower part of the bar.
        """
        if sig is None or len(df) == 0:
            return False, None, 'no signal'
        try:
            lo = float(df['low'].iloc[-1])
            hi = float(df['high'].iloc[-1])
            op = float(df['open'].iloc[-1])
            cl = float(df['close'].iloc[-1])
            zlo = float(sig['zone_low'])
            zhi = float(sig['zone_high'])
        except (KeyError, IndexError, TypeError, ValueError):
            return False, None, 'missing rejection fields'
        rng = hi - lo
        if rng <= 0:
            return False, None, 'zero bar range'
        w = max(0.0, min(1.0, float(wick_fraction)))
        if sig.get('side') == 'LONG':
            tapped = lo <= zhi
            closed_back = cl > zhi and cl > op
            rejection = (cl - lo) / rng >= w
            if tapped and closed_back and rejection:
                return True, cl, 'demand tap + close back above zone'
            return False, None, 'no confirmed demand rejection'
        if sig.get('side') == 'SHORT':
            tapped = hi >= zlo
            closed_back = cl < zlo and cl < op
            rejection = (hi - cl) / rng >= w
            if tapped and closed_back and rejection:
                return True, cl, 'supply tap + close back below zone'
            return False, None, 'no confirmed supply rejection'
        return False, None, 'unknown side'

    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        sig = super().check_entry(user_id, pair, df, htf_df=htf_df,
                                  is_paper=is_paper)
        if not sig:
            return None
        ok, entry, why = self.rejection_geometry(
            sig, df, self.rejection_wick_fraction)
        if not ok:
            return None
        stop = float(sig['stop_loss'])
        target = float(sig['take_profit'])
        risk = abs(entry - stop)
        reward = abs(target - entry)
        if risk <= 0 or risk / max(entry, 1e-12) > self.max_sl_pct:
            return None
        if reward <= 0:
            return None
        sig.update({
            'entry_price': float(entry),
            'reward': reward,
            'risk': risk,
            'rr': reward / risk,
            'entry_mode': 'rejection',
            'rejection_reason': why,
            'entry_reason': (sig.get('entry_reason', '') +
                             f" | confirmed rejection @ {entry:.6g}"),
        })
        return sig
