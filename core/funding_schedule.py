"""Authoritative funding-settlement schedules (V10).

Funding coverage must never be inferred from the ledger being audited: a
missing row is a missing row, not evidence that the exchange changed its
schedule. Schedules come only from recorded venue settlement history — the
public funding-rate endpoints, whose `fundingTime` values ARE the settlements
the venue charged — captured with provenance by
`tools/funding_schedule_probe.py` into `data/funding_schedules.json`.

A pair with no matching evidence is returned as unresolved. Callers must
report unresolved coverage, never PASS.
"""
import json
import os

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                            'data', 'funding_schedules.json')
KNOWN_INTERVALS_MS = (3600_000, 2 * 3600_000, 4 * 3600_000, 8 * 3600_000)
TOLERANCE_MS = 5_000          # venue clocks jitter by milliseconds


def pair_symbol(pair):
    """BTC/USDT:USDT -> BTCUSDT (the venue's own market symbol)."""
    return str(pair or '').split(':')[0].replace('/', '').upper()


def infer_interval_ms(sample_times_ms):
    """Interval from >=3 consecutive settlement timestamps, else None.

    Returns (interval_ms, observed_diff_ms) or (None, None). Only exact
    multiples of an hour within TOLERANCE_MS are accepted; anything else is
    unknown rather than guessed.
    """
    times = sorted({int(t) for t in sample_times_ms})
    if len(times) < 4:
        return None, None
    diffs = sorted({b - a for a, b in zip(times, times[1:])})
    # A real schedule has one dominant diff; mixed diffs mean unknown.
    for interval in KNOWN_INTERVALS_MS:
        if all(abs(d - interval) <= TOLERANCE_MS for d in diffs):
            return interval, diffs[0]
    return None, None


class FundingScheduleStore:
    def __init__(self, data=None, path=None):
        if data is None:
            with open(path or DEFAULT_PATH, encoding='utf-8') as fh:
                data = json.load(fh)
        self.data = data or {}
        self.schedules = (self.data.get('schedules')
                          or self.data.get('venues') or {})

    @classmethod
    def from_mapping(cls, mapping, source='test-fixture'):
        """mapping: {pair: interval_ms | [(from_ms, interval_ms), ...]}."""
        schedules = {}
        for pair, spec in mapping.items():
            if isinstance(spec, int):
                segments = [{'from_ms': 0, 'interval_ms': spec}]
            else:
                segments = [{'from_ms': int(a), 'interval_ms': int(b)}
                            for a, b in spec]
            schedules.setdefault('*', {})[pair_symbol(pair)] = {
                'segments': sorted(segments, key=lambda s: s['from_ms']),
                'source': source}
        return cls({'schema': 1, 'schedules': schedules})

    def resolve(self, venue, pair, at_ms):
        """Return {'interval_ms','source','from_ms'} or None (unresolved)."""
        sym = pair_symbol(pair)
        venue = (venue or '').lower()
        block = self.schedules.get(venue)
        if block is None:
            block = self.schedules.get('*') or {}
        entry = block.get(sym)
        if not entry:
            return None
        segments = entry.get('segments') or []
        chosen = None
        for seg in segments:
            if int(seg.get('from_ms') or 0) <= int(at_ms):
                chosen = seg
        if chosen is None or not chosen.get('interval_ms'):
            return None
        return {'interval_ms': int(chosen['interval_ms']),
                'from_ms': int(chosen.get('from_ms') or 0),
                'source': entry.get('source') or self.data.get('source')
                or 'venue-settlement-history'}


_DEFAULT = None


def get_default_store():
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = FundingScheduleStore()
    return _DEFAULT
