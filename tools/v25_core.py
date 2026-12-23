#!/usr/bin/env python3
"""V25 research reset — shared data, simulation and statistical helpers.

Research-only. Reads validated raw public Binance USD-M data from the cache
directory; writes nothing to production/services/strategies. No network calls.
Exact equations match research/external_tech/evidence/v25/prereg/V25_COMMON_PROTOCOL.md.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from tools.mc_robustness import (optimal_block_length,
                                 stationary_bootstrap_indices)  # noqa: E402
from tools import statistical_validation as sv  # noqa: E402

EVID = ROOT / 'research/external_tech/evidence/v25'
PREREG_DIR = EVID / 'prereg'
MANIFEST = EVID / 'DATA_MANIFEST_V25.json'
PREREG_RECORD = PREREG_DIR / 'PREREGISTRATION_COMMIT.json'
DATA_DEFAULT = '/home/ubuntu/vizhi-autonomous/public-data/V25'

HOUR_MS = 3_600_000
DAY_MS = 86_400_000
EIGHT_H_MS = 8 * HOUR_MS
START_UTC = '2025-01-06T00:00:00Z'
END_UTC = '2026-12-22T00:00:00Z'
CUTOFF_UTC = END_UTC
CUTOFF_MS = int(pd.Timestamp(CUTOFF_UTC).timestamp() * 1000)
START_MS = int(pd.Timestamp(START_UTC).timestamp() * 1000)
N_DAYS = 715
N_REAL_BARS = N_DAYS * 24  # 17,160 hourly bars from 2025-01-06 00:00 to cutoff
SEED_RISK = 20260101
SEED_PVAL = 20260102
FEE_RATE = 0.0007
FEE_BPS = 7.0
HALF_SPLIT_MS = int(pd.Timestamp('2025-12-29T00:00:00Z').timestamp() * 1000)
EVAL_DATES = [(pd.Timestamp(START_UTC) + pd.Timedelta(days=i)).strftime('%Y-%m-%d')
              for i in range(N_DAYS)]
QUARTERS = ['2025Q1', '2025Q2', '2025Q3', '2025Q4',
            '2026Q1', '2026Q2', '2026Q3', '2026Q4']

PAIRS = [
    'STRK/USDT:USDT', 'ONDO/USDT:USDT', 'TAO/USDT:USDT', 'MEME/USDT:USDT',
    'XLM/USDT:USDT', 'EGLD/USDT:USDT', 'ETHFI/USDT:USDT', 'LDO/USDT:USDT',
    'PENDLE/USDT:USDT', 'JTO/USDT:USDT', 'CKB/USDT:USDT', 'NOT/USDT:USDT',
]
SYMBOLS = [p.split('/')[0] for p in PAIRS]
N_PAIRS = len(PAIRS)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def file_tag(pair: str) -> str:
    return pair.replace('/', '_').replace(':', '-')


def load_json(path: Path):
    return json.loads(Path(path).read_text())


def load_data(data_dir: Path | None = None) -> dict:
    """Load raw cached 1h bars and funding for all 12 pairs + manifest checks."""
    data_dir = Path(data_dir or DATA_DEFAULT)
    manifest = load_json(MANIFEST)
    out = {'data_dir': str(data_dir), 'manifest': manifest, 'bars': {},
           'funding': {}, 'hash_checks': [], 'errors': []}
    for pair in PAIRS:
        rec = (manifest.get('pairs') or {}).get(pair) or {}
        for kind, suffix in (('1h', '_1h.csv.gz'), ('funding', '_funding.csv')):
            meta = (rec.get('files') or {}).get(kind) or {}
            path = data_dir / (file_tag(pair) + suffix)
            actual = sha256_file(path) if path.exists() else None
            ok = bool(path.exists() and actual == meta.get('sha256'))
            out['hash_checks'].append({'pair': pair, 'kind': kind,
                                       'path': str(path), 'expected': meta.get('sha256'),
                                       'actual': actual, 'ok': ok})
            if not ok:
                out['errors'].append(f'{pair}/{kind}: missing or hash mismatch')
        b = pd.read_csv(data_dir / (file_tag(pair) + '_1h.csv.gz'))
        for c in ('ts', 'open', 'high', 'low', 'close', 'volume', 'quote_volume'):
            b[c] = pd.to_numeric(b[c], errors='coerce')
        b = b.sort_values('ts').reset_index(drop=True)
        f = pd.read_csv(data_dir / (file_tag(pair) + '_funding.csv'))
        f['ts'] = pd.to_numeric(f['ts'], errors='coerce').astype('int64')
        f['rate'] = pd.to_numeric(f['rate'], errors='coerce')
        f = f.sort_values('ts').reset_index(drop=True)
        out['bars'][pair] = b
        out['funding'][pair] = f
    return out


def funding_boundary_check(funding_df: pd.DataFrame, start_ms: int | None = None,
                           end_ms: int | None = None) -> dict:
    """Check >=1 settled event within 60s of every required 8h grid boundary.

    Boundaries are multiples of 8h from epoch in [start_ms, end_ms] inclusive/
    exclusive controlled by caller (start inclusive, end exclusive by default).
    """
    ts = funding_df['ts'].to_numpy(dtype=np.int64)
    lo = int(start_ms if start_ms is not None else ts.min())
    hi = int(end_ms if end_ms is not None else ts.max())
    first_g = int(np.ceil(lo / EIGHT_H_MS) * EIGHT_H_MS)
    if first_g < lo:
        first_g += EIGHT_H_MS
    missing = []
    # boundaries strictly within [lo, hi] inclusive if lo boundary; use caller
    # convention: boundaries b with lo <= b <= hi (for end inclusive pass hi)
    n = 0
    for g in range(first_g, hi + 1, EIGHT_H_MS):
        n += 1
        if not np.any(np.abs(ts - g) <= 60_000):
            missing.append(int(g))
    return {'boundaries_checked': n, 'missing': missing,
            'ok': len(missing) == 0}


def funding_interval_check(funding_df: pd.DataFrame, entry_ms: int,
                           exit_ms: int, include_end: bool = True) -> dict:
    """Required 8h grid boundaries b with entry_ms < b <= exit_ms (inclusive)."""
    ts = funding_df['ts'].to_numpy(dtype=np.int64)
    first_g = int((entry_ms // EIGHT_H_MS + 1) * EIGHT_H_MS)
    last = exit_ms
    missing = []
    n = 0
    for g in range(first_g, last + 1, EIGHT_H_MS):
        if g <= entry_ms:
            continue
        n += 1
        if not np.any(np.abs(ts - g) <= 60_000):
            missing.append(int(g))
    return {'boundaries_checked': n, 'missing': missing,
            'ok': len(missing) == 0}


def align_grid(data: dict) -> dict:
    """Build aligned [N_REAL_BARS+1, 12] open/close arrays on the UTC hour grid.

    Index N_REAL_BARS (17,160) is the synthetic final boundary bar at
    2026-12-22T00:00:00Z with open=close=last real close for exit processing.
    """
    n = N_REAL_BARS + 1
    ts_expected = START_MS + np.arange(n, dtype=np.int64) * HOUR_MS
    O = np.full((n, N_PAIRS), np.nan)
    C = np.full((n, N_PAIRS), np.nan)
    errors = []
    for j, pair in enumerate(PAIRS):
        b = data['bars'][pair]
        m = dict(zip(b['ts'].astype('int64'), zip(b['open'].astype(float), b['close'].astype(float))))
        for i in range(N_REAL_BARS):
            v = m.get(int(ts_expected[i]))
            if v is None:
                errors.append(f'{pair}: missing grid bar {i}')
                break
            O[i, j], C[i, j] = v
        if i == N_REAL_BARS - 1 and np.isfinite(O[N_REAL_BARS - 1, j]):
            O[N_REAL_BARS, j] = C[N_REAL_BARS, j] = C[N_REAL_BARS - 1, j]
    if errors:
        raise RuntimeError('grid alignment errors: ' + '; '.join(errors[:5]))
    return {'ts': ts_expected, 'O': O, 'C': C}


def funding_rate_grid(data: dict, grid_ts: np.ndarray) -> tuple[np.ndarray, list]:
    """Map settled funding events to aligned hourly bar indices.

    Returns F_rate [N_REAL_BARS+1, 12] (0 where no settlement) and errors.
    """
    n = len(grid_ts)
    F = np.zeros((n, N_PAIRS), dtype=float)
    counts = np.zeros((n, N_PAIRS), dtype=int)
    errors = []
    lo, hi = int(grid_ts[0]) - 60_000, int(grid_ts[-1]) + 60_000
    for j, pair in enumerate(PAIRS):
        f = data['funding'][pair]
        for ts, rate in zip(f['ts'].to_numpy(dtype=np.int64), f['rate'].to_numpy(dtype=float)):
            if ts < lo or ts > hi:
                continue
            k = int(round((ts - START_MS) / HOUR_MS))
            if k < 0 or k >= n or abs(ts - (START_MS + k * HOUR_MS)) > 60_000:
                errors.append(f'{pair}: funding not on hour grid near {ts}')
                continue
            F[k, j] += float(rate)
            counts[k, j] += 1
    if np.any(counts > 1):
        errors.append('multiple funding events mapped to same bar/pair')
    return F, errors


def simulate(W_target: np.ndarray, O: np.ndarray, C: np.ndarray,
             F_rate: np.ndarray, fee_rate: float = FEE_RATE) -> dict:
    """Linear fixed-base hourly simulator exactly per protocol §6.

    W_target [N_REAL_BARS+1, 12] target signed weights held during each bar;
    index N_REAL_BARS is final boundary (target must be 0 for flat exit).
    Returns daily_pnl(715), daily_gross, daily_fee, pair_daily(715,12),
    bar_pnl(17161), fees1x.
    """
    n = W_target.shape[0]
    assert n == N_REAL_BARS + 1 and O.shape == C.shape == F_rate.shape == W_target.shape
    old = np.zeros(N_PAIRS)
    daily = np.zeros(N_DAYS)
    daily_gross = np.zeros(N_DAYS)
    daily_fee = np.zeros(N_DAYS)
    pair_daily = np.zeros((N_DAYS, N_PAIRS))
    daily_fee_pair = np.zeros((N_DAYS, N_PAIRS))
    bar_pnl = np.zeros(n)
    pair_bar_pnl = np.zeros((n, N_PAIRS))
    old_pnl = np.zeros((n, N_PAIRS))
    new_pnl = np.zeros((n, N_PAIRS))
    open_fee = np.zeros((n, N_PAIRS))
    close_fee = np.zeros((n, N_PAIRS))
    funding_bar = np.zeros((n, N_PAIRS))
    gap_bar = np.zeros((n, N_PAIRS))
    intra_bar = np.zeros((n, N_PAIRS))
    for k in range(n):
        ts = START_MS + k * HOUR_MS
        if k == n - 1:
            di = N_DAYS - 1  # final boundary assigned to final day bucket
        else:
            di = int((ts - START_MS) // DAY_MS)
        if di < 0 or di >= N_DAYS:
            raise RuntimeError(f'bar {k} outside daily grid')
        new = W_target[k]
        # funding at bar open on weights held immediately before this bar
        fpnl = -old * F_rate[k]
        # price gap from prior close to this bar open on old weights
        if k > 0:
            gap = old * (O[k] / C[k - 1] - 1.0)
        else:
            gap = np.zeros(N_PAIRS)
        # intra-bar return on new target weights
        intra = new * (C[k] / O[k] - 1.0)
        # rebalance fee at open on absolute weight changes, split open/close
        total_fee = fee_rate * np.abs(new - old)
        of = np.zeros(N_PAIRS)
        for j in range(N_PAIRS):
            o, nw = float(old[j]), float(new[j])
            if o == nw:
                continue
            if o == 0:
                of[j] = fee_rate * abs(nw)
            elif nw == 0:
                of[j] = 0.0
            elif (o > 0) == (nw > 0):
                of[j] = fee_rate * max(0.0, abs(nw) - abs(o))
            else:
                of[j] = fee_rate * abs(nw)
        cf = total_fee - of
        op = gap + fpnl - cf
        npnl = intra - of
        pair_pnl = op + npnl
        pair_bar_pnl[k] = pair_pnl
        old_pnl[k] = op
        new_pnl[k] = npnl
        open_fee[k] = of
        close_fee[k] = cf
        funding_bar[k] = fpnl
        gap_bar[k] = gap
        intra_bar[k] = intra
        daily[di] += float(pair_pnl.sum())
        daily_gross[di] += float((gap + fpnl + intra).sum())
        daily_fee[di] += float(total_fee.sum())
        pair_daily[di] += pair_pnl
        daily_fee_pair[di] += total_fee
        bar_pnl[k] = float(pair_pnl.sum())
        old = new.copy()
    return {'daily_pnl': daily, 'daily_gross': daily_gross,
            'daily_fee': daily_fee, 'pair_daily': pair_daily,
            'daily_fee_pair': daily_fee_pair, 'bar_pnl': bar_pnl,
            'pair_bar_pnl': pair_bar_pnl, 'old_pnl': old_pnl, 'new_pnl': new_pnl,
            'open_fee': open_fee, 'close_fee': close_fee,
            'funding_bar': funding_bar, 'gap_bar': gap_bar, 'intra_bar': intra_bar}


def stats_daily(daily: np.ndarray) -> dict:
    d = np.asarray(daily, dtype=float)
    sd = float(d.std(ddof=1)) if len(d) > 1 else 0.0
    mean = float(d.mean()) if len(d) else 0.0
    sharpe = float(mean / sd * math.sqrt(365.0)) if sd > 0 else 0.0
    total = float(d.sum())
    nav = np.concatenate([[1.0], 1.0 + np.cumsum(d)])
    peak = np.maximum.accumulate(nav)
    dd = (peak - nav) / peak
    return {'n_days': int(len(d)), 'mean_daily': round(mean, 8),
            'std_daily': round(sd, 8), 'sharpe_annual': round(sharpe, 6),
            'total_net_return': round(total, 8), 'final_nav': round(float(1.0 + total), 8),
            'max_drawdown': round(float(dd.max()), 8)}


def max_dd_from_daily(daily: np.ndarray) -> float:
    nav = np.concatenate([[1.0], 1.0 + np.cumsum(np.asarray(daily, dtype=float))])
    peak = np.maximum.accumulate(nav)
    return float(((peak - nav) / peak).max())


def bootstrap_risk(daily: np.ndarray, runs: int = 5000, seed: int = SEED_RISK) -> dict:
    d = np.asarray(daily, dtype=float)
    n = len(d)
    nz = int((np.abs(d) > 1e-15).sum())
    if nz < 10:
        block = 5.0
        source = 'fallback_lt10_nonzero'
    else:
        try:
            block = max(1.0, float(optimal_block_length(d)['stationary']))
            source = 'politis_white_flat_top_c2'
        except Exception:
            block = 5.0
            source = 'fallback_estimator_error'
    rng = np.random.default_rng(seed)
    idx = stationary_bootstrap_indices(n, block, runs, rng)
    # compute max drawdown in chunks to bound memory
    p15 = p10 = 0
    dds = []
    for a in range(0, runs, 500):
        sub = d[idx[a:a + 500]]
        nav = np.concatenate([np.ones((len(sub), 1)), 1.0 + np.cumsum(sub, axis=1)], axis=1)
        peak = np.maximum.accumulate(nav, axis=1)
        dd = ((peak - nav) / peak).max(axis=1)
        dds.append(dd)
        p15 += int((dd >= 0.15).sum())
        p10 += int((dd >= 0.10).sum())
    dds = np.concatenate(dds)
    return {'runs': int(runs), 'seed': int(seed), 'block': round(block, 6),
            'block_source': source, 'prob_dd_ge_15': round(p15 / runs, 6),
            'prob_dd_ge_10': round(p10 / runs, 6),
            'prob_dd_ge_20': round(float((dds >= 0.20).mean()), 6),
            'dd_p50': round(float(np.percentile(dds, 50)), 6),
            'dd_p95': round(float(np.percentile(dds, 95)), 6)}


def p_value_mean_positive(daily: np.ndarray, runs: int = 10000,
                          seed: int = SEED_PVAL, block: float = 5.0) -> dict:
    d = np.asarray(daily, dtype=float)
    n = len(d)
    obs = float(d.mean())
    centered = d - obs
    rng = np.random.default_rng(seed)
    count = 0
    for a in range(0, runs, 2000):
        b = min(2000, runs - a)
        idx = stationary_bootstrap_indices(n, block, b, rng)
        means = centered[idx].mean(axis=1)
        count += int((means >= obs).sum())
    p = (1 + count) / (runs + 1)
    return {'n': n, 'observed_mean_daily': round(obs, 10),
            'runs': int(runs), 'seed': int(seed), 'block': float(block),
            'p_one_sided': round(float(p), 8)}


def bh_adjust(pvals: dict) -> dict:
    ids = sorted(pvals)
    m = len(ids)
    order = sorted(ids, key=lambda k: pvals[k])
    adj = {}
    prev = 1.0
    for rank in range(m, 0, -1):
        k = order[rank - 1]
        val = min(prev, pvals[k] * m / rank)
        adj[k] = min(1.0, val)
        prev = val
    return adj


def cscv_pbo(daily_by_id: dict, blocks: int = 8) -> dict:
    ids = sorted(daily_by_id)
    mat = np.column_stack([daily_by_id[k] for k in ids])
    n = mat.shape[0]
    edges = np.linspace(0, n, blocks + 1, dtype=int)
    block_slices = [np.arange(edges[i], edges[i + 1]) for i in range(blocks)]
    failures = 0
    splits = 0
    details = []
    for comb in combinations(range(blocks), blocks // 2):
        is_idx = np.concatenate([block_slices[i] for i in comb])
        oos_idx = np.concatenate([block_slices[i] for i in range(blocks) if i not in comb])
        def sharpes(idx):
            vals = []
            for j in range(len(ids)):
                x = mat[idx, j]
                sd = x.std(ddof=1)
                vals.append(float(x.mean() / sd * math.sqrt(365)) if sd > 0 else 0.0)
            return np.array(vals)
        is_s = sharpes(is_idx)
        oos_s = sharpes(oos_idx)
        best = int(np.argmax(is_s))  # argmax tie returns first sorted id
        median = float(np.median(oos_s))
        failed = bool(oos_s[best] < median)
        failures += int(failed)
        splits += 1
        details.append({'is_blocks': list(comb), 'best': ids[best],
                        'is_sharpe': round(float(is_s[best]), 6),
                        'oos_sharpe_best': round(float(oos_s[best]), 6),
                        'oos_median': round(median, 6), 'failed': failed})
    return {'ids': ids, 'blocks': blocks, 'splits': splits,
            'failures': failures, 'pbo': round(failures / splits, 6) if splits else None,
            'details_sample': details[:3]}


def dsr_gate(returns, trial_sharpes, n_trials=110) -> dict:
    d = np.asarray(returns, dtype=float)
    res = sv.deflated_sharpe_ratio(d, n_trials=n_trials, trial_sharpes=trial_sharpes)
    cons = sv.deflated_sharpe_ratio(d, n_trials=n_trials)
    sr = float(d.mean() / d.std(ddof=1)) if d.std(ddof=1) > 0 else 0.0
    return {'sr_daily': round(sr, 8),
            'dsr': round(float(res['dsr']), 6),
            'expected_max_sr': round(float(res['expected_max_sr']), 8),
            'trial_sr_variance': float(res['trial_sr_variance']),
            'n_trials': int(n_trials),
            'trial_sharpes_count': len(trial_sharpes),
            'dsr_conservative_default': round(float(cons['dsr']), 6),
            'psr_vs_zero': round(float(res['psr_vs_zero']), 6)}
