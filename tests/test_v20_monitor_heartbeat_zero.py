"""V20 regression: a 0.0-second heartbeat age is fresh, not missing.

The V16.7 stability monitor raised a one-sample `customer_heartbeat` alert on
2026-12-19T16:49:26Z when two account status documents had `age_s == 0.0`.
`(d['age_s'] or 1e9) <= 180` treated 0.0 as falsy and failed the sample. The
next sample (age 79.0 s) passed; no service restarted.
"""
from __future__ import annotations

from tools import staging_verify as sv


def test_zero_age_is_fresh():
    assert sv.age_within(0.0) is True
    assert sv.age_within(0) is True


def test_boundary_and_stale_and_missing():
    assert sv.age_within(180.0) is True
    assert sv.age_within(180.1) is False
    assert sv.age_within(None) is False


def test_negative_age_within_limit():
    # clock skew slightly ahead of the monitor is still a fresh write
    assert sv.age_within(-1.0) is True
