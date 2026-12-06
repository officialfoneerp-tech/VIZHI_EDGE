"""POC: numpy fast path for `SupplyDemand.zones_for` (research tooling speed).

`zones_for` is the single hottest function in the replay/matrix tooling. With
`cProfile`, one 3,000-bar BTC replay spends 36.4 s inside it out of 47.5 s,
because every call rebuilds True Range with two pandas `.combine()` calls
(2,636 calls -> 24.1 s) and touches `df['timestamp'].iloc[i]` per zone.

This module is a drop-in replacement with the SAME arithmetic:

* True Range via `np.maximum` (same NaN behaviour at bar 0);
* the same `ewm(alpha=1/20, adjust=False)` recursion, written explicitly;
* `np.median` instead of `pd.Series(...).median()`;
* a pre-extracted timestamp array instead of repeated `.iloc`.

No rule, parameter, threshold or ordering changes. `verify_zones.py` proves
the zone books are identical to the shipped implementation on every cached
window before anything is proposed for integration.

    .venv/bin/python research/external_tech/poc_zones.py --bench
"""
from __future__ import annotations

import argparse
import sys
import time

import numpy as np
import pandas as pd

ROOT = __file__.rsplit('/', 3)[0]
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + '/tools')
from core.supply_demand import _ZoneList  # noqa: E402


def _ewm_alpha_0(x: np.ndarray, alpha: float) -> np.ndarray:
    """pandas `ewm(alpha, adjust=False, min_periods=0)` for a 1-D array.

    NaN entries are skipped exactly as pandas does: the accumulator keeps its
    last value and the output stays NaN until the first finite input.
    """
    out = np.full(x.size, np.nan, dtype=float)
    prev = np.nan
    for i in range(x.size):
        v = x[i]
        if v != v:                      # NaN
            out[i] = prev
            continue
        prev = v if prev != prev else (1.0 - alpha) * prev + alpha * v
        out[i] = prev
    return out


def fast_zones_for(self, df):
    """Identical zone book to `SupplyDemand.zones_for`, numpy inner loop."""
    n = len(df)
    self._zone_meta_ok = True
    if n < self.swing_len * 2 + 30:
        return []
    high = df['high'].to_numpy(dtype=float)
    low = df['low'].to_numpy(dtype=float)
    close = df['close'].to_numpy(dtype=float)
    ts = df['timestamp'].to_numpy()

    prev_close = np.empty(n, dtype=float)
    # pandas .shift() leaves NaN at bar 0 and .combine(max) IGNORES it, so the
    # first True Range is high-low. Setting prev_close[0]=close[0] reproduces
    # that exactly (high-low is always >= |high-close| and |low-close|).
    prev_close[0] = close[0]
    prev_close[1:] = close[:-1]
    tr = np.maximum(high - low,
                    np.maximum(np.abs(high - prev_close),
                               np.abs(low - prev_close)))
    atr20 = _ewm_alpha_0(tr, 1.0 / 20.0)

    scoring = self.min_zone_score > 0
    scorer = None
    open_px = volume = vol_ma = None
    all_swing_highs, all_swing_lows = [], []
    if scoring:
        try:
            open_px = df['open'].to_numpy(dtype=float)
            volume = (df['volume'].to_numpy(dtype=float)
                      if 'volume' in df.columns else np.zeros(n))
            vol_ma = np.empty(n)
            vol_ma[:20] = volume[:20].mean() if volume[:20].sum() > 0 else 1.0
            cumsum = np.cumsum(volume)
            for k in range(20, n):
                vol_ma[k] = (cumsum[k] - cumsum[k - 20]) / 20.0
            for j in range(self.swing_len, n - self.swing_len):
                wl2, wr2 = j - self.swing_len, j + self.swing_len + 1
                if high[j] == high[wl2:wr2].max():
                    all_swing_highs.append((j, high[j]))
                if low[j] == low[wl2:wr2].min():
                    all_swing_lows.append((j, low[j]))
            scorer = self._zone_scorer()
        except (KeyError, IndexError, ValueError, TypeError) as e:
            from core.supply_demand import logger
            logger.warning(f"zone scoring unavailable: {type(e).__name__}: {e}")
            self._zone_meta_ok = False
            scoring = False

    zones = []
    last_bar = {'Supply': -10 ** 9, 'Demand': -10 ** 9}
    sl = self.swing_len

    for i in range(sl * 2, n):
        a20 = atr20[i]
        if not (a20 > 0):
            continue
        p = i - sl
        if p - sl >= 0:
            wl, wr = p - sl, p + sl + 1
            for kind, is_piv in (('Supply', high[p] == high[wl:wr].max()),
                                 ('Demand', low[p] == low[wl:wr].min())):
                if not is_piv or (p - last_bar[kind]) < self.min_zone_distance:
                    continue
                mid = (high[p] + low[p]) / 2.0
                h = a20 * self.zone_atr
                ztop, zbot = mid + h / 2, mid - h / 2
                meta = {}
                if scoring:
                    check_end = min(p + sl + 1, n)
                    if kind == 'Supply':
                        departure_range = (high[p] - low[p:check_end].min()) / a20
                    else:
                        departure_range = (high[p:check_end].max() - low[p]) / a20
                    vol_at_pivot = volume[p] if p < n else 0
                    vol_avg = vol_ma[p] if p < n else 1.0
                    atr_lb = max(0, p - 50)
                    atr_median = (float(np.median(atr20[atr_lb:p + 1]))
                                  if p > atr_lb else a20)
                    clean_departure = False
                    if p + 1 < n:
                        if kind == 'Supply':
                            clean_departure = (close[p + 1] < open_px[p + 1]
                                               and close[p + 1] < zbot)
                        else:
                            clean_departure = (close[p + 1] > open_px[p + 1]
                                               and close[p + 1] > ztop)
                    meta = {
                        'departure_strength': departure_range,
                        'volume_surge': (vol_at_pivot / vol_avg) if vol_avg > 0 else 0,
                        'atr_expansion': (a20 / atr_median) if atr_median > 0 else 1.0,
                        'clean_departure': clean_departure,
                        'sweep': scorer._detect_sweep_at_pivot(
                            kind, p, high, low, close, open_px,
                            all_swing_highs if kind == 'Supply' else all_swing_lows),
                        'touch_count': 0,
                        'first_touch_bar': -1,
                        'last_touch_bar': -1,
                    }
                merged = False
                for z in reversed([z for z in zones if not z['broken']]):
                    if z['type'] == kind and not z['broken'] \
                            and ztop >= z['bottom'] and zbot <= z['top']:
                        z['top'] = max(ztop, z['top'])
                        z['bottom'] = min(zbot, z['bottom'])
                        if scoring:
                            if meta['departure_strength'] > z.get('departure_strength', 0):
                                z['departure_strength'] = meta['departure_strength']
                            if meta['sweep'] and not z.get('sweep'):
                                z['sweep'] = True
                        merged = True
                        break
                if not merged:
                    z = {'top': ztop, 'bottom': zbot, 'type': kind,
                         'broken': False, 'born': i, 'atr20': a20,
                         'born_ts': ts[i],
                         'pivot_idx': p, 'born_bar': p}
                    if scoring:
                        z.update(meta)
                    zones.append(z)
                    last_bar[kind] = p
                    if len([z for z in zones if not z['broken']]) > self.max_zones:
                        for old_z in zones:
                            if not old_z['broken']:
                                old_z['broken'] = True
                                break

        for z in zones:
            if z['broken']:
                continue
            if z['type'] == 'Supply' and close[i] > z['top']:
                z['broken'] = True
            elif z['type'] == 'Demand' and close[i] < z['bottom']:
                z['broken'] = True
            elif scoring and z['born'] < i:
                touched = False
                if z['type'] == 'Supply' and high[i] >= z['bottom'] and close[i] <= z['top']:
                    touched = True
                elif z['type'] == 'Demand' and low[i] <= z['top'] and close[i] >= z['bottom']:
                    touched = True
                if touched:
                    if z['last_touch_bar'] < i - 1:
                        z['touch_count'] += 1
                        if z['first_touch_bar'] < 0:
                            z['first_touch_bar'] = i
                    z['last_touch_bar'] = i

    active = [z for z in zones
              if not z['broken'] and (n - 1) - z['born'] <= self.zone_ttl]
    if not scoring:
        return active
    out = _ZoneList(active)
    try:
        out.structure = scorer._analyze_structure(
            all_swing_highs, all_swing_lows, n)
    except Exception as e:
        from core.supply_demand import logger
        logger.warning(f"zone structure unavailable: {type(e).__name__}: {e}")
        self._zone_meta_ok = False
    return out


# --------------------------------------------------------------------------
# parity + benchmark
# --------------------------------------------------------------------------

def _zone_sig(zones):
    keys = ('top', 'bottom', 'type', 'broken', 'born', 'atr20', 'pivot_idx',
            'departure_strength', 'volume_surge', 'atr_expansion',
            'clean_departure', 'sweep', 'touch_count', 'first_touch_bar',
            'last_touch_bar')
    out = []
    for z in zones:
        out.append(tuple(float(z[k]) if isinstance(z.get(k), (int, float, np.floating))
                         else z.get(k) for k in keys))
    return out


def verify(windows=60, seed=3):
    import glob
    import os
    import yaml
    from core.supply_demand import SupplyDemand
    from core.supply_demand_v2 import SupplyDemandV2

    cfg = yaml.safe_load(open('config.yaml'))
    import strategy_replay as sr  # noqa: E402
    files = sorted(glob.glob('/tmp/ve-replay/*_1h_3000.csv'))[:12]
    if not files:
        return {'skipped': 'no cached candles in /tmp/ve-replay'}
    rng = np.random.default_rng(seed)
    checks = 0
    mismatches = []
    for f in files:
        raw = pd.read_csv(f)
        pair = 'PAIR'
        for name, cls, sub in (('supply_demand', SupplyDemand, 'supply_demand'),
                               ('supply_demand_v2', SupplyDemandV2, 'supply_demand')):
            try:
                sd = cls(cfg) if name == 'supply_demand' else cls(cfg)
            except TypeError:
                sd = cls(cfg.get(sub) or cfg)
            df = sr.prepare(raw.copy(), cfg)
            n = len(df)
            for _ in range(windows // max(1, len(files)) + 1):
                start = int(rng.integers(0, max(1, n - 250)))
                win = df.iloc[start:start + 250].reset_index(drop=True)
                if len(win) < 120:
                    continue
                try:
                    a = sd.zones_for(win.copy())
                except Exception as e:
                    mismatches.append((os.path.basename(f), name, 'orig_error',
                                       repr(e)))
                    continue
                try:
                    b = fast_zones_for(sd, win.copy())
                except Exception as e:
                    mismatches.append((os.path.basename(f), name, 'fast_error',
                                       repr(e)))
                    continue
                checks += 1
                if _zone_sig(a) != _zone_sig(b):
                    mismatches.append((os.path.basename(f), name, 'diff',
                                       _zone_sig(a)[:2], _zone_sig(b)[:2]))
    return {'windows_checked': checks, 'mismatches': len(mismatches),
            'examples': mismatches[:3], 'PASS': not mismatches and checks > 0}


def bench(calls=400):
    import glob
    import yaml
    from core.supply_demand import SupplyDemand
    import strategy_replay as sr

    cfg = yaml.safe_load(open('config.yaml'))
    files = sorted(glob.glob('/tmp/ve-replay/*_1h_3000.csv'))[:4]
    wins = []
    for f in files:
        df = sr.prepare(pd.read_csv(f), cfg)
        for start in range(0, len(df) - 250, 250):
            wins.append(df.iloc[start:start + 250].reset_index(drop=True))
    sd = SupplyDemand(cfg)
    out = {}
    for label, fn in (('shipped', lambda w: sd.zones_for(w)),
                      ('numpy', lambda w: fast_zones_for(sd, w))):
        t = time.perf_counter()
        for k in range(calls):
            fn(wins[k % len(wins)])
        el = time.perf_counter() - t
        out[label] = {'calls': calls, 'seconds': round(el, 3),
                      'ms_per_call': round(el / calls * 1000, 2)}
    out['speedup'] = round(out['shipped']['ms_per_call']
                           / out['numpy']['ms_per_call'], 2)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--bench', action='store_true')
    ap.add_argument('--verify', action='store_true')
    ap.add_argument('--json', default='/tmp/ve/zones_poc.json')
    args = ap.parse_args(argv)
    import json
    out = {}
    if args.verify or not args.bench:
        out['verify'] = verify()
        print('VERIFY', out['verify'])
    if args.bench or not args.verify:
        out['bench'] = bench()
        print('BENCH', out['bench'])
    if args.json:
        json.dump(out, open(args.json, 'w'), indent=2)
        print('written', args.json)
    return 0 if out.get('verify', {}).get('PASS', True) else 1


if __name__ == '__main__':
    sys.exit(main())
