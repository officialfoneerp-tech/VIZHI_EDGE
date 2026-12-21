#!/usr/bin/env python3
"""P23-REGIME replay / stream extraction (post-pre-registration).

Produces every analysed existing-strategy trade stream with:
- full-history frozen C2 baseline / funding_tailwind / funding_short_only
  replay on the verified 20-pair 2019-2026 panel (with parity gate);
- full-history frozen V19 VOL_EXPANSION_4H + funding tailwind gate-first
  replay (plus unfiltered description) with parity gate;
- existing committed Adaptive, legacy S&D and actual-instrument Gold/Oil
  streams; live forward mainnet paper trades (read-only snapshot);
- staging ops-only records kept separate (D-V22-03, not strategy evidence).

No strategy/config/risk/paper state is modified; raw inputs and /tmp caches
stay out of git; evidence files are written under evidence/p23/.
"""
from __future__ import annotations

import gzip
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, '/home/ubuntu/edge-research-v4')
sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')

from tools import p23_common as pc  # noqa: E402
from tools import c2_variants as c2v  # noqa: E402
from tools import v19_vol_funding as v19  # noqa: E402
from tools import v18_mechanisms as vm  # noqa: E402

EVID = pc.EVID
TRADES_DIR = EVID / 'trades'
trades_dir = TRADES_DIR
trades_dir.mkdir(parents=True, exist_ok=True)


def _write_stream(name, rows, meta):
    rows = sorted(rows, key=lambda r: (r['entry_ms'], r['pair'], r['stream']))
    if not rows:
        meta = {**meta, 'n': 0, 'summary': {}}
        (TRADES_DIR / f'trades_{name}.json').write_text(json.dumps(meta, indent=2, default=str) + '\n')
        return
    df = pd.DataFrame(rows)
    path = TRADES_DIR / f'trades_{name}.csv.gz'
    df.to_csv(path, index=False, compression='gzip')
    summary = {
        'n': int(len(rows)),
        'side_counts': dict(Counter(r['side'] for r in rows)),
        'by_pair': dict(Counter(r['pair'] for r in rows)),
        'by_year': {str(k): v for k, v in sorted(Counter(r['year'] for r in rows).items())},
        'by_reason': dict(Counter(str(r.get('reason')) for r in rows)),
        'stats_all': pc.stats_summary([r['r'] for r in rows]),
        'stats_long': pc.stats_summary([r['r'] for r in rows if r['side'] == 'LONG']),
        'stats_short': pc.stats_summary([r['r'] for r in rows if r['side'] == 'SHORT']),
    }
    meta = {**meta, 'n': int(len(rows)), 'summary': summary,
            'file': str(path.relative_to(ROOT)), 'columns': list(df.columns)}
    (TRADES_DIR / f'trades_{name}.json').write_text(json.dumps(meta, indent=2, default=str) + '\n')
    print(f'stream {name}: n={len(rows)} sides={summary["side_counts"]} '
          f'exp={summary["stats_all"].get("expectancy_r")}', flush=True)
    return meta


def _parity(committed, ours, key_fields=('pair', 'side', 'entry_dt', 'exit_available_dt', 'reason')):
    ck = {}
    for t in committed:
        k = tuple(str(t.get(f)) for f in key_fields)
        ck[k] = t
    ok = {}
    for t in ours:
        k = tuple(str(t.get(f)) for f in key_fields)
        ok[k] = t
    missing = sorted(set(ck) - set(ok))
    extra = sorted(set(ok) - set(ck))
    diffs = []
    for k in sorted(set(ck) & set(ok)):
        a, b = ck[k], ok[k]
        for f in ('entry', 'exit', 'risk0', 'r'):
            if f not in a or f not in b:
                continue
            d = abs(float(a[f]) - float(b[f]))
            if d > 1e-8:
                diffs.append({'key': list(k), 'field': f, 'diff': d,
                              'committed': a[f], 'ours': b[f]})
    return {'committed_n': len(committed), 'ours_n': len(ours),
            'matched': len(set(ck) & set(ok)), 'missing_in_ours': len(missing),
            'extra_in_ours': len(extra), 'value_diffs': len(diffs),
            'max_abs_diff': max((x['diff'] for x in diffs), default=0.0),
            'examples_missing': [list(x) for x in missing[:10]],
            'examples_extra': [list(x) for x in extra[:10]],
            'examples_diffs': diffs[:10],
            'ok': len(missing) == 0 and len(extra) == 0 and len(diffs) == 0}


def _last_rate(funding, ms):
    # funding sorted ascending; find last <= ms
    ts = [x[0] for x in funding]
    i = int(np.searchsorted(ts, int(ms), side='right')) - 1
    return float(funding[i][1]) if i >= 0 else None


def _c2_attach(t, d, funding):
    entry_ms = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
    sig_ts = entry_ms - pc.TF4_MS
    idx = d.index[d['ts'].astype('int64') == sig_ts]
    if len(idx):
        row = d.iloc[int(idx[0])]
        t['signal_bar_ts'] = int(sig_ts)
        t['signal_close'] = float(row['c'])
        t['signal_atr'] = None if pd.isna(row['atr']) else round(float(row['atr']), 6)
        t['signal_adx'] = None if pd.isna(row['adx']) else round(float(row['adx']), 4)
        t['signal_rsi'] = None if pd.isna(row['rsi']) else round(float(row['rsi']), 4)
        t['signal_vol_ratio'] = None if pd.isna(row['vol_ratio']) else round(float(row['vol_ratio']), 4)
    rate = _last_rate(funding, entry_ms)
    t['funding_rate_entry'] = rate
    if rate is not None:
        sgn = 1 if t['side'] == 'LONG' else -1
        t['carry_entry'] = round(-sgn * rate, 8)
    return t


def run_c2(parity=True):
    print('== C2 ==', flush=True)
    committed_all = json.loads((ROOT / 'research/external_tech/evidence/strategy/c2_variants.json').read_text())
    committed_short = json.loads((ROOT / 'research/external_tech/evidence/strategy/c2_short_only.json').read_text())
    variants = {
        'c2_baseline': 'baseline',
        'c2_funding_tailwind': 'funding_tailwind',
        'c2_funding_short_only': 'funding_short_only',
    }
    states = {}
    for pair in pc.PAIRS:
        raw, d, funding = pc.c2_state(pair)
        states[pair] = (raw, d, funding)
        print(f'  c2 state {pair}: {len(d)} 4h bars', flush=True)
    parity_out = {}
    if parity:
        # 1) loop parity on the exact V4 source states used by c2_variants
        #    (proves committed harness equivalence independent of panel build)
        try:
            from tools.research_v4 import regime_framework as rf
            for pair in pc.PAIRS[:8]:
                st = rf._state(pair)
                for vname, vkey in (('baseline', 'baseline'),
                                    ('funding_tailwind', 'funding_tailwind')):
                    ours = c2v.simulate_pair_variant(pair, variant=vkey, state=st)
                    for x in ours:
                        x['pair'] = pair
                    committed = committed_all['variants'][vname]['trades']
                    committed = [x for x in committed if x.get('pair') == pair]
                    parity_out[f'loop_v4_{vname}_{pair}'] = _parity(
                        committed, ours, key_fields=('pair', 'side', 'entry_dt', 'exit_available_dt', 'reason'))
                # short-only committed loop parity
                ours = c2v.simulate_pair_variant(pair, variant='funding_short_only', state=st)
                for x in ours:
                    x['pair'] = pair
                committed = committed_short['variants']['funding_short_only']['trades']
                committed = [x for x in committed if x.get('pair') == pair]
                parity_out[f'loop_v4_funding_short_only_{pair}'] = _parity(
                    committed, ours, key_fields=('pair', 'side', 'entry_dt', 'exit_available_dt', 'reason'))
                # shipped frozen simulator baseline parity
                shipped = rf.simulate_pair(pair, 'trend_pullback')
                for x in shipped:
                    x['pair'] = pair
                committed = committed_all['variants']['baseline']['trades']
                committed = [x for x in committed if x.get('pair') == pair]
                parity_out[f'shipped_simulator_{pair}'] = _parity(
                    committed, shipped, key_fields=('pair', 'side', 'entry_dt', 'exit_available_dt', 'reason'))
        except Exception as exc:                    # noqa: BLE001
            parity_out['loop_v4_error'] = f'{type(exc).__name__}: {exc}'
        # 2) unified full-history vs committed overlapping trades (8 core)
        for stream, vname in (('c2_baseline', 'baseline'),
                              ('c2_funding_tailwind', 'funding_tailwind')):
            ours_ov = []
            for pair in pc.PAIRS[:8]:
                raw, d, funding = states[pair]
                for x in c2v.simulate_pair_variant(pair, variant=variants[stream], state=states[pair]):
                    x['pair'] = pair
                    ours_ov.append(x)
            # committed trades have 2024-10.. and 2026-12; compare entries in
            # our verified window; our replay covers 2019..2026-12-14.
            committed = committed_all['variants'][{'c2_baseline': 'baseline',
                                                   'c2_funding_tailwind': 'funding_tailwind'}[stream]]['trades']
            parity_out[f'unified_{stream}'] = _parity(
                committed, ours_ov, key_fields=('pair', 'side', 'entry_dt', 'exit_available_dt', 'reason'))
        # short_only
        ours_ov = []
        for pair in pc.PAIRS[:8]:
            for x in c2v.simulate_pair_variant(pair, variant='funding_short_only', state=states[pair]):
                x['pair'] = pair; ours_ov.append(x)
        parity_out['unified_c2_funding_short_only'] = _parity(
            committed_short['variants']['funding_short_only']['trades'], ours_ov,
            key_fields=('pair', 'side', 'entry_dt', 'exit_available_dt', 'reason'))
        (EVID / 'parity_c2.json').write_text(json.dumps(parity_out, indent=2, default=str) + '\n')
        print('  C2 parity:', {k: (v.get('ok') if isinstance(v, dict) else v) for k, v in parity_out.items()}, flush=True)

    full = {k: [] for k in variants}
    for pair in pc.PAIRS:
        raw, d, funding = states[pair]
        for stream, vkey in variants.items():
            rows = c2v.simulate_pair_variant(pair, variant=vkey, threshold=0.00005, state=states[pair])
            for x in rows:
                x['pair'] = pair
                x = _c2_attach(x, d, funding)
                if 'exit_available_dt' not in x:
                    x['exit_available_dt'] = x['dt']
                x['trade_id'] = f"{stream}:{pair}:{x['entry_dt']}:{x['side']}"
                x['book'] = 'research_c2_full_history'
                full[stream].append(pc.enrich_trade(x, stream))
    for stream, rows in full.items():
        _write_stream(stream, rows, {
            'generated_utc': datetime.now(timezone.utc).isoformat(),
            'stream': stream, 'strategy': 'C2 trend_pullback frozen',
            'variant': variants[stream],
            'data': 'unified 20-pair Binance USD-M 1h->4h 2019-09..2026-12',
            'costs': '7 bps/side + settled funding; next 4h open; 1.5 ATR stop; 3R target; 30-bar cap; stop-first',
            'parity': parity_out.get(f'unified_{stream}') if parity else None,
            'read_only': True,
        })
    return full, parity_out


def _vol_enrich(t, d, funding):
    entry_ms = int(t.get('entry_ms') or pd.Timestamp(t['entry_dt']).timestamp() * 1000)
    sig_ts = entry_ms - pc.TF4_MS
    idx = d.index[d['ts'].astype('int64') == sig_ts]
    if len(idx):
        row = d.iloc[int(idx[0])]
        t['signal_bar_ts'] = int(sig_ts)
        t['signal_close'] = float(row['close'])
        t['signal_atr'] = None if pd.isna(row['atr']) else round(float(row['atr']), 6)
        t['signal_adx'] = None if pd.isna(row['adx']) else round(float(row['adx']), 4)
        t['signal_vol_ratio'] = None if pd.isna(d['atr_pct_rank'].iloc[int(idx[0])]) else round(float(d['atr_pct_rank'].iloc[int(idx[0])]), 4) if 'atr_pct_rank' in d else None
    if 'funding_rate_entry' not in t or t.get('funding_rate_entry') is None:
        rate = _last_rate(funding, entry_ms)
        t['funding_rate_entry'] = rate
        if rate is not None:
            sgn = 1 if t['side'] == 'LONG' else -1
            t['carry_entry'] = round(-sgn * rate, 8)
    if 'exit_available_dt' not in t:
        t['exit_available_dt'] = t.get('exit_dt') or t.get('dt')
    if t.get('cost_r') is None and t.get('fee_r') is not None:
        t['cost_r'] = t.get('fee_r')
    return t


def run_vol(parity=True):
    print('== VOL ==', flush=True)
    states = {}
    for pair in pc.PAIRS:
        raw = pc.load_1h(pair)
        d = vm.prepare(raw)
        funding = vm.load_funding(pair) if hasattr(vm, 'load_funding') else pc.load_funding(pair)
        # high-level: use unified funding rows; for full history
        funding = pc.load_funding(pair)
        states[pair] = (d, funding)
        print(f'  vol state {pair}: {len(d)} 4h bars', flush=True)
    parity_out = {}
    if parity:
        # Exact parity on the recent 730-day cache source used by committed
        # V19 evidence: rebuild d from /tmp/ve-qual raw via vm.prepare and
        # funding from /tmp/ve-qual, then compare to committed gate-first trades.
        committed = json.loads((ROOT / 'research/external_tech/evidence/v19/vol_funding_gate_first.json').read_text())
        ours_recent = []
        for pair in pc.PAIRS:
            tag = pc.tag(pair)
            raw = pd.read_csv(Path('/tmp/ve-qual/binance') / f'{tag}_1h_17520.csv')
            raw = raw.rename(columns={c: c.lower() for c in raw.columns})
            d = vm.prepare(raw)
            fdf = pd.read_csv(Path('/tmp/ve-qual/funding') / f'binance_{tag}.csv').sort_values('ts')
            funding = {'rows': sorted((int(r.ts), float(r.rate)) for r in fdf.itertuples())}
            rows = v19.replay_pair_gate_first(pair, d, funding, threshold=0.00005)
            for x in rows:
                x['pair'] = pair
                x['stream'] = 'vol_funding_tailwind'
            ours_recent.extend(rows)
        def k(x):
            return (x['pair'], str(x['side']), int(x['entry_ms']), int(x['exit_ms']), str(x['reason']))
        cm = {k(x): x for x in committed['trades']}
        om = {k(x): x for x in ours_recent}
        diffs = []
        for key in set(cm) & set(om):
            for field in ('entry', 'exit', 'risk0', 'r', 'r_gross', 'funding_r'):
                dd = abs(float(cm[key][field]) - float(om[key][field]))
                if dd > 1e-8:
                    diffs.append({'key': list(key), 'field': field, 'diff': dd})
        parity_out = {'committed_n': len(cm), 'ours_n': len(om),
                      'matched': len(set(cm) & set(om)),
                      'missing_in_ours': len(set(cm) - set(om)),
                      'extra_in_ours': len(set(om) - set(cm)),
                      'value_diffs': len(diffs),
                      'max_abs_diff': max((x['diff'] for x in diffs), default=0.0),
                      'examples_diffs': diffs[:10],
                      'ok': set(cm) == set(om) and not diffs}
        (EVID / 'parity_vol.json').write_text(json.dumps(parity_out, indent=2, default=str) + '\n')
        print('  VOL parity:', parity_out['ok'], parity_out['matched'], parity_out['committed_n'], flush=True)

    out = {'vol_funding_tailwind': [], 'vol_unfiltered': []}
    for pair in pc.PAIRS:
        d, funding = states[pair]
        for name, thr in (('vol_funding_tailwind', 0.00005),
                          ('vol_unfiltered', None)):
            rows = v19.replay_pair_gate_first(pair, d, funding, threshold=thr)
            for x in rows:
                x['pair'] = pair
                x = _vol_enrich(x, d, funding)
                x['trade_id'] = f"{name}:{pair}:{x['entry_dt']}:{x['side']}"
                x['book'] = 'research_vol_full_history'
                out[name].append(pc.enrich_trade(x, name))
    for name, rows in out.items():
        _write_stream(name, rows, {
            'generated_utc': datetime.now(timezone.utc).isoformat(),
            'stream': name, 'strategy': 'VOL_EXPANSION_4H frozen V19 gate-first'
            if name == 'vol_funding_tailwind' else 'VOL_EXPANSION_4H unfiltered description',
            'data': 'unified 20-pair Binance USD-M 1h->4h 2019-09..2026-12',
            'costs': '7 bps/side + settled funding; next 4h open; 1.5 ATR stop; 3R target; 20-bar cap; stop-first',
            'parity': parity_out if name == 'vol_funding_tailwind' else None,
            'read_only': True,
        })
    return out, parity_out


def run_adaptive():
    print('== Adaptive committed stream ==', flush=True)
    p = Path('/home/ubuntu/edge-research-v4/docs/research_v4/evidence/binance_adaptive_nextopen.json')
    doc = json.loads(p.read_text())
    rows = []
    excluded = []
    for pair, obj in (doc.get('results') or {}).get('adaptive', {}).items():
        for t in obj.get('trades') or []:
            if t.get('funding_complete') is False:
                excluded.append(t)
                continue
            side = str(t.get('side')).upper()
            if side not in ('LONG', 'SHORT'):
                side = 'LONG' if t.get('side') in (1, '1', 1.0) else 'SHORT'
            x = {'pair': t.get('pair', pair), 'side': side,
                 'entry': float(t['entry']), 'exit': float(t['exit']),
                 'risk0': float(t['risk0']), 'r': float(t['r']),
                 'r_gross': t.get('r_gross'), 'cost_r': t.get('cost_r'),
                 'funding_r': t.get('funding_r'), 'reason': t.get('reason'),
                 'bars': t.get('bars'), 'regime': t.get('regime'),
                 'entry_dt': t['entry_dt'],
                 'exit_available_dt': t.get('exit_available_dt', t.get('dt')),
                 'source_mfe_r': t.get('mfe_r'), 'source_mae_r': t.get('mae_r'),
                 'source_captured_frac': t.get('captured_frac'),
                 'funding_rate_entry': None, 'carry_entry': None,
                 'book': 'committed_binance_adaptive_nextopen'}
            x['trade_id'] = f"adaptive_committed:{x['pair']}:{x['entry_dt']}:{x['side']}"
            e = pc.enrich_trade(x, 'adaptive_committed')
            rows.append(e)
    meta = {'generated_utc': datetime.now(timezone.utc).isoformat(),
            'stream': 'adaptive_committed',
            'source': str(p), 'source_generated': doc.get('generated'),
            'source_pairs': doc.get('pairs'), 'source_complete': doc.get('complete'),
            'bars_per_pair': doc.get('bars'),
            'excluded_incomplete_funding': len(excluded),
            'note': 'existing committed frozen AdaptiveStrategy Binance next-open 8-pair stream; no new replay',
            'read_only': True}
    _write_stream('adaptive_committed', rows, meta)
    return rows


def run_sd():
    print('== Legacy Supply & Demand committed streams ==', flush=True)
    p = Path('/home/ubuntu/edge-research-v4/docs/research_v4/evidence/binance_sd_12k_nextopen.json')
    doc = json.loads(p.read_text())
    out = {}
    for sname, bypair in (doc.get('results') or {}).items():
        rows = []
        for pair, obj in bypair.items():
            for t in obj.get('trades') or []:
                if t.get('funding_complete') is False:
                    continue
                side = str(t.get('side')).upper()
                if side not in ('LONG', 'SHORT'):
                    side = 'LONG' if t.get('side') in (1, '1', 1.0) else 'SHORT'
                x = {'pair': t.get('pair', pair), 'side': side,
                     'entry': float(t['entry']), 'exit': float(t['exit']),
                     'risk0': float(t['risk0']), 'r': float(t['r']),
                     'r_gross': t.get('r_gross'), 'cost_r': t.get('cost_r'),
                     'funding_r': t.get('funding_r'), 'reason': t.get('reason'),
                     'bars': t.get('bars'), 'regime': t.get('regime'),
                     'entry_dt': t['entry_dt'],
                     'exit_available_dt': t.get('exit_available_dt', t.get('dt')),
                     'book': f'committed_binance_{sname}_nextopen'}
                x['trade_id'] = f"legacy_{sname}:{x['pair']}:{x['entry_dt']}:{x['side']}"
                x = pc.enrich_trade(x, f'legacy_{sname}')
                rows.append(x)
        name = f'legacy_{sname}'
        _write_stream(name, rows, {
            'generated_utc': datetime.now(timezone.utc).isoformat(),
            'stream': name, 'strategy': sname,
            'source': str(p), 'source_generated': doc.get('generated'),
            'note': 'binding rejected legacy strategy stream; descriptive context only, no revival',
            'read_only': True})
        out[name] = rows
    return out


def _load_gold_bars(venue, pair):
    ven = str(venue).lower()
    sym = pair.split(':', 1)[-1] if ':' in pair else pair
    base = sym.split('/')[0].upper()
    cands = [Path(f'/tmp/{base}_{"gate" if ven.startswith("gate") else "bin"}_4h.csv'),
             Path(f'/tmp/ve-v4/{base}_{"gate" if ven.startswith("gate") else "bin"}_4h_v4.csv'),
             Path(f'/tmp/ve-v4/{base}_bin_4h_v4.csv')]
    for p in cands:
        if p.exists():
            d = pd.read_csv(p)
            cols = {c.lower(): c for c in d.columns}
            ts = cols.get('ts') or cols.get('timestamp')
            if ts is None:
                continue
            out = pd.DataFrame({
                'ts': pd.to_numeric(d[ts], errors='coerce'),
                'open': pd.to_numeric(d[cols.get('open', 'o')], errors='coerce'),
                'high': pd.to_numeric(d[cols.get('high', 'h')], errors='coerce'),
                'low': pd.to_numeric(d[cols.get('low', 'l')], errors='coerce'),
                'close': pd.to_numeric(d[cols.get('close', 'c')], errors='coerce'),
                'volume': pd.to_numeric(d[cols.get('volume', 'v')], errors='coerce') if (cols.get('volume') or cols.get('v')) else 0.0,
            }).dropna(subset=['ts']).sort_values('ts').reset_index(drop=True)
            return out, str(p)
    return None, None


def run_gold_oil():
    print('== Gold/Oil current TP6 funded committed stream ==', flush=True)
    p = ROOT / 'research/external_tech/evidence/strategy/gold_executable_funded.json'
    doc = json.loads(p.read_text())
    actual, estimated, paxg = [], [], []
    for t in doc.get('trades') or []:
        pair = t.get('pair', '')
        venue = pair.split(':')[0] if ':' in pair else ''
        side_int = int(t.get('side'))
        actual_inst = ('XAU' in pair or 'CL' in pair)
        bars, bars_path = _load_gold_bars(venue, pair)
        x = {'pair': pair.split(':', 1)[-1], 'raw_pair': pair, 'venue': venue,
             'side': 'LONG' if side_int > 0 else 'SHORT',
             'entry': float(t['entry']), 'exit': float(t['exit']),
             'risk0': float(t['risk0']), 'r': float(t['r']),
             'r_gross': t.get('r_unfunded'), 'cost_r': None,
             'funding_r': t.get('funding_r'), 'reason': None,
             'bars': t.get('bars'), 'entry_dt': t['entry_dt'],
             'exit_available_dt': t.get('exit_available_dt', t.get('dt')),
             'forced_exit': t.get('forced_exit'),
             'funding_source': t.get('funding_source'),
             'book': f"committed_{venue}_" + ('actual' if actual_inst else 'paxg_supplementary')}
        # infer exit reason from shipped 3%/6% bracket only for descriptive bucket
        sgn = 1 if side_int > 0 else -1
        stop = x['entry'] * (1 - 0.03 * sgn)
        target = x['entry'] * (1 + 0.06 * sgn)
        if abs(x['exit'] - target) <= max(1e-8, abs(target) * 1e-7):
            x['reason'] = 'Take Profit'
        elif abs(x['exit'] - stop) <= max(1e-8, abs(stop) * 1e-7):
            x['reason'] = 'Stop Loss'
        else:
            x['reason'] = 'Time/End'
        x['trade_id'] = f"gold_oil:{pair}:{x['entry_dt']}:{x['side']}"
        stream = ('gold_oil_actual' if actual_inst else 'gold_oil_paxg')
        if actual_inst and t.get('funding_source') != 'known':
            stream = 'gold_oil_actual_estimated_funding'
        if bars is not None:
            e = pc.enrich_trade(x, stream, bars_df=bars, bar_ms=pc.TF4_MS)
            e['gold_bars_source'] = bars_path
        else:
            e = pc.enrich_trade(x, stream, compute_mfe=False)
            e['gold_bars_source'] = None
        if actual_inst and t.get('funding_source') == 'known':
            actual.append(e)
        elif actual_inst:
            estimated.append(e)
        else:
            paxg.append(e)
    common_meta = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'strategy': 'Gold/Oil Donchian-20 4h frozen current shipped TP6/SL3',
        'source': str(p.relative_to(ROOT)),
        'source_all_checks_match': doc.get('all_checks_match'),
        'note': 'current shipped TP6 funded evidence; PAXG supplementary separately; no strategy change',
        'read_only': True}
    _write_stream('gold_oil_actual', actual, {**common_meta, 'stream': 'gold_oil_actual',
        'scope': 'actual XAU/CL perps, funding_source known (primary)'})
    _write_stream('gold_oil_actual_estimated_funding', estimated, {**common_meta,
        'stream': 'gold_oil_actual_estimated_funding',
        'scope': 'actual XAU/CL, median-rate funding fallback older than 180d floor (secondary, excluded from primary inference)'})
    _write_stream('gold_oil_paxg', paxg, {**common_meta, 'stream': 'gold_oil_paxg',
        'scope': 'PAXG spot token long-only supplementary; not a gold/oil derivative'})
    return actual, estimated, paxg


def run_forward():
    print('== Forward mainnet paper (read-only snapshot) ==', flush=True)
    from tools import v22_forward_refresh as fr
    snap, missing = fr.build_snapshot()
    cutoff = datetime.now(timezone.utc).isoformat()
    (EVID / 'forward_snapshot_p23.json').write_text(
        json.dumps({'generated_utc': cutoff, 'read_only': True,
                    'missing': missing, 'books': snap}, indent=2, default=str) + '\n')
    replay_path = ROOT / 'research/external_tech/evidence/v22/forward_trade_replay.json'
    replay = json.loads(replay_path.read_text())
    main_books = {'c2_original', 'c2_ft', 'c2_short', 'vol_funding'}
    rows, staging_rows = [], []
    for t in replay.get('trades') or []:
        book = t.get('book')
        x = dict(t)
        x['side'] = str(t['side']).upper()
        x['trade_id'] = f"{book}:{t.get('id')}"
        if book in main_books:
            # use committed 1m replay MFE/MAE for forward trades
            e = pc.enrich_trade(x, 'forward_mainnet',
                                entry_ms=t.get('entry_ms'), exit_ms=t.get('exit_ms'),
                                mfe_override=t.get('mfe_r'), mae_override=t.get('mae_r'),
                                compute_mfe=False)
            # keep committed 1m fields explicitly
            e['forward_mfe_r'] = t.get('mfe_r')
            e['forward_mae_r'] = t.get('mae_r')
            e['mfe_timeframe'] = '1m_committed_replay'
            rows.append(e)
        elif book == 'staging_adaptive':
            staging_rows.append(t)
    # detect any closed snapshot trade not in replay (read-only flag)
    snap_ids = {}
    for book in main_books:
        obj = snap.get(book) or {}
        for tr in obj.get('closed') or []:
            tid = f"{book}:{tr.get('id')}"
            snap_ids[tid] = tr
    have_ids = {r['trade_id'] for r in rows}
    missing_replay = sorted(set(snap_ids) - have_ids)
    # if new closed trades exist, include them with 1h metrics and explicit flag
    for tid in missing_replay:
        tr = snap_ids[tid]
        x = dict(tr)
        x['book'] = tr.get('book')
        # snapshot closed trade schema: inspect keys generically
        if 'entry_time' in x and 'exit_time' in x:
            entry_ms = int(pd.Timestamp(x['entry_time']).timestamp() * 1000)
            exit_ms = int(pd.Timestamp(x['exit_time']).timestamp() * 1000)
        else:
            entry_ms = int(x.get('entry_ms') or 0)
            exit_ms = int(x.get('exit_ms') or 0)
        x.setdefault('pair', tr.get('pair'))
        x.setdefault('side', str(tr.get('side', '')).upper())
        x.setdefault('entry', tr.get('entry') or tr.get('entry_price'))
        x.setdefault('exit', tr.get('exit') or tr.get('exit_price'))
        x.setdefault('risk0', abs(float(tr.get('entry') or 0) - float(tr.get('stop') or tr.get('stop_loss') or 0)))
        x.setdefault('r', tr.get('r'))
        x.setdefault('reason', tr.get('reason') or tr.get('exit_reason'))
        x['trade_id'] = tid
        if entry_ms and exit_ms and x.get('r') is not None:
            e = pc.enrich_trade(x, 'forward_mainnet', entry_ms=entry_ms,
                                exit_ms=exit_ms, compute_mfe=True)
            e['mfe_timeframe'] = '1h_no_1m_replay_yet'
            e['missing_1m_replay'] = True
            rows.append(e)
    _write_stream('forward_mainnet', rows, {
        'generated_utc': cutoff,
        'stream': 'forward_mainnet',
        'source': str(replay_path) + ' + read-only snapshot forward_snapshot_p23.json',
        'snapshot_cutoff_utc': cutoff,
        'books': sorted(main_books),
        'snapshot_closed_total': len(snap_ids),
        'missing_from_1m_replay': missing_replay,
        'note': 'live mainnet paper trades; staging adaptive excluded to ops-only; no paper state modified',
        'read_only': True})
    # staging ops-only summary from committed V22 evidence (no strategy claims)
    staging_audit_p = ROOT / 'research/external_tech/evidence/v22/staging_all_books_audit.json'
    sa = json.loads(staging_audit_p.read_text()) if staging_audit_p.exists() else {}
    (EVID / 'staging_ops_only.json').write_text(json.dumps({
        'generated_utc': cutoff,
        'policy': 'staging_ops_testnet_only; excluded from strategy evidence (D-V22-03)',
        'staging_audit_source': str(staging_audit_p),
        'summary': sa.get('summary'),
        'books': [{'user_id': b.get('user_id'), 'strategy': b.get('strategy'),
                   'closed_count': b.get('closed_count'), 'open_count': b.get('open_count'),
                   'net_pnl_closed': b.get('net_pnl_closed'),
                   'evidence_class': b.get('evidence_class'),
                   'strategy_evidence': b.get('strategy_evidence')}
                  for b in sa.get('books', [])],
        'note': 'reported operations-only, never used for strategy/regime evidence'
    }, indent=2, default=str) + '\n')
    return rows, staging_rows


def main():
    EVID.mkdir(parents=True, exist_ok=True)
    TRADES_DIR.mkdir(parents=True, exist_ok=True)
    all_meta = {'generated_utc': datetime.now(timezone.utc).isoformat(),
                'read_only': True, 'pre_registration_commit': '2665185',
                'streams': {}}
    c2, p2 = run_c2(parity=True)
    all_meta['streams']['c2'] = {k: len(v) for k, v in c2.items()}
    all_meta['parity_c2'] = p2
    vol, pv = run_vol(parity=True)
    all_meta['streams']['vol'] = {k: len(v) for k, v in vol.items()}
    all_meta['parity_vol'] = pv
    ad = run_adaptive(); all_meta['streams']['adaptive_committed'] = len(ad)
    sd = run_sd(); all_meta['streams'].update({k: len(v) for k, v in sd.items()})
    go, gest, gp = run_gold_oil()
    all_meta['streams']['gold_oil_actual'] = len(go)
    all_meta['streams']['gold_oil_actual_estimated_funding'] = len(gest)
    all_meta['streams']['gold_oil_paxg'] = len(gp)
    fw, stg = run_forward()
    all_meta['streams']['forward_mainnet'] = len(fw)
    all_meta['staging_ops_only_trades_in_replay'] = len(stg)
    (EVID / 'streams_summary.json').write_text(json.dumps(all_meta, indent=2, default=str) + '\n')
    print(json.dumps({'ok': True, 'streams': all_meta['streams'],
                      'parity_c2': {k: v.get('ok') if isinstance(v, dict) else v for k, v in p2.items()},
                      'parity_vol': pv.get('ok') if isinstance(pv, dict) else pv}, indent=2))


if __name__ == '__main__':
    main()
