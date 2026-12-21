#!/usr/bin/env python3
"""P23-REGIME raw signal / side-bias / market-time summaries (read-only)."""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, '/home/ubuntu/edge-research-v4'); sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')

from tools import p23_common as pc  # noqa: E402
from tools import v18_mechanisms as vm  # noqa: E402
from tools.research_v4 import regime_framework as rf  # noqa: E402

EVID = pc.EVID
THRESHOLD = 0.00005


def _last_rate(funding, ms, ts_cache=None):
    ts = ts_cache if ts_cache is not None else [x[0] for x in funding]
    i = int(np.searchsorted(ts, int(ms), side='right')) - 1
    return float(funding[i][1]) if i >= 0 else None


def _ctx_counts(rows):
    out = {}
    for key in ('btc_trend', 'btc_vol', 'btc_reversal', 'pair_trend'):
        c = Counter(r.get(key) for r in rows)
        out[key] = dict(c)
    return out


def c2_signals():
    print('== C2 raw signals ==', flush=True)
    rows = []
    per_pair = {}
    for pair in pc.PAIRS:
        raw, d, funding = pc.c2_state(pair)
        fts = [x[0] for x in funding]
        n = len(d)
        cnt = Counter()
        for i in range(210, n - 1):
            regime, rconf = rf.classify(d, i)
            sig = rf._signal('trend_pullback', d, i, regime)
            if not sig:
                continue
            side_s, dist, fixed_target, mode = sig
            side = 1 if side_s == 'LONG' else -1
            entry = float(d['o'].iloc[i + 1])
            stop = entry - side * dist
            risk0 = abs(entry - stop)
            entry_ms = int(d['ts'].iloc[i]) + pc.TF4_MS
            ctx = pc.context_for_trade(pair, entry_ms)
            rate = _last_rate(funding, entry_ms, fts)
            carry = None if rate is None else -side * rate
            gate = bool(carry is not None and carry >= THRESHOLD)
            risk_ok = bool(risk0 > 0 and risk0 / entry <= 0.15)
            target = (fixed_target if fixed_target is not None
                      else entry + side * 3.0 * risk0)
            target_ok = bool((side == 1 and target > entry) or
                             (side == -1 and target < entry))
            year = int(pd.Timestamp(entry_ms, unit='ms', tz='UTC').year)
            rec = {
                'strategy': 'c2_baseline', 'pair': pair, 'side': side_s,
                'entry_ms': entry_ms, 'year': year, 'regime_rule': regime,
                'gate_pass_tailwind': gate, 'carry': None if carry is None else round(carry, 8),
                'risk_ok': risk_ok, 'target_ok': target_ok,
                'eligible': bool(risk_ok and target_ok),
                **ctx,
            }
            rows.append(rec)
            cnt['raw'] += 1
            cnt['SHORT' if side_s == 'SHORT' else 'LONG'] += 1
            if gate:
                cnt['gate_pass'] += 1
                cnt['gate_pass_' + side_s] += 1
            if rec['eligible']:
                cnt['eligible'] += 1
        per_pair[pair] = dict(cnt)
        print(f'  C2 raw {pair}: {cnt.get("raw",0)} SHORT={cnt.get("SHORT",0)} LONG={cnt.get("LONG",0)} gate={cnt.get("gate_pass",0)}', flush=True)
    return rows, per_pair


def vol_signals():
    print('== VOL raw signals ==', flush=True)
    rows = []
    per_pair = {}
    for pair in pc.PAIRS:
        raw1h = pc.load_1h(pair)
        d = vm.prepare(raw1h)
        funding = pc.load_funding(pair)
        fts = [x[0] for x in funding]
        n = len(d)
        cnt = Counter()
        for i in range(210, n - 1):
            sig = vm.signals_vol_expansion(d, i)
            if not sig:
                continue
            side_s, dist, target_spec, target_r, max_bars = sig
            side = 1 if side_s == 'LONG' else -1
            entry = float(d['open'].iloc[i + 1])
            stop = entry - side * dist
            risk0 = abs(entry - stop)
            entry_ms = int(d['ts'].iloc[i]) + pc.TF4_MS
            ctx = pc.context_for_trade(pair, entry_ms)
            rate = _last_rate(funding, entry_ms, fts)
            carry = None if rate is None else -side * rate
            gate = bool(carry is not None and carry >= THRESHOLD)
            risk_ok = bool(risk0 > 0 and risk0 / entry <= 0.25)
            year = int(pd.Timestamp(entry_ms, unit='ms', tz='UTC').year)
            rec = {
                'strategy': 'vol_unfiltered', 'pair': pair, 'side': side_s,
                'entry_ms': entry_ms, 'year': year,
                'gate_pass_tailwind': gate,
                'carry': None if carry is None else round(carry, 8),
                'risk_ok': risk_ok, 'eligible': risk_ok,
                **ctx,
            }
            rows.append(rec)
            cnt['raw'] += 1
            cnt['SHORT' if side_s == 'SHORT' else 'LONG'] += 1
            if gate:
                cnt['gate_pass'] += 1
                cnt['gate_pass_' + side_s] += 1
            if risk_ok:
                cnt['eligible'] += 1
        per_pair[pair] = dict(cnt)
        print(f'  VOL raw {pair}: {cnt.get("raw",0)} SHORT={cnt.get("SHORT",0)} LONG={cnt.get("LONG",0)} gate={cnt.get("gate_pass",0)}', flush=True)
    return rows, per_pair


def summarize_counts(rows, per_pair):
    def group(key):
        g = defaultdict(list)
        for r in rows:
            g[r.get(key)].append(r)
        out = {}
        for k, rs in sorted(g.items(), key=lambda x: str(x[0])):
            out[str(k)] = {
                'raw': len(rs),
                'SHORT': sum(1 for r in rs if r['side'] == 'SHORT'),
                'LONG': sum(1 for r in rs if r['side'] == 'LONG'),
                'gate_pass': sum(1 for r in rs if r['gate_pass_tailwind']),
                'gate_pass_SHORT': sum(1 for r in rs if r['gate_pass_tailwind'] and r['side'] == 'SHORT'),
                'gate_pass_LONG': sum(1 for r in rs if r['gate_pass_tailwind'] and r['side'] == 'LONG'),
            }
        return out
    out = {
        'n_raw': len(rows),
        'raw_side_counts': dict(Counter(r['side'] for r in rows)),
        'gate_pass_side_counts': dict(Counter(r['side'] for r in rows if r['gate_pass_tailwind'])),
        'by_year': group('year'),
        'by_btc_trend': group('btc_trend'),
        'by_btc_vol': group('btc_vol'),
        'by_btc_reversal': group('btc_reversal'),
        'by_pair_trend': group('pair_trend'),
        'by_pair': per_pair,
    }
    return out


def market_time_share():
    ctx = pc.build_market_context()
    b = ctx['btc']
    def dist(col):
        c = Counter(x for x in b[col] if x not in (None, 'unknown'))
        n = sum(c.values())
        return {'n': n, **{str(k): {'n': int(v), 'pct': round(100.0 * v / n, 2)}
                            for k, v in sorted(c.items())}}
    years = {}
    b2 = b.copy()
    b2['year'] = pd.to_datetime(b2['ts'], unit='ms', utc=True).dt.year
    for y, g in b2.groupby('year'):
        c = Counter(x for x in g['trend'] if x != 'unknown')
        n = sum(c.values())
        years[str(int(y))] = {'bars': int(len(g)), 'trend': {k: round(100 * v / max(1, n), 2)
                                                           for k, v in sorted(c.items())}}
    return {
        'btc_4h_bars': int(len(b)),
        'period': [str(pd.Timestamp(int(b.ts.iloc[0]), unit='ms', tz='UTC')),
                   str(pd.Timestamp(int(b.ts.iloc[-1]), unit='ms', tz='UTC'))],
        'btc_trend': dist('trend'),
        'btc_vol': dist('vol_bucket'),
        'btc_reversal': dist('reversal'),
        'by_year': years,
    }


def main():
    EVID.mkdir(parents=True, exist_ok=True)
    c2_rows, c2_pairs = c2_signals()
    vol_rows, vol_pairs = vol_signals()
    # accepted stream side counts
    streams = {}
    for name in ('c2_baseline', 'c2_funding_tailwind', 'c2_funding_short_only',
                 'vol_funding_tailwind', 'vol_unfiltered', 'adaptive_committed',
                 'gold_oil_actual', 'gold_oil_actual_estimated_funding',
                 'gold_oil_paxg', 'legacy_supply_demand',
                 'legacy_supply_demand_v2', 'legacy_supply_demand_unified',
                 'forward_mainnet'):
        p = EVID / 'trades' / f'trades_{name}.json'
        if p.exists():
            d = json.loads(p.read_text())
            streams[name] = {'n': d.get('n'), 'side_counts': (d.get('summary') or {}).get('side_counts'),
                             'by_year': (d.get('summary') or {}).get('by_year')}
    out = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'read_only': True,
        'pre_registration_commit': '2665185',
        'threshold': THRESHOLD,
        'market_time_share': market_time_share(),
        'c2_raw_signals': summarize_counts(c2_rows, c2_pairs),
        'vol_raw_signals': summarize_counts(vol_rows, vol_pairs),
        'accepted_streams': streams,
        'staging_ops_only': '11 closed Adaptive testnet trades + 2 open Gold/Oil XAU positions; excluded from strategy evidence (D-V22-03)',
    }
    (EVID / 'side_bias_summary.json').write_text(json.dumps(out, indent=2, default=str) + '\n')
    # compact CSV of raw signals for audit (gzip)
    pd.DataFrame(c2_rows + vol_rows).to_csv(EVID / 'raw_signals.csv.gz', index=False, compression='gzip')
    # markdown
    lines = ['# P23-REGIME Side Bias / Signal Attrition / Market-Time Summary', '',
             f"Generated: {out['generated_utc']}", '',
             f"- Pre-registration: `{out['pre_registration_commit']}` (plus addenda 01–05)",
             f"- C2 raw signals: {out['c2_raw_signals']['n_raw']} "
             f"{out['c2_raw_signals']['raw_side_counts']}; "
             f"gate-pass: {out['c2_raw_signals']['gate_pass_side_counts']}",
             f"- VOL raw signals: {out['vol_raw_signals']['n_raw']} "
             f"{out['vol_raw_signals']['raw_side_counts']}; "
             f"gate-pass: {out['vol_raw_signals']['gate_pass_side_counts']}",
             '', '## Accepted streams (side counts)', '',
             '| Stream | n | Side counts |', '|---|---:|---|']
    for k, v in streams.items():
        lines.append(f"| {k} | {v.get('n')} | {v.get('side_counts')} |")
    lines += ['', '## C2 raw signals by year', '',
              '| Year | raw | SHORT | LONG | gate pass | gate SHORT | gate LONG |',
              '|---|---:|---:|---:|---:|---:|---:|']
    for y, v in out['c2_raw_signals']['by_year'].items():
        lines.append(f"| {y} | {v['raw']} | {v['SHORT']} | {v['LONG']} | {v['gate_pass']} | {v['gate_pass_SHORT']} | {v['gate_pass_LONG']} |")
    lines += ['', '## VOL raw signals by year', '',
              '| Year | raw | SHORT | LONG | gate pass | gate SHORT | gate LONG |',
              '|---|---:|---:|---:|---:|---:|---:|']
    for y, v in out['vol_raw_signals']['by_year'].items():
        lines.append(f"| {y} | {v['raw']} | {v['SHORT']} | {v['LONG']} | {v['gate_pass']} | {v['gate_pass_SHORT']} | {v['gate_pass_LONG']} |")
    lines += ['', '## Causal BTC market-time share (4h bars)', '']
    for dim in ('btc_trend', 'btc_vol', 'btc_reversal'):
        lines.append(f"- **{dim}**: {out['market_time_share'][dim]}")
    lines += ['', '## C2 raw signals by BTC trend', '']
    for k, v in out['c2_raw_signals']['by_btc_trend'].items():
        lines.append(f"- {k}: raw {v['raw']} (SHORT {v['SHORT']}, LONG {v['LONG']}), gate {v['gate_pass']}")
    lines += ['', '## VOL raw signals by BTC trend', '']
    for k, v in out['vol_raw_signals']['by_btc_trend'].items():
        lines.append(f"- {k}: raw {v['raw']} (SHORT {v['SHORT']}, LONG {v['LONG']}), gate {v['gate_pass']}")
    lines += ['', 'Staging trades are operations-only/testnet evidence (D-V22-03) and '
              'are excluded from all strategy/regime evidence.']
    (EVID / 'side_bias_summary.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps({'ok': True, 'c2_raw': out['c2_raw_signals']['n_raw'],
                      'vol_raw': out['vol_raw_signals']['n_raw']}, indent=2))


if __name__ == '__main__':
    main()
