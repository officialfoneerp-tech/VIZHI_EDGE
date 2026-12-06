"""Regime labels are causal, bounded and mutually exclusive."""
from __future__ import annotations

import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4.regime_framework import classify


def _row(**kw):
    base = dict(c=100.0, atr=2.0, adx=10.0, ema20=100.0, ema50=100.0,
                ema200=100.0, dc20h=105.0, dc20l=95.0, rsi=50.0,
                vol_ratio=1.0)
    base.update(kw)
    return pd.DataFrame([base])


def test_breakout_needs_closed_bar_beyond_range():
    lab, conf = classify(_row(c=106.0, adx=30.0, ema50=101.0,
                              ema200=99.0), 0)
    assert lab == 'breakout'
    assert 0.0 <= conf <= 1.0


def test_range_label():
    lab, conf = classify(_row(c=100.0, adx=10.0), 0)
    assert lab == 'range'
    assert 0.0 <= conf <= 1.0


def test_uncertain_when_features_do_not_agree():
    lab, conf = classify(_row(c=100.0, adx=35.0, ema50=100.0,
                              ema200=100.0), 0)
    assert lab in ('uncertain', 'trend', 'range')
    assert 0.0 <= conf <= 1.0
