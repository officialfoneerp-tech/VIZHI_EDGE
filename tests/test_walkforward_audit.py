"""The walk-forward folds are only meaningful if their inputs line up.

`adaptive_walkforward` slices every pair, and the BTC leader, by the same
positional index. These tests lock the assumptions the audit enforces, so a
future dataset or a longer history cannot silently turn a fold into a
misaligned sample:

  * every pair shares one gap-free timestamp vector;
  * the leader aligns by timestamp, not merely by length;
  * every fold gets the same warm-up (fold 1 used to get none);
  * problems are reported instead of being smoothed over.
"""
import pandas as pd

from tools.walkforward_audit import audit

BAR_MS = 3600 * 1000
BASE = 1750000000000


def _frame(n, start=BASE, step=BAR_MS):
    ts = [start + i * step for i in range(n)]
    return pd.DataFrame({'ts': ts, 'open': [1.0] * n, 'high': [1.0] * n,
                         'low': [1.0] * n, 'close': [1.0] * n,
                         'volume': [1.0] * n})


def _raws(n=4000, pairs=None):
    names = pairs or (['BTC/USDT:USDT']
                      + [f'ALT{i}/USDT:USDT' for i in range(1, 6)])
    return {p: _frame(n) for p in names}


def test_aligned_dataset_passes():
    r = audit(raws=_raws(), folds=4)
    assert r['ok'], r['problems']
    assert r['shared_timestamp_vector'] is True
    assert r['leader_timestamp_aligned'] is True
    assert r['problems'] == []


def test_every_fold_gets_the_same_warmup():
    r = audit(raws=_raws(6000), folds=4, warmup=250)
    assert [f['warmup_bars'] for f in r['fold_windows']] == [250, 250, 250, 250]
    assert [f['warmup_short_by'] for f in r['fold_windows']] == [0, 0, 0, 0]
    # Fold 1 must no longer start at the dataset's first bar.
    assert r['fold_start_bar'] == 250


def test_zero_warmup_reproduces_the_old_unequal_layout():
    r = audit(raws=_raws(6000), folds=4, warmup=0)
    assert r['fold_windows'][0]['warmup_bars'] == 0
    assert r['fold_windows'][0]['warmup_short_by'] == 0  # nothing was required


def test_length_mismatch_is_reported():
    raws = _raws()
    raws['ETH/USDT:USDT'] = _frame(3990)
    r = audit(raws=raws, folds=4)
    assert r['ok'] is False
    assert any('ETH/USDT:USDT' in p for p in r['problems'])


def test_shifted_timestamps_are_reported():
    raws = _raws()
    raws['SOL/USDT:USDT'] = _frame(4000, start=BASE + BAR_MS)
    r = audit(raws=raws, folds=4)
    assert r['ok'] is False
    assert r['shared_timestamp_vector'] is False
    assert any('SOL/USDT:USDT' in p for p in r['problems'])


def test_misaligned_leader_is_reported():
    raws = _raws()
    raws['BTC/USDT:USDT'] = _frame(4000, start=BASE + BAR_MS)
    r = audit(raws=raws, folds=4)
    assert r['leader_timestamp_aligned'] is False
    assert r['ok'] is False


def test_duplicate_timestamps_are_reported():
    raws = _raws()
    df = raws['ALT1/USDT:USDT'].copy()
    df.loc[10, 'ts'] = df.loc[9, 'ts']
    raws['ALT1/USDT:USDT'] = df
    r = audit(raws=raws, folds=4)
    assert r['ok'] is False
    assert 'ALT1/USDT:USDT' in r['duplicate_timestamp_pairs']


def test_missing_leader_is_reported():
    raws = _raws()
    raws.pop('BTC/USDT:USDT')
    r = audit(raws=raws, folds=4)
    assert r['leader_timestamp_aligned'] is False
    assert any('leader' in p for p in r['problems'])


def test_unseen_universe_must_be_disjoint_from_design():
    from strategy_replay import DEFAULT_PAIRS

    design_only = {p: _frame(4000) for p in DEFAULT_PAIRS[:8]}
    r = audit(raws=design_only, folds=4)
    assert r['unseen_pairs'] == []
    assert r['unseen_disjoint_from_design'] is True
