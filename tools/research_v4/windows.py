"""Frozen research windows, regime labels and pre-registration guards (V4).

The windows below were fixed before any V4 result was produced and are hashed
in `docs/research_v4/PREREGISTRATION_V4.md`. `windows.py` holds no tunable
number that a result could influence: the splits are calendar dates.

Selection rule (enforced by the ledger, not by code):
  * DEVELOPMENT is the only window hypotheses may be formed on;
  * VALIDATION is read once per frozen hypothesis;
  * HOLDOUT is read at most once per hypothesis family, after validation, and
    the read is recorded.
"""
from __future__ import annotations

import hashlib
import json
import os

WINDOWS = {
    'development': ('2022-09-24T00:00:00Z', '2025-01-01T00:00:00Z'),
    'validation': ('2025-01-01T00:00:00Z', '2025-11-01T00:00:00Z'),
    'holdout': ('2025-11-01T00:00:00Z', '2026-12-05T00:00:00Z'),
}

# Both venues can only be compared where Gate.io's funding endpoint has
# coverage (180 days). Computed from the funding audit at run time, this is the
# fallback floor and is replaced by the measured intersection when reported.
CROSS_VENUE_FLOOR = ('2026-06-07T00:00:00Z', '2026-12-05T00:00:00Z')

REGIME_BOUNDS = [(-1.0, -0.06, 'bear'), (-0.06, 0.06, 'chop'), (0.06, 1.0, 'bull')]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def window_of(ts):
    """Which frozen window a timestamp belongs to (string, UTC)."""
    import pandas as pd
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        t = t.tz_localize('UTC')
    for name, (a, b) in WINDOWS.items():
        if pd.Timestamp(a) <= t < pd.Timestamp(b):
            return name
    return 'outside'


def monthly_regime(btc_daily_close):
    """Mechanical 30-day regime label, computed only from closes known at the
    time. Returns a function month -> label using the trailing return."""
    import pandas as pd
    s = btc_daily_close.copy()
    s.index = pd.to_datetime(s.index, utc=True)
    ret30 = s / s.shift(30) - 1.0
    labs = {}
    for ts, r in ret30.items():
        if pd.isna(r):
            continue
        for lo, hi, name in REGIME_BOUNDS:
            if lo < float(r) <= hi:
                labs[(ts.year, ts.month)] = name
                break
    return labs


def preregistration_digest():
    """sha256 of this file plus the windows table, printed into the ledger.

    Changing a window or a gate changes this digest, so the ledger's recorded
    value proves whether the rules were altered after results were seen.
    """
    here = os.path.abspath(__file__)
    payload = {'windows': WINDOWS, 'cross_venue_floor': CROSS_VENUE_FLOOR,
               'regime_bounds': REGIME_BOUNDS,
               'source_sha256': sha256_file(here)}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(), payload
