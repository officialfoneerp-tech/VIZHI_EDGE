"""Regression tests for V22 descriptive market-condition causal alignment (T0)."""
import importlib.util
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'v22_market_condition_study', ROOT / 'tools' / 'v22_market_condition_study.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_btc_context_excludes_bar_opening_at_entry():
    # 12 closed bars with close=100, and a future bar at entry timestamp=1000.
    # btc_context(ms) must use only bars with ts + 4h <= ms.
    ts = [i * mod.TF4 for i in range(13)]
    closes = [100.0] * 12 + [1000.0]
    btc = pd.DataFrame({'ts': ts, 'close': closes})
    ms = ts[12]  # entry at bar 12 open; bar 12 closes at ms + 4h
    ret30, vol = mod.btc_context(btc, ms)
    assert ret30 == 0.0
    assert vol == 0.0
    # A future bar must not affect an earlier context.
    changed = btc.copy(); changed.loc[12, 'close'] = 99999.0
    ret2, vol2 = mod.btc_context(changed, ms)
    assert (ret2, vol2) == (ret30, vol)


def test_pair_hold_return_uses_only_hold_bars():
    df = pd.DataFrame({
        'ts': [0, mod.TF4, 2 * mod.TF4, 3 * mod.TF4],
        'open': [100.0, 105.0, 999.0, 1.0],
        'close': [110.0, 110.0, 999.0, 1.0],
    })
    # entry at 0, exit at 2*TF4 (close of bar opening TF4): only first two bars
    ret = mod.pair_hold_return(df, 0, 2 * mod.TF4)
    assert abs(ret - 10.0) < 1e-9
