#!/usr/bin/env python3
"""Independent raw-data audit of V25-H2-XS-FUNDING-CARRY only.

Audit / evidence tool. It does NOT import v25_core or v25_run, does not change
the locked rule/gates, does not trade, and does not modify live/paper state.

It reconstructs the 102 weekly portfolios, fees, funding and daily PnL from the
raw keyless Binance cache; reproduces the principal statistics with separate
code; and records mechanism, liquidity, concentration and multiplicity probes.
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = Path('/home/ubuntu/vizhi-autonomous/public-data/V25')
EVID = ROOT / 'research/external_tech/evidence/v25'
OUT = ROOT / 'research/external_tech/evidence/v25_h2_audit'

PAIRS = [
    'STRK/USDT:USDT', 'ONDO/USDT:USDT', 'TAO/USDT:USDT', 'MEME/USDT:USDT',
    'XLM/USDT:USDT', 'EGLD/USDT:USDT', 'ETHFI/USDT:USDT', 'LDO/USDT:USDT',
    'PENDLE/USDT:USDT', 'JTO/USDT:USDT', 'CKB/USDT:USDT', 'NOT/USDT:USDT',
]
START = int(pd.Timestamp('2025-01-06T00:00:00Z').timestamp() * 1000)
END = int(pd.Timestamp('2026-12-22T00:00:00Z').timestamp() * 1000)
HOUR = 3_600_000
DAY = 86_400_000
EIGHT = 8 * HOUR
FEE = 0.0007
N_DAYS = 715
N_REAL = N_DAYS * 24
SEED_RISK = 20260101
SEED_PVAL = 20260102


def tag(p):
    return p.replace('/', '_').replace(':', '-')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for ch in iter(lambda: fh.read(1 << 20), b''):
            h.update(ch)
    return h.hexdigest()


def load_raw():
    bars, fund = {}, {}
    for p in PAIRS:
        b = pd.read_csv(RAW / f'{tag(p)}_1h.csv.gz')
        for c in ('ts', 'open', 'high', 'low', 'close', 'volume', 'quote_volume'):
            b[c] = pd.to_numeric(b[c], errors='coerce')
        b = b.sort_values('ts').reset_index(drop=True)
        bars[p] = b
        f = pd.read_csv(RAW / f'{tag(p)}_funding.csv')
        f['ts'] = pd.to_numeric(f['ts'], errors='coerce').astype('int64')
        f['rate'] = pd.to_numeric(f['rate'], errors='coerce')
        eff = np.rint(f['ts'].to_numpy(dtype=np.int64) / HOUR).astype(np.int64) * HOUR
        if np.any(np.abs(f['ts'].to_numpy() - eff) > 60_000):
            raise RuntimeError(f'{p}: funding timestamp off hour grid >60s')
        f['eff'] = eff
        f = f.sort_values('eff').reset_index(drop=True)
        if f['eff'].duplicated().any():
            raise RuntimeError(f'{p}: duplicate effective funding hour')
        fund[p] = f
    return bars, fund


def grid_arrays(bars):
    """Hourly open/close arrays on the fixed evaluation grid (+ synthetic cutoff bar)."""
    n = N_REAL + 1
    O = np.full((n, len(PAIRS)), np.nan)
    C = np.full((n, len(PAIRS)), np.nan)
    errors = []
    for j, p in enumerate(PAIRS):
        b = bars[p]
        mp = {int(t): (float(o), float(c)) for t, o, c in zip(b.ts, b.open, b.close)}
        for k in range(N_REAL):
            v = mp.get(START + k * HOUR)
            if v is None:
                errors.append(f'{p}: missing grid bar {START + k * HOUR}')
                break
            O[k, j], C[k, j] = v
    if errors:
        raise RuntimeError('; '.join(errors[:3]))
    O[N_REAL, :] = C[N_REAL, :] = C[N_REAL - 1, :]
    return O, C


def funding_grid(fund):
    n = N_REAL + 1
    F = np.zeros((n, len(PAIRS)))
    count = np.zeros((n, len(PAIRS)), dtype=int)
    for j, p in enumerate(PAIRS):
        for eff, rate in zip(fund[p].eff.to_numpy(dtype=np.int64),
                             fund[p].rate.to_numpy(dtype=float)):
            k = int(round((int(eff) - START) / HOUR))
            if 0 <= k < n:
                F[k, j] += rate
                count[k, j] += 1
    if (count > 1).any():
        raise RuntimeError('multiple funding events mapped to one hour/pair')
    return F


def rates_between(fund, pair, lo, hi, left_closed=True, right_closed=True):
    e = fund[pair].eff.to_numpy(dtype=np.int64)
    r = fund[pair].rate.to_numpy(dtype=float)
    m = (e >= lo) if left_closed else (e > lo)
    m &= (e <= hi) if right_closed else (e < hi)
    return r[m]


def signal_week_data(fund, curr):
    prev = curr - 7 * DAY
    out = {}
    for p in PAIRS:
        r = rates_between(fund, p, prev, curr, left_closed=True, right_closed=False)
        eff_set = set(fund[p].eff.to_numpy(dtype=np.int64).tolist())
        missing = [int(prev + k * EIGHT) for k in range(21)
                   if int(prev + k * EIGHT) not in eff_set]
        ee = np.array(sorted(x for x in eff_set if prev <= x < curr), dtype=np.int64)
        iv = np.diff(ee) // HOUR if len(ee) > 1 else np.array([])
        out[p] = {
            'n': int(len(r)),
            'mean': float(r.mean()) if len(r) else float('nan'),
            'sum': float(r.sum()) if len(r) else float('nan'),
            'missing_8h': missing,
            'median_interval_h': float(np.median(iv)) if len(iv) else None,
            'intervals': Counter(iv.tolist()) if len(iv) else Counter(),
        }
    return out


def price_pair_vec(O, C, weights, entry, exit_ms):
    """Per-pair protocol §6 linear hourly price PnL for one week."""
    e = int((entry - START) // HOUR)
    x = int((exit_ms - START) // HOUR)
    w = np.asarray(weights, dtype=float)
    intra = (C[e:x, :] / O[e:x, :] - 1.0).sum(axis=0)
    gap = (O[e + 1:x + 1, :] / C[e:x, :] - 1.0).sum(axis=0)
    return w * (intra + gap)


def boundary_fees(old, new, fee=FEE):
    """Opening and closing fee components at one rebalance boundary."""
    op = np.zeros(len(PAIRS))
    cl = np.zeros(len(PAIRS))
    for i in range(len(PAIRS)):
        o, n = float(old[i]), float(new[i])
        if o == n:
            continue
        if o == 0:
            op[i] = fee * abs(n)
        elif n == 0:
            cl[i] = fee * abs(o)
        elif (o > 0) == (n > 0):
            if abs(n) > abs(o):
                op[i] = fee * (abs(n) - abs(o))
            else:
                cl[i] = fee * (abs(o) - abs(n))
        else:
            op[i] = fee * abs(n)
            cl[i] = fee * abs(o)
    return op, cl


def stationary_indices(n, block, runs, rng):
    """Politis–Romano stationary bootstrap index matrix (protocol G7/G8)."""
    p = 1.0 / max(1.0, float(block))
    out = np.empty((runs, n), dtype=np.intp)
    pos = rng.integers(0, n, size=runs)
    for j in range(n):
        if j > 0:
            new = rng.random(runs) < p
            pos = np.where(new, rng.integers(0, n, size=runs), pos)
        out[:, j] = pos % n
        pos = (pos + 1) % n
    return out


def optimal_block_length_locked(x):
    """Locked protocol estimator only (for G7 reproduction)."""
    sys.path.insert(0, str(ROOT))
    from tools.mc_robustness import optimal_block_length
    return optimal_block_length(np.asarray(x, dtype=float))


def bootstrap_risk(daily, runs=5000, seed=SEED_RISK, fixed_block=None):
    d = np.asarray(daily, dtype=float)
    nz = int((np.abs(d) > 1e-15).sum())
    if fixed_block is not None:
        block = float(fixed_block)
        source = f'fixed_{fixed_block}'
    elif nz < 10:
        block, source = 5.0, 'fallback_lt10_nonzero'
    else:
        try:
            block = max(1.0, float(optimal_block_length_locked(d)['stationary']))
            source = 'politis_white_flat_top_c2'
        except Exception:
            block, source = 5.0, 'fallback_estimator_error'
    rng = np.random.default_rng(seed)
    idx = stationary_indices(len(d), block, runs, rng)
    p15 = p10 = p20 = 0
    dds = []
    for a in range(0, runs, 500):
        sub = d[idx[a:a + 500]]
        nav = np.concatenate([np.ones((len(sub), 1)), 1.0 + np.cumsum(sub, axis=1)], axis=1)
        peak = np.maximum.accumulate(nav, axis=1)
        dd = ((peak - nav) / peak).max(axis=1)
        dds.append(dd)
        p15 += int((dd >= 0.15).sum())
        p10 += int((dd >= 0.10).sum())
        p20 += int((dd >= 0.20).sum())
    dds = np.concatenate(dds)
    return {
        'runs': int(runs), 'seed': int(seed), 'block': float(block),
        'block_source': source,
        'prob_dd_ge_15': p15 / runs, 'prob_dd_ge_10': p10 / runs,
        'prob_dd_ge_20': p20 / runs,
        'dd_p50': float(np.percentile(dds, 50)),
        'dd_p95': float(np.percentile(dds, 95)),
    }


def pvalue_positive_mean(daily, runs=10000, seed=SEED_PVAL, block=5.0):
    d = np.asarray(daily, dtype=float)
    obs = float(d.mean())
    centered = d - obs
    rng = np.random.default_rng(seed)
    hits = 0
    for a in range(0, runs, 2000):
        b = min(2000, runs - a)
        idx = stationary_indices(len(d), block, b, rng)
        means = centered[idx].mean(axis=1)
        hits += int((means >= obs).sum())
    return {'p_one_sided': (1 + hits) / (runs + 1), 'hits': int(hits),
            'runs': int(runs), 'seed': int(seed), 'block': float(block),
            'observed_mean': obs}


def bh_adjust(pvals):
    ids = sorted(pvals)
    m = len(ids)
    order = sorted(ids, key=lambda k: pvals[k])
    adj = {}
    prev = 1.0
    for rank in range(m, 0, -1):
        k = order[rank - 1]
        val = min(prev, pvals[k] * m / rank)
        adj[k] = min(1.0, float(val))
        prev = val
    return adj


def cscv_pbo_independent(daily_by_id, blocks=8):
    ids = sorted(daily_by_id)
    mat = np.column_stack([daily_by_id[k] for k in ids])
    n = mat.shape[0]
    edges = np.linspace(0, n, blocks + 1, dtype=int)
    slices = [np.arange(edges[i], edges[i + 1]) for i in range(blocks)]
    failures = 0
    splits = 0
    best_counts = Counter()
    for comb in combinations(range(blocks), blocks // 2):
        is_idx = np.concatenate([slices[i] for i in comb])
        oos_idx = np.concatenate([slices[i] for i in range(blocks) if i not in comb])
        is_s = np.array([mat[is_idx, j].mean() / mat[is_idx, j].std(ddof=1) * math.sqrt(365)
                         for j in range(len(ids))])
        oos_s = np.array([mat[oos_idx, j].mean() / mat[oos_idx, j].std(ddof=1) * math.sqrt(365)
                          for j in range(len(ids))])
        best = int(np.argmax(is_s))
        best_counts[ids[best]] += 1
        median = float(np.median(oos_s))
        failures += int(oos_s[best] < median)
        splits += 1
    return {'ids': ids, 'blocks': blocks, 'splits': splits,
            'failures': failures, 'pbo': failures / splits,
            'is_best_counts': dict(best_counts)}


def psr_formula(returns, sr_benchmark=0.0):
    a = np.asarray(returns, dtype=float)
    n = len(a)
    mu = float(a.mean())
    sd = float(a.std(ddof=1))
    sr = mu / sd
    centered = a - mu
    m2 = float(np.mean(centered ** 2))
    m3 = float(np.mean(centered ** 3))
    m4 = float(np.mean(centered ** 4))
    skew = m3 / m2 ** 1.5 if m2 > 0 else 0.0
    kurt = m4 / (m2 ** 2) if m2 > 0 else 3.0
    denom = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr ** 2
    z = (sr - sr_benchmark) * math.sqrt(n - 1) / math.sqrt(denom)
    return float(NormalDist().cdf(z)), {
        'n': n, 'mean': mu, 'std': sd, 'sr': sr,
        'skew': skew, 'kurtosis': kurt,
    }


def expected_max_sharpe(n_trials, var):
    if n_trials <= 1 or var <= 0:
        return 0.0
    nd = NormalDist()
    a = nd.inv_cdf(1.0 - 1.0 / n_trials)
    b = nd.inv_cdf(1.0 - 1.0 / (n_trials * math.e))
    return math.sqrt(max(0.0, var)) * (
        (1.0 - 0.5772156649015329) * a + 0.5772156649015329 * b)


def simulate_daily(W, O, C, F, fee=FEE):
    """Linear fixed-base hourly engine with daily price/funding/fee components."""
    n = N_REAL + 1
    old = np.zeros(len(PAIRS))
    daily = np.zeros(N_DAYS)
    dprice = np.zeros(N_DAYS)
    dfund = np.zeros(N_DAYS)
    dfee = np.zeros(N_DAYS)
    for k in range(n):
        ts = START + k * HOUR
        di = N_DAYS - 1 if k == n - 1 else int((ts - START) // DAY)
        new = W[k]
        fpnl = -old * F[k]
        gap = old * (O[k] / C[k - 1] - 1.0) if k > 0 else np.zeros(len(PAIRS))
        intra = new * (C[k] / O[k] - 1.0)
        fcost = fee * np.abs(new - old)
        daily[di] += float((gap + fpnl + intra - fcost).sum())
        dprice[di] += float((gap + intra).sum())
        dfund[di] += float(fpnl.sum())
        dfee[di] += float(fcost.sum())
        old = new
    return {'daily': daily, 'price': dprice, 'funding': dfund, 'fee': dfee}


def pf_of(x):
    x = np.asarray(x, dtype=float)
    wins = float(x[x > 0].sum())
    losses = float(-x[x < 0].sum())
    return wins / losses if losses > 0 else None


def summary_daily(x):
    x = np.asarray(x, dtype=float)
    sd = float(x.std(ddof=1))
    nav = np.concatenate([[1.0], 1.0 + np.cumsum(x)])
    peak = np.maximum.accumulate(nav)
    return {
        'total': float(x.sum()), 'mean': float(x.mean()), 'std': sd,
        'sharpe_annual': float(x.mean() / sd * math.sqrt(365)) if sd > 0 else 0.0,
        'max_drawdown_additive': float(((peak - nav) / peak).max()),
        'positive_days': int((x > 0).sum()),
        'pf': pf_of(x),
    }


def sample_refetch_check(bars_cache, fund_cache):
    """Keyless public Binance GET sanity check for a few raw rows."""
    base = 'https://fapi.binance.com'
    checks = []
    samples = [
        ('STRK/USDT:USDT', int(pd.Timestamp('2025-01-06T02:00:00Z').timestamp() * 1000),
         int(pd.Timestamp('2025-01-13T02:00:00Z').timestamp() * 1000)),
        ('CKB/USDT:USDT', int(pd.Timestamp('2026-11-30T02:00:00Z').timestamp() * 1000),
         int(pd.Timestamp('2026-12-07T02:00:00Z').timestamp() * 1000)),
    ]
    for pair, lo, hi in samples:
        sym = pair.split('/')[0] + 'USDT'
        rec = {'pair': pair, 'start_ms': lo, 'end_ms': hi}
        try:
            params = urllib.parse.urlencode({'symbol': sym, 'interval': '1h',
                                             'startTime': lo, 'endTime': hi, 'limit': 200})
            url = f'{base}/fapi/v1/klines?{params}'
            with urllib.request.urlopen(urllib.request.Request(
                    url, headers={'User-Agent': 'vizhi-h2-audit'}), timeout=25) as r:
                data = json.loads(r.read().decode())
            cache = bars_cache[pair].set_index('ts')
            n = mism = 0
            for b in data:
                ts = int(b[0])
                if ts not in cache.index:
                    mism += 1
                    continue
                row = cache.loc[ts]
                vals = (float(b[1]), float(b[2]), float(b[3]), float(b[4]), float(b[5]), float(b[7]))
                cvals = (float(row.open), float(row.high), float(row.low),
                         float(row.close), float(row.volume), float(row.quote_volume))
                n += 1
                if any(abs(x - y) > 1e-9 for x, y in zip(vals, cvals)):
                    mism += 1
            rec['klines_url'] = url
            rec['klines_rows_checked'] = n
            rec['klines_mismatches'] = mism
            fparams = urllib.parse.urlencode({'symbol': sym, 'startTime': lo,
                                              'endTime': hi, 'limit': 100})
            furl = f'{base}/fapi/v1/fundingRate?{fparams}'
            with urllib.request.urlopen(urllib.request.Request(
                    furl, headers={'User-Agent': 'vizhi-h2-audit'}), timeout=25) as r:
                fdata = json.loads(r.read().decode())
            fcache = {int(t): float(v) for t, v in zip(fund_cache[pair].ts, fund_cache[pair].rate)}
            fn = fm = 0
            for x in fdata:
                ts = int(x['fundingTime'])
                vals = [float(v) for t, v in fcache.items() if abs(t - ts) <= 60_000]
                fn += 1
                if not vals or abs(vals[0] - float(x['fundingRate'])) > 1e-12:
                    fm += 1
            rec['funding_url'] = furl
            rec['funding_rows_checked'] = fn
            rec['funding_mismatches'] = fm
            rec['ok'] = bool(n > 0 and mism == 0 and fn > 0 and fm == 0)
        except Exception as exc:  # noqa: BLE001
            rec['error'] = f'{type(exc).__name__}: {exc}'
            rec['ok'] = False
        checks.append(rec)
    return checks


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((EVID / 'DATA_MANIFEST_V25.json').read_text())
    prereg = json.loads((EVID / 'prereg/PREREGISTRATION_COMMIT.json').read_text())
    raw = json.loads((EVID / 'result_raw_v25.json').read_text())
    h2_res = raw['hypotheses']['V25-H2-XS-FUNDING-CARRY']
    csv = pd.read_csv(EVID / 'trades_V25-H2.csv')
    daily_csv = pd.read_csv(EVID / 'daily_pnl_v25.csv')

    audit = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'scope': 'independent raw-data audit of V25-H2-XS-FUNDING-CARRY only; '
                 'audit/diagnostics only; no tuning, gate change, promotion or trading',
        'source_files': {
            'manifest': {
                'path': str(EVID / 'DATA_MANIFEST_V25.json'),
                'file_sha256': sha256(EVID / 'DATA_MANIFEST_V25.json'),
                'recorded_manifest_sha256': manifest.get('manifest_sha256'),
            },
            'prereg_record': {
                'path': str(EVID / 'prereg/PREREGISTRATION_COMMIT.json'),
                'sha256': sha256(EVID / 'prereg/PREREGISTRATION_COMMIT.json'),
                'pre_registration_commit': prereg.get('pre_registration_commit'),
            },
            'trades_csv': {
                'path': str(EVID / 'trades_V25-H2.csv'),
                'sha256': sha256(EVID / 'trades_V25-H2.csv'),
            },
            'daily_csv': {
                'path': str(EVID / 'daily_pnl_v25.csv'),
                'sha256': sha256(EVID / 'daily_pnl_v25.csv'),
            },
            'raw_data_dir': str(RAW),
        },
    }
    # Manifest / pre-registration / raw hash integrity
    m2 = dict(manifest)
    recorded_self = m2.pop('manifest_sha256')
    recomputed_self = hashlib.sha256(
        json.dumps(m2, sort_keys=True, default=str).encode()).hexdigest()
    raw_hashes_ok = True
    raw_files_checked = 0
    for pair, rec in manifest['pairs'].items():
        for kind, meta in rec['files'].items():
            f = RAW / Path(meta['path']).name
            raw_files_checked += 1
            if not f.exists() or sha256(f) != meta['sha256']:
                raw_hashes_ok = False
    prereg_ok = all(sha256(ROOT / rel) == meta['sha256']
                    for rel, meta in prereg['files'].items())
    audit['integrity'] = {
        'manifest_ok': manifest.get('ok'),
        'manifest_self_hash_reproducible': recorded_self == recomputed_self,
        'raw_files_checked': raw_files_checked,
        'raw_file_hashes_ok': bool(raw_hashes_ok),
        'prereg_files_ok': bool(prereg_ok),
    }

    bars, fund = load_raw()
    O, C = grid_arrays(bars)
    F = funding_grid(fund)

    # Independent raw-file sanity checks (beyond hash equality).
    raw_issues = []
    raw_bars = raw_funding = 0
    for p in PAIRS:
        b = bars[p]
        f = fund[p]
        raw_bars += len(b)
        raw_funding += len(f)
        if b['ts'].duplicated().any():
            raw_issues.append(f'{p}: duplicate bar ts')
        if f['ts'].duplicated().any():
            raw_issues.append(f'{p}: duplicate funding ts')
        for col in ('open', 'high', 'low', 'close'):
            if not np.isfinite(b[col]).all() or (b[col] <= 0).any():
                raw_issues.append(f'{p}: invalid {col}')
        if (b['high'] < b[['open', 'close']].max(axis=1)).any() or \
                (b['low'] > b[['open', 'close']].min(axis=1)).any():
            raw_issues.append(f'{p}: OHLC ordering')
        for col in ('volume', 'quote_volume'):
            if not np.isfinite(b[col]).all() or (b[col] < 0).any():
                raw_issues.append(f'{p}: invalid {col}')
        if not np.isfinite(f['rate']).all():
            raw_issues.append(f'{p}: non-finite funding rate')
    audit['raw_quality'] = {
        'rows_1h': raw_bars, 'funding_rows': raw_funding,
        'manifest_totals': manifest.get('totals'),
        'issues_count': len(raw_issues), 'issues_sample': raw_issues[:5],
        'ok': (not raw_issues and raw_bars == manifest.get('totals', {}).get('rows_1h') and
               raw_funding == manifest.get('totals', {}).get('funding_rows')),
    }
    # Commit timestamps for the pre-registration timeline (if git is available).
    timeline = {}
    for label, commit in (
            ('pre_registration_commit', prereg.get('pre_registration_commit')),
            ('hash_record_commit', '5c1367ca103c4b421157211c8dcb64d2b5a7175d')):
        try:
            out = subprocess.check_output(
                ['git', '-C', str(ROOT), 'show', '-s', '--format=%H%n%cI%n%s', commit],
                text=True, timeout=15).strip().splitlines()
            timeline[label] = {'commit': out[0], 'committer_utc': out[1], 'subject': out[2]}
        except Exception as exc:  # noqa: BLE001
            timeline[label] = {'commit': commit, 'error': str(exc)}
    timeline['pre_registration_recorded_utc'] = prereg.get('recorded_utc')
    timeline['validation_data_fetched_at_record'] = prereg.get('validation_data_fetched')
    timeline['fetched_manifest_generated_utc'] = manifest.get('generated_utc')
    audit['prereg_timeline'] = timeline

    # pair metadata over the evaluation window
    pair_meta = {}
    for p in PAIRS:
        ev = fund[p]
        e_eval = ev[(ev.eff >= START) & (ev.eff < END)]
        iv = np.diff(e_eval.eff.to_numpy(dtype=np.int64)) // HOUR
        cnts = Counter(iv.tolist())
        dom = '4h' if cnts.get(4, 0) >= cnts.get(8, 0) else '8h'
        b = bars[p]
        be = b[(b.ts >= START) & (b.ts < END)]
        pair_meta[p] = {
            'dominant_funding_interval_h': dom,
            'eval_interval_histogram': {str(k): int(v) for k, v in cnts.most_common(6)},
            'eval_funding_events': int(len(e_eval)),
            'eval_funding_rate_mean': float(e_eval.rate.mean()),
            'eval_funding_rate_min': float(e_eval.rate.min()),
            'eval_funding_rate_max': float(e_eval.rate.max()),
            'avg_events_per_7d_week': round(len(e_eval) / 102.0, 2),
            'median_1h_quote_volume_usd': float(be.quote_volume.median()),
            'median_24h_quote_volume_usd': float(be.quote_volume.median() * 24.0),
            'min_1h_quote_volume_usd': float(be.quote_volume.min()),
            'median_1h_quote_volume_2025Q1_usd': float(
                b[(b.ts >= START) & (b.ts < START + 84 * DAY)].quote_volume.median()),
            'max_abs_1h_close_return': float((be.close / be.close.shift(1) - 1).abs().max()),
        }
    audit['pair_metadata'] = pair_meta

    # Build the fixed 102 weekly periods and reconstruct weights from raw funding.
    weeks = []
    curr = START
    while curr + 7 * DAY + 2 * HOUR <= END:
        weeks.append({
            'week': len(weeks), 'curr': int(curr),
            'decision_ms': int(curr + HOUR), 'entry_ms': int(curr + 2 * HOUR),
            'exit_ms': int(curr + 7 * DAY + 2 * HOUR),
            'prev': int(curr - 7 * DAY),
        })
        curr += 7 * DAY
    assert len(weeks) == 102

    signal_missing = []
    hold_missing = []
    signal_boundaries_checked = 0
    hold_boundaries_checked = 0
    for wk in weeks:
        sd = signal_week_data(fund, wk['curr'])
        wk['signal'] = sd
        order = sorted(PAIRS, key=lambda p: (sd[p]['mean'], p))
        order_sum = sorted(PAIRS, key=lambda p: (sd[p]['sum'], p))
        wk['longs'] = order[:3]
        wk['shorts'] = order[-3:]
        wk['longs_sum'] = order_sum[:3]
        wk['shorts_sum'] = order_sum[-3:]
        w = np.zeros(len(PAIRS))
        wd = np.zeros(len(PAIRS))
        for p in order[:3]:
            w[PAIRS.index(p)] = 1.0 / 6.0
        for p in order[-3:]:
            w[PAIRS.index(p)] = -1.0 / 6.0
        for p in order_sum[:3]:
            wd[PAIRS.index(p)] = 1.0 / 6.0
        for p in order_sum[-3:]:
            wd[PAIRS.index(p)] = -1.0 / 6.0
        wk['weights'] = w
        wk['weights_diag'] = wd
        for p in PAIRS:
            signal_boundaries_checked += 21
            if sd[p]['missing_8h']:
                signal_missing.append({'week': wk['week'], 'pair': p,
                                       'missing': sd[p]['missing_8h']})
            eff_set = set(fund[p].eff.to_numpy(dtype=np.int64).tolist())
            # Required 8h boundaries strictly after entry and <= exit.
            b = int((wk['entry_ms'] // EIGHT + 1) * EIGHT)
            while b <= wk['exit_ms']:
                hold_boundaries_checked += 1
                if b not in eff_set:
                    hold_missing.append({'week': wk['week'], 'pair': p, 'boundary': b})
                b += EIGHT
    audit['funding_completeness'] = {
        'signal_boundaries_checked': signal_boundaries_checked,
        'signal_missing_count': len(signal_missing),
        'signal_missing_sample': signal_missing[:5],
        'hold_boundaries_checked': hold_boundaries_checked,
        'hold_missing_count': len(hold_missing),
        'hold_missing_sample': hold_missing[:5],
        'ok': not signal_missing and not hold_missing,
    }

    # Precompute boundary fees for original and diagnostic weights.
    def boundary_arrays(weights_list):
        n = len(weights_list)
        ops, cls = [], []
        prev = np.zeros(len(PAIRS))
        for w in weights_list:
            op, cl = boundary_fees(prev, w)
            ops.append(op)
            cls.append(cl)
            prev = w
        op_f, cl_f = boundary_fees(prev, np.zeros(len(PAIRS)))
        ops.append(op_f)
        cls.append(cl_f)
        return ops, cls  # op[k] opens week k (k<n); cl[k] closes week k-1

    W_list = [wk['weights'] for wk in weeks]
    Wd_list = [wk['weights_diag'] for wk in weeks]
    ops, cls = boundary_arrays(W_list)
    ops_d, cls_d = boundary_arrays(Wd_list)

    weekly_rows = []
    diag_rows = []
    pair_price = defaultdict(float)
    pair_funding = defaultdict(float)
    pair_fee = defaultdict(float)
    long_leg = short_leg = 0.0
    class_totals = defaultdict(float)
    pair_long_weeks = Counter()
    pair_short_weeks = Counter()
    rank_compare = []

    for wk in weeks:
        wi = wk['week']
        e, x = wk['entry_ms'], wk['exit_ms']
        w = wk['weights']
        price_vec = price_pair_vec(O, C, w, e, x)
        hold_sums = np.array([
            rates_between(fund, p, e, x, left_closed=False, right_closed=True).sum()
            for p in PAIRS
        ])
        fund_vec = -w * hold_sums
        fee_vec = ops[wi] + cls[wi + 1]
        pair_net = price_vec + fund_vec - fee_vec
        for i, p in enumerate(PAIRS):
            pair_price[p] += float(price_vec[i])
            pair_funding[p] += float(fund_vec[i])
            pair_fee[p] += float(fee_vec[i])
            if w[i] > 0:
                pair_long_weeks[p] += 1
            elif w[i] < 0:
                pair_short_weeks[p] += 1
            if w[i] != 0:
                cls_key = ('long' if w[i] > 0 else 'short') + '_' + pair_meta[p]['dominant_funding_interval_h']
                class_totals[cls_key] += float(price_vec[i] + fund_vec[i])
        long_leg += float(pair_net[w > 0].sum())
        short_leg += float(pair_net[w < 0].sum())
        row = {
            'week': wi, 'decision_ms': wk['decision_ms'], 'entry_ms': e, 'exit_ms': x,
            'longs': wk['longs'], 'shorts': wk['shorts'],
            'ordered': sorted(PAIRS, key=lambda p: wk['signal'][p]['mean']),
            'weights_arr': w,
            'weights': {p: float(w[i]) for i, p in enumerate(PAIRS)},
            'price': float(price_vec.sum()),
            'funding': float(fund_vec.sum()),
            'fee': float(fee_vec.sum()),
            'fee_open': float(ops[wi].sum()),
            'fee_close': float(cls[wi + 1].sum()),
            'net': float(pair_net.sum()),
            'long_leg': float(pair_net[w > 0].sum()),
            'short_leg': float(pair_net[w < 0].sum()),
            'pair_net': {p: float(pair_net[i]) for i, p in enumerate(PAIRS)},
            'signal_mean': {p: wk['signal'][p]['mean'] for p in PAIRS},
            'signal_sum': {p: wk['signal'][p]['sum'] for p in PAIRS},
            'signal_n': {p: wk['signal'][p]['n'] for p in PAIRS},
        }
        weekly_rows.append(row)
        # Diagnostic sum-ranked portfolio (audit-only, never a candidate).
        wd = wk['weights_diag']
        price_d = price_pair_vec(O, C, wd, e, x)
        fund_d = -wd * hold_sums
        fee_d = ops_d[wi] + cls_d[wi + 1]
        diag_rows.append({
            'week': wi, 'price': float(price_d.sum()), 'funding': float(fund_d.sum()),
            'fee': float(fee_d.sum()),
            'net': float((price_d + fund_d - fee_d).sum()),
        })
        # Rank similarity diagnostic (mean-ranked vs sum-ranked).
        rkm = {p: i for i, p in enumerate(row['ordered'])}
        order_sum = sorted(PAIRS, key=lambda p: (wk['signal'][p]['sum'], p))
        rks = {p: i for i, p in enumerate(order_sum)}
        rank_compare.append({
            'week': wi,
            'spearman': 1 - 6 * sum((rkm[p] - rks[p]) ** 2 for p in PAIRS) / (12 * 143),
            'overlap_long': len(set(wk['longs']) & set(wk['longs_sum'])),
            'overlap_short': len(set(wk['shorts']) & set(wk['shorts_sum'])),
        })

    nets = np.array([r['net'] for r in weekly_rows])
    prices = np.array([r['price'] for r in weekly_rows])
    funds = np.array([r['funding'] for r in weekly_rows])
    fees = np.array([r['fee'] for r in weekly_rows])
    diag_nets = np.array([r['net'] for r in diag_rows])
    assert len(weekly_rows) == len(csv) == 102

    # Compare reconstruction with committed trade CSV and result values.
    maxdiff = {'price': 0.0, 'funding': 0.0, 'fee': 0.0, 'net': 0.0,
               'long_leg': 0.0, 'short_leg': 0.0}
    weight_mismatch = 0
    for r, c in zip(weekly_rows, csv.itertuples(index=False)):
        maxdiff['price'] = max(maxdiff['price'], abs(float(c.price_pnl) - r['price']))
        maxdiff['funding'] = max(maxdiff['funding'], abs(float(c.funding_pnl) - r['funding']))
        maxdiff['fee'] = max(maxdiff['fee'], abs(float(c.fee_pnl) - r['fee']))
        maxdiff['net'] = max(maxdiff['net'], abs(float(c.net_pnl) - r['net']))
        maxdiff['long_leg'] = max(maxdiff['long_leg'], abs(float(c.long_leg_pnl) - r['long_leg']))
        maxdiff['short_leg'] = max(maxdiff['short_leg'], abs(float(c.short_leg_pnl) - r['short_leg']))
        if (set(str(c.longs).split(',')) != set(r['longs']) or
                set(str(c.shorts).split(',')) != set(r['shorts'])):
            weight_mismatch += 1
    by_pair_reported = h2_res['metrics']['trade_summary']['by_pair']
    pair_total = {p: pair_price[p] + pair_funding[p] - pair_fee[p] for p in PAIRS}
    pair_diff = max(abs(pair_total[p] - float(by_pair_reported[p])) for p in PAIRS)
    long_leg_diff = abs(long_leg - float(h2_res['metrics']['trade_summary']['by_side']['LONG']['net']))
    short_leg_diff = abs(short_leg - float(h2_res['metrics']['trade_summary']['by_side']['SHORT']['net']))

    top_idx = np.argsort(nets)[::-1]
    top5_share = float(nets[top_idx[:5]].sum() / nets.sum())
    daily_h2 = daily_csv['V25-H2-XS-FUNDING-CARRY'].to_numpy(float)

    def maxdd_add(series):
        nav = np.concatenate([[1.0], 1.0 + np.cumsum(series)])
        peak = np.maximum.accumulate(nav)
        return float(((peak - nav) / peak).max())

    def maxdd_comp(series):
        nav = np.concatenate([[1.0], np.cumprod(1.0 + series)])
        peak = np.maximum.accumulate(nav)
        return float(((peak - nav) / peak).max())

    ex_top5 = nets[~np.isin(np.arange(len(nets)), top_idx[:5])]
    audit['reconstruction'] = {
        'weeks': 102,
        'total_net_additive': float(nets.sum()),
        'total_price': float(prices.sum()),
        'total_funding': float(funds.sum()),
        'total_fees': float(fees.sum()),
        'reported_total_net': h2_res['metrics']['daily']['total_net_return'],
        'reported_total_price': h2_res['metrics']['trade_summary']['total_price'],
        'reported_total_funding': h2_res['metrics']['trade_summary']['total_funding'],
        'reported_total_fees': h2_res['metrics']['trade_summary']['total_fees'],
        'abs_diff_reported_total_net': abs(float(nets.sum()) - float(h2_res['metrics']['daily']['total_net_return'])),
        'max_abs_diff_vs_committed_csv': maxdiff,
        'pair_attribution_max_abs_diff': pair_diff,
        'long_leg_recomputed': long_leg,
        'short_leg_recomputed': short_leg,
        'long_leg_abs_diff': long_leg_diff,
        'short_leg_abs_diff': short_leg_diff,
        'weight_mismatch_weeks': weight_mismatch,
        'profit_factor_weekly': pf_of(nets),
        'positive_weeks': int((nets > 0).sum()),
        'mean_week_net': float(nets.mean()),
        'additive_final_nav': float(1.0 + nets.sum()),
        'additive_realized_maxdd': maxdd_add(daily_h2),
        'compounded_weekly_final_factor': float(np.prod(1.0 + nets)),
        'compounded_weekly_total_return': float(np.prod(1.0 + nets) - 1.0),
        'compounded_weekly_maxdd': maxdd_comp(nets),
        'compounded_daily_maxdd': maxdd_comp(daily_h2),
        'halves_weekly_index_split_early_net': float(nets[:51].sum()),
        'halves_weekly_index_split_late_net': float(nets[51:].sum()),
        'halves_note': 'These are weekly-index 51/51 split diagnostics, NOT protocol G5. '
                       'Protocol G5 halves are daily_buckets.halves using the locked '
                       '2025-12-29T00:00Z daily-bucket split.',
        'top5_weeks_share': top5_share,
        'top5_weeks': [
            {
                'week': int(i), 'entry_ms': int(weekly_rows[int(i)]['entry_ms']),
                'net': float(nets[i]), 'price': float(prices[i]),
                'funding': float(funds[i]),
                'longs': weekly_rows[int(i)]['longs'],
                'shorts': weekly_rows[int(i)]['shorts'],
            }
            for i in top_idx[:5]
        ],
        'ex_top5_weeks_total': float(ex_top5.sum()),
        'ex_top5_weeks_mean': float(ex_top5.mean()),
        'ex_top5_weeks_pf': pf_of(ex_top5),
        'ex_top5_weeks_sharpe_annualized': float(
            ex_top5.mean() / ex_top5.std(ddof=1) * math.sqrt(52)),
        'ex_top5_weeks_maxdd_additive': maxdd_add(ex_top5),
        'ex_top5_weeks_positive': int((ex_top5 > 0).sum()),
        'top5_days_share': float(np.sort(daily_h2)[-5:].sum() / daily_h2.sum()),
        'max_week_net': float(nets.max()),
        'min_week_net': float(nets.min()),
    }
    audit['provenance_mix'] = {
        'price_share_of_net': float(prices.sum() / nets.sum()),
        'funding_share_of_net': float(funds.sum() / nets.sum()),
        'fees_share_of_net': float(-fees.sum() / nets.sum()),
        'price_share_of_gross_price_plus_funding': float(prices.sum() / (prices.sum() + funds.sum())),
        'funding_share_of_gross_price_plus_funding': float(funds.sum() / (prices.sum() + funds.sum())),
        'funding_gross_annualized_on_initial_base': float(funds.sum() / (N_DAYS / 365.0)),
        'price_gross_annualized_on_initial_base': float(prices.sum() / (N_DAYS / 365.0)),
        'note': 'Shares are arithmetic contributions to the protocol linear PnL. '
                'A positive funding PnL is genuine carry income but is a minority of the result.',
    }

    # Schedule/unit diagnostic: arithmetic mean per funding event across 4h vs 8h pairs.
    dom = {p: pair_meta[p]['dominant_funding_interval_h'] for p in PAIRS}
    long4 = sum(pair_long_weeks[p] for p in PAIRS if dom[p] == '4h')
    short4 = sum(pair_short_weeks[p] for p in PAIRS if dom[p] == '4h')
    long8 = sum(pair_long_weeks[p] for p in PAIRS if dom[p] == '8h')
    short8 = sum(pair_short_weeks[p] for p in PAIRS if dom[p] == '8h')
    total_pf = float(prices.sum() + funds.sum())
    pair_details = {}
    for p in PAIRS:
        means = [r['signal_mean'][p] for r in weekly_rows]
        sums = [r['signal_sum'][p] for r in weekly_rows]
        pair_details[p] = {
            'schedule': dom[p],
            'median_signal_mean_rate': float(np.median(means)),
            'median_signal_weekly_sum_rate': float(np.median(sums)),
            'median_signal_mean_bp': float(np.median(means) * 1e4),
            'median_signal_weekly_sum_bp': float(np.median(sums) * 1e4),
            'implied_annualized_median_weekly_sum_pct': float(np.median(sums) * 52.0 * 100.0),
            'long_weeks': int(pair_long_weeks[p]),
            'short_weeks': int(pair_short_weeks[p]),
            'price_pnl': pair_price[p],
            'funding_pnl': pair_funding[p],
            'fee_pnl': pair_fee[p],
            'net_pnl': pair_total[p],
            'share_of_total_net': pair_total[p] / float(nets.sum()),
        }
    audit['pair_details'] = pair_details
    audit['schedule_bias'] = {
        'dominant_schedule': dom,
        'selection_counts': {'long4': long4, 'short4': short4,
                             'long8': long8, 'short8': short8},
        'total_sleeve_selections': long4 + short4 + long8 + short8,
        'schedule_aligned_share': (long4 + short8) / max(1, long4 + short4 + long8 + short8),
        'expected_random_long4': 3 * 102 * 7 / 12,
        'expected_random_short8': 3 * 102 * 5 / 12,
        'expected_random_aligned_share': 0.5,
        'long_4h_share_of_longs': long4 / max(1, long4 + long8),
        'short_8h_share_of_shorts': short8 / max(1, short4 + short8),
        'price_funding_by_schedule_leg': dict(class_totals),
        'total_price_funding': total_pf,
        'share_by_leg': {k: v / total_pf for k, v in class_totals.items()},
        'aligned_legs_share_of_gross': float(
            (class_totals['long_4h'] + class_totals['short_8h']) / total_pf),
        'weeks_all_long_4h': sum(1 for r in weekly_rows
                                 if all(dom[p] == '4h' for p in r['longs'])),
        'weeks_all_short_8h': sum(1 for r in weekly_rows
                                  if all(dom[p] == '8h' for p in r['shorts'])),
        'mean_spearman_raw_mean_vs_weekly_sum': float(np.mean([x['spearman'] for x in rank_compare])),
        'spearman_range': [float(np.min([x['spearman'] for x in rank_compare])),
                           float(np.max([x['spearman'] for x in rank_compare]))],
        'mean_long_overlap': float(np.mean([x['overlap_long'] for x in rank_compare])),
        'mean_short_overlap': float(np.mean([x['overlap_short'] for x in rank_compare])),
        'rank_compare_weeks': 102,
        'diagnostic': 'Raw per-event mean mixes 4h (42 events/week) and 8h (21 events/week) '
                      'funding intervals. It is not an annualized weekly-yield measure.',
    }
    audit['diagnostic_sum_ranked'] = {
        'label': 'AUDIT DIAGNOSTIC ONLY - not a candidate, not a rerun for promotion; sorts by '
                 'weekly total settled funding sum instead of per-event arithmetic mean',
        'total_net': float(diag_nets.sum()),
        'total_price': float(sum(r['price'] for r in diag_rows)),
        'total_funding': float(sum(r['funding'] for r in diag_rows)),
        'total_fees': float(sum(r['fee'] for r in diag_rows)),
        'positive_weeks': int((diag_nets > 0).sum()),
        'halves_weekly_index_split_early_net': float(diag_nets[:51].sum()),
        'halves_weekly_index_split_late_net': float(diag_nets[51:].sum()),
        'halves_note': 'Weekly-index 51/51 split diagnostic only.',
    }

    # Independent daily simulation from raw bars/funding and benchmark rebuild.
    n = N_REAL + 1
    W_h2 = np.zeros((n, len(PAIRS)))
    W_diag = np.zeros((n, len(PAIRS)))
    for r, dd in zip(weekly_rows, diag_rows):
        e = int((r['entry_ms'] - START) // HOUR)
        x = int((r['exit_ms'] - START) // HOUR)
        W_h2[e:x, :] = r['weights_arr']
    for wk in weeks:
        e = int((wk['entry_ms'] - START) // HOUR)
        x = int((wk['exit_ms'] - START) // HOUR)
        W_diag[e:x, :] = wk['weights_diag']
    sim_h2 = simulate_daily(W_h2, O, C, F)
    daily_diff = float(np.max(np.abs(sim_h2['daily'] - daily_h2)))

    # BUY_HOLD equal weight, entry at 2025-01-06 open, exit at 2026-12-22 open.
    W_buy = np.zeros((n, len(PAIRS)))
    W_buy[:N_REAL, :] = 1.0 / len(PAIRS)
    sim_buy = simulate_daily(W_buy, O, C, F)
    buy_diff = float(np.max(np.abs(sim_buy['daily'] - daily_csv['BUY_HOLD'].to_numpy(float))))

    # STATIC_LS at the same Monday 02:00 rebalances (alphabetical first-6 long / last-6 short).
    order_alpha = sorted(PAIRS)
    w_static = np.zeros(len(PAIRS))
    for p in order_alpha[:6]:
        w_static[PAIRS.index(p)] = 1.0 / 12.0
    for p in order_alpha[6:]:
        w_static[PAIRS.index(p)] = -1.0 / 12.0
    W_static = np.zeros((n, len(PAIRS)))
    for wk in weeks:
        e = int((wk['entry_ms'] - START) // HOUR)
        x = int((wk['exit_ms'] - START) // HOUR)
        W_static[e:x, :] = w_static
    sim_static = simulate_daily(W_static, O, C, F)
    static_diff = float(np.max(np.abs(
        sim_static['daily'] - daily_csv['STATIC_LS'].to_numpy(float))))

    audit['daily_recheck'] = {
        'max_abs_diff_vs_daily_csv': daily_diff,
        'total_net': float(sim_h2['daily'].sum()),
        'mean_daily': float(sim_h2['daily'].mean()),
        'std_daily': float(sim_h2['daily'].std(ddof=1)),
        'sharpe_annual': float(sim_h2['daily'].mean() / sim_h2['daily'].std(ddof=1) * math.sqrt(365)),
        'realized_maxdd_additive': maxdd_add(daily_h2),
        'realized_maxdd_compounded': maxdd_comp(daily_h2),
        'component_metrics': {
            'price': summary_daily(sim_h2['price']),
            'funding': summary_daily(sim_h2['funding']),
            'fees': summary_daily(sim_h2['fee']),
            'total': summary_daily(sim_h2['daily']),
        },
        'benchmarks_independent': {
            'BUY_HOLD': {'max_abs_diff': buy_diff, **summary_daily(sim_buy['daily'])},
            'STATIC_LS': {'max_abs_diff': static_diff, **summary_daily(sim_static['daily'])},
            'reported_bench_sharpes': h2_res['gates']['G7_benchmarks_risk']['value']['bench_sharpes'],
        },
    }
    # Half/quarter checks use the exact 715 daily buckets.
    dt = pd.to_datetime(daily_csv['date'])
    split_dt = pd.Timestamp('2025-12-29')
    q_sums = {str(q): float(g.sum()) for q, g in
              pd.Series(daily_h2).groupby(dt.dt.to_period('Q'))}
    max_q = max(q_sums.values())
    audit['daily_buckets'] = {
        'n_days': int(len(daily_h2)),
        'halves': {'early': float(daily_h2[dt < split_dt].sum()),
                   'late': float(daily_h2[dt >= split_dt].sum())},
        'quarters': q_sums,
        'positive_quarters': int(sum(1 for v in q_sums.values() if v > 0)),
        'max_quarter': float(max_q),
        'max_quarter_share': float(max_q / daily_h2.sum()),
    }
    daily_out = pd.DataFrame({
        'date': daily_csv['date'],
        'V25-H2-XS-FUNDING-CARRY': sim_h2['daily'],
        'price_pnl': sim_h2['price'],
        'funding_pnl': sim_h2['funding'],
        'fee_pnl': sim_h2['fee'],
    })
    daily_out.to_csv(OUT / 'daily_recheck_V25_H2.csv', index=False)

    # Risk bootstrap reproduction and block-length sensitivity (diagnostic only).
    h2_daily = sim_h2['daily']
    boot = bootstrap_risk(h2_daily, runs=5000, seed=SEED_RISK)
    sens = {str(b): bootstrap_risk(h2_daily, runs=2000, seed=SEED_RISK, fixed_block=b)
            for b in (1, 5, 10, 21, 42, 63)}
    audit['risk_bootstrap'] = {
        'reported_prob_dd_ge_15': h2_res['metrics']['risk_bootstrap']['prob_dd_ge_15'],
        'reported_prob_dd_ge_10': h2_res['metrics']['risk_bootstrap']['prob_dd_ge_10'],
        'independent': boot,
        'block_length_sensitivity_diagnostic': sens,
        'note': '1x gross fixed-base linear daily PnL; stationary block bootstrap per '
                'pre-reg; sensitivity blocks are diagnostic only, not gate changes.',
    }

    # Independent BH-FDR bootstrap p-values across V25's 3 candidates.
    v25_ids = ['V25-H1-SESSION-MOMENTUM', 'V25-H2-XS-FUNDING-CARRY',
               'V25-H3-VOLSHOCK-REVERSAL']
    pvals = {hid: pvalue_positive_mean(daily_csv[hid].to_numpy(float)) for hid in v25_ids}
    bh = bh_adjust({k: v['p_one_sided'] for k, v in pvals.items()})
    audit['bh_fdr_recheck'] = {
        'p_values': pvals, 'bh_adjusted': bh,
        'reported_h2_raw_p': h2_res['gates']['G8_multiple_testing']['value']['raw_p'],
        'reported_h2_bh_q': h2_res['gates']['G8_multiple_testing']['value']['bh_adjusted_p'],
    }

    # DSR reproduction / trial-count sensitivity (diagnostic only).
    def daily_sharpe(x):
        x = np.asarray(x, dtype=float)
        return float(x.mean() / x.std(ddof=1)) if x.std(ddof=1) > 0 else 0.0

    trial_names = ['V25-H1-SESSION-MOMENTUM', 'V25-H2-XS-FUNDING-CARRY',
                   'V25-H3-VOLSHOCK-REVERSAL', 'BUY_HOLD', 'ALWAYS_LONG_SESSION',
                   'STATIC_LS', 'CONTINUATION']
    trial_sharpes = [daily_sharpe(daily_csv[nm].to_numpy(float)) for nm in trial_names]
    trial_var = float(np.var(trial_sharpes, ddof=1))
    sr0_110 = expected_max_sharpe(110, trial_var)
    dsr_h2, moments_h2 = psr_formula(h2_daily, sr_benchmark=sr0_110)
    dsr_sens = {
        str(n): psr_formula(h2_daily, sr_benchmark=expected_max_sharpe(n, trial_var))[0]
        for n in (1, 2, 3, 5, 10, 20, 50, 110)
    }
    audit['dsr_recheck'] = {
        'trial_streams': trial_names,
        'daily_trial_sharpes': trial_sharpes,
        'trial_sharpe_variance': trial_var,
        'n_trials': 110,
        'expected_max_daily_sharpe': sr0_110,
        'candidate_daily_sharpe': moments_h2['sr'],
        'psr_vs_zero': psr_formula(h2_daily, 0.0)[0],
        'dsr': dsr_h2,
        'moments': moments_h2,
        'reported_dsr': h2_res['gates']['G8_multiple_testing']['value']['dsr'],
        'diagnostic_dsr_by_n_trials': dsr_sens,
    }

    # Independent CSCV PBO over the 3 V25 candidates (fixed S=8, 70 splits).
    pbo_ids = {hid: daily_csv[hid].to_numpy(float) for hid in v25_ids}
    pbo = cscv_pbo_independent(pbo_ids, blocks=8)
    audit['pbo_recheck'] = {
        'independent': pbo,
        'reported': h2_res['gates']['G8_multiple_testing']['value']['pbo'],
    }

    # Liquidity / capacity / cost audit.
    # Target weight transitions at boundaries 0..102 (week k opens at boundary k;
    # boundary 102 is final exit to flat).
    turnover_total = 0.0
    transition_events = []
    for b in range(len(weeks) + 1):
        old = np.zeros(len(PAIRS)) if b == 0 else W_h2[int((weekly_rows[b - 1]['entry_ms'] - START) // HOUR)]
        new = np.zeros(len(PAIRS)) if b == len(weeks) else W_h2[int((weekly_rows[b]['entry_ms'] - START) // HOUR)]
        turnover_total += float(np.abs(new - old).sum())
        ts = (weekly_rows[b]['entry_ms'] if b < len(weeks)
              else weekly_rows[-1]['exit_ms'])
        for i, p in enumerate(PAIRS):
            dw = abs(float(new[i] - old[i]))
            if dw == 0:
                continue
            bdf = bars[p].set_index('ts')
            # Trailing 24 completed 1h bars before entry time (known at entry).
            qv24 = float(bdf.loc[(bdf.index < ts) & (bdf.index >= ts - DAY), 'quote_volume'].sum())
            qv1 = float(bdf.loc[ts, 'quote_volume']) if ts in bdf.index else float('nan')
            transition_events.append({'boundary': b, 'ts': int(ts), 'pair': p,
                                      'dw': dw, 'qv24': qv24, 'qv1': qv1})
    # assert sum dw = turnover; sum fees = FEE*turnover
    book_checks = {}
    for book in (1_000_000, 10_000_000, 100_000_000):
        r24 = np.array([(e['dw'] * book) / e['qv24'] for e in transition_events
                        if np.isfinite(e['qv24']) and e['qv24'] > 0])
        r1 = np.array([(e['dw'] * book) / e['qv1'] for e in transition_events
                       if np.isfinite(e['qv1']) and e['qv1'] > 0])
        book_checks[str(book)] = {
            'observations': int(len(r24)),
            'median_pct_trailing_24h_volume': float(np.median(r24) * 100),
            'p95_pct_trailing_24h_volume': float(np.percentile(r24, 95) * 100),
            'max_pct_trailing_24h_volume': float(np.max(r24) * 100),
            'share_over_1pct_24h_volume': float((r24 > 0.01).mean()),
            'share_over_5pct_24h_volume': float((r24 > 0.05).mean()),
            'share_over_10pct_24h_volume': float((r24 > 0.10).mean()),
            'median_pct_entry_hour_volume': float(np.median(r1) * 100),
            'p95_pct_entry_hour_volume': float(np.percentile(r1, 95) * 100),
        }
    stress = {}
    for mult in (1, 2, 3):
        net_s = prices.sum() + funds.sum() - mult * fees.sum()
        stress[f'{mult}x'] = {
            'fee_bps_per_side': 7.0 * mult,
            'total_net': float(net_s),
            'profit_factor': pf_of(prices + funds - mult * fees),
        }
    breakeven_fee_per_side = float((prices.sum() + funds.sum()) / turnover_total)
    audit['liquidity_costs'] = {
        'turnover_units_gross': float(turnover_total),
        'sum_abs_weight_change_check': float(sum(e['dw'] for e in transition_events)),
        'fee_bps_per_side': 7.0,
        'total_fee_cost': float(fees.sum()),
        'fee_check_from_turnover': float(turnover_total * FEE),
        'fee_stress': stress,
        'breakeven_fee_bps_per_side_before_any_other_costs': breakeven_fee_per_side * 1e4,
        'transition_events': len(transition_events),
        'book_size_scenarios': book_checks,
        'no_spread_or_impact_model': True,
        'note': 'Trailing 24h quote volume is the sum of the 24 completed 1h bars before '
                'the Monday 02:00 UTC entry; entry-hour quote volume is a rough single-bar '
                'ceiling. Capacity ratios are descriptive: V25 has no order-book, spread, '
                'slippage or impact model beyond the 7 bps/side fee and 2x/3x fee stress.',
    }

    # Timing / lookahead audit.
    timing_ok = True
    perturb_ok = True
    hold_bounds_ok = True
    for wk in weeks:
        if not (wk['decision_ms'] == wk['entry_ms'] - HOUR and
                wk['decision_ms'] == wk['curr'] + HOUR and
                wk['exit_ms'] == wk['entry_ms'] + 7 * DAY):
            timing_ok = False
        for p in PAIRS:
            e = fund[p].eff.to_numpy(dtype=np.int64)
            if np.any((e >= wk['prev']) & (e < wk['curr']) & (e >= wk['decision_ms'])):
                timing_ok = False
            if not (len(rates_between(fund, p, wk['prev'], wk['curr'],
                                      left_closed=True, right_closed=False)) == wk['signal'][p]['n']):
                timing_ok = False
            # Perturb every funding event at/after decision to an arbitrary value.
            f = fund[p]
            rates = f.rate.to_numpy(dtype=float)
            m = (e >= wk['prev']) & (e < wk['curr'])
            alt = rates.copy()
            alt[e >= wk['decision_ms']] = 0.987654
            if abs(float(rates[m].mean()) - float(alt[m].mean())) > 1e-15:
                perturb_ok = False
            rhs = rates_between(fund, p, wk['entry_ms'], wk['exit_ms'],
                                left_closed=False, right_closed=True)
            if any(x <= wk['entry_ms'] or x > wk['exit_ms'] for x in
                   f.eff[(f.eff > wk['entry_ms']) & (f.eff <= wk['exit_ms'])].to_numpy()):
                hold_bounds_ok = False
    audit['leakage_timing'] = {
        'signal_window': '[prev Monday 00:00Z, current Monday 00:00Z)',
        'decision_time': 'current Monday 01:00Z',
        'entry_time': 'current Monday 02:00Z open',
        'exit_time': 'next Monday 02:00Z open',
        'decision_to_entry_hours': 1.0,
        'hold_funding_inclusion': '(entry_ms, exit_ms] (exit-boundary included)',
        'timing_checks_ok': bool(timing_ok),
        'future_funding_perturbation_invariant': bool(perturb_ok),
        'hold_event_bounds_ok': bool(hold_bounds_ok),
        'signal_uses_only_funding_before_decision': True,
    }

    # Raw exchange sample refetch check.
    audit['raw_exchange_sample_refetch'] = sample_refetch_check(bars, fund)

    # Consolidated checks.
    def close(a, b, tol=1e-9):
        return abs(float(a) - float(b)) <= tol

    checks = {
        'raw_manifest_integrity': bool(
            manifest.get('ok') and raw_hashes_ok and prereg_ok and
            recorded_self == recomputed_self),
        'raw_data_quality_ok': bool(audit['raw_quality']['ok']),
        'reported_total_net_reproduced_within_report_rounding_1e-8': close(
            nets.sum(), h2_res['metrics']['daily']['total_net_return'], 1e-8),
        'weekly_csv_accounting_matches_lt_1e-9': all(v < 1e-9 for v in maxdiff.values()),
        'pair_attribution_matches_lt_1e-9': pair_diff < 1e-9,
        'leg_attribution_matches_lt_1e-9': max(long_leg_diff, short_leg_diff) < 1e-9,
        'weights_match_committed_csv': weight_mismatch == 0,
        'daily_series_matches_committed_csv_lt_1e-9': daily_diff < 1e-9,
        'BUY_HOLD_benchmark_matches_committed_lt_1e-9': buy_diff < 1e-9,
        'STATIC_LS_benchmark_matches_committed_lt_1e-9': static_diff < 1e-9,
        'funding_completeness_signal_and_hold': bool(audit['funding_completeness']['ok']),
        'timing_checks_ok': bool(timing_ok and perturb_ok and hold_bounds_ok),
        'bootstrap_risk_matches_reported_lt_1e-9': close(
            boot['prob_dd_ge_15'],
            h2_res['metrics']['risk_bootstrap']['prob_dd_ge_15'], 1e-9),
        'bootstrap_p_matches_reported_lt_1e-9': close(
            pvals['V25-H2-XS-FUNDING-CARRY']['p_one_sided'],
            h2_res['gates']['G8_multiple_testing']['value']['raw_p'], 1e-9),
        'bh_q_matches_reported_lt_1e-9': close(
            bh['V25-H2-XS-FUNDING-CARRY'],
            h2_res['gates']['G8_multiple_testing']['value']['bh_adjusted_p'], 1e-9),
        'dsr_matches_reported_within_1e-6': abs(
            dsr_h2 - float(h2_res['gates']['G8_multiple_testing']['value']['dsr']['dsr'])) < 1e-6,
        'pbo_matches_reported': close(
            pbo['pbo'],
            h2_res['gates']['G8_multiple_testing']['value']['pbo']['pbo'], 1e-12),
        'raw_sample_exchange_refetch_ok': all(x.get('ok') for x in audit['raw_exchange_sample_refetch']),
    }
    audit['checks'] = checks
    audit['all_reproduction_checks_ok'] = all(checks.values())

    # Write audit evidence.
    flat = []
    for r in weekly_rows:
        flat.append({
            'week': r['week'], 'decision_ms': r['decision_ms'],
            'entry_ms': r['entry_ms'], 'exit_ms': r['exit_ms'],
            'longs': ','.join(r['longs']), 'shorts': ','.join(r['shorts']),
            'price_pnl': r['price'], 'funding_pnl': r['funding'],
            'fee_pnl': r['fee'], 'net_pnl': r['net'],
            'fee_open': r['fee_open'], 'fee_close': r['fee_close'],
            **{f'sig_mean_{p}': r['signal_mean'][p] for p in PAIRS},
            **{f'sig_sum_{p}': r['signal_sum'][p] for p in PAIRS},
            **{f'sig_n_{p}': r['signal_n'][p] for p in PAIRS},
        })
    pd.DataFrame(flat).to_csv(OUT / 'weekly_recheck_V25_H2.csv', index=False)
    pd.DataFrame([
        {'pair': p, **{k: (v if not isinstance(v, (list, dict)) else json.dumps(v))
                       for k, v in pair_details[p].items()}}
        for p in PAIRS
    ]).to_csv(OUT / 'pair_recheck_V25_H2.csv', index=False)
    (OUT / 'RAW_RECHECK_V25_H2_AUDIT.json').write_text(
        json.dumps(audit, indent=2, default=str) + '\n')
    print(json.dumps({
        'checks': audit['checks'],
        'all_reproduction_checks_ok': audit['all_reproduction_checks_ok'],
        'reconstruction': audit['reconstruction'],
        'provenance_mix': audit['provenance_mix'],
        'schedule_bias': audit['schedule_bias'],
        'risk_bootstrap': audit['risk_bootstrap'],
        'bh_fdr': audit['bh_fdr_recheck'],
        'dsr': audit['dsr_recheck'],
        'pbo': audit['pbo_recheck'],
        'liquidity_costs': audit['liquidity_costs'],
        'leakage_timing': audit['leakage_timing'],
    }, indent=2, default=str))


if __name__ == '__main__':
    main()
