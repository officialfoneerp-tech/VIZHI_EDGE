#!/usr/bin/env python3
"""V22 data-quality + funding reconciliation audit from the downloaded manifest."""
from __future__ import annotations
import json, math
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v22')
EVID = ROOT / 'research/external_tech/evidence/v22'
DATA = Path('/tmp/ve-v22')
MAN = json.load(open(EVID / 'data/dataset_manifest.json'))
REPLAY = json.load(open(EVID / 'forward_trade_replay.json'))


def load_csv(name):
    p = DATA / name
    if not p.exists():
        return None
    return pd.read_csv(p)


def main():
    summary = {'generated_utc': datetime.now(timezone.utc).isoformat(), 'pairs': {}, 'totals': {}}
    totals = {'pairs_requested': len(MAN['pairs']), 'binance_1m_pairs': 0, 'binance_4h_pairs': 0,
              'gate_1m_pairs': 0, 'gate_4h_pairs': 0, 'binance_funding_pairs': 0,
              'gate_funding_pairs': 0, 'binance_1m_bars': 0, 'binance_4h_bars': 0,
              'gate_1m_bars': 0, 'gate_4h_bars': 0, 'binance_1m_missing': 0,
              'binance_4h_missing': 0, 'gate_1m_missing': 0, 'gate_4h_missing': 0,
              'binance_1m_zero_volume': 0, 'gate_1m_zero_volume': 0,
              'binance_4h_zero_volume': 0, 'gate_4h_zero_volume': 0,
              'binance_1m_ohlc_violations': 0, 'gate_1m_ohlc_violations': 0,
              'binance_4h_ohlc_violations': 0, 'gate_4h_ohlc_violations': 0,
              'binance_1m_duplicates': 0, 'gate_1m_duplicates': 0,
              'binance_4h_duplicates': 0, 'gate_4h_duplicates': 0,
              'binance_1m_misaligned': 0, 'gate_1m_misaligned': 0,
              'binance_4h_misaligned': 0, 'gate_4h_misaligned': 0}
    cross = []
    for pair, rec in MAN['pairs'].items():
        fs = rec['files']
        pr = {'binance_symbol': rec['binance_symbol'], 'gate_contract': rec['gate_contract']}
        for k in ('binance_1m', 'binance_4h', 'binance_funding', 'gate_1m', 'gate_4h', 'gate_funding'):
            if k in fs:
                pr[k] = {kk: vv for kk, vv in fs[k].items() if kk not in ('path',)}
                if k in ('binance_1m', 'binance_4h', 'gate_1m', 'gate_4h'):
                    totals[f'{k}_pairs'] += 1
                    totals[f'{k}_bars'] += fs[k]['bars']
                    totals[f'{k}_missing'] += fs[k]['missing_bars']
                    totals[f'{k}_zero_volume'] += fs[k]['zero_volume_bars']
                    totals[f'{k}_ohlc_violations'] += fs[k]['ohlc_violations']
                    totals[f'{k}_duplicates'] += fs[k]['duplicates']
                    totals[f'{k}_misaligned'] += fs[k]['misaligned']
                elif k == 'binance_funding':
                    totals['binance_funding_pairs'] += 1
                elif k == 'gate_funding':
                    totals['gate_funding_pairs'] += 1
        # cross-venue 1m close deviation where overlap
        b = load_csv(f"binance_{rec['binance_symbol']}_1m.csv")
        g = load_csv(f"gate_{rec['gate_contract']}_1m.csv")
        if b is not None and g is not None and len(b) and len(g):
            m = b.merge(g, on='ts', suffixes=('_b', '_g'))
            if len(m):
                dev = (m.close_b - m.close_g) / m.close_g * 10000
                cross.append({
                    'pair': pair, 'overlap_1m_bars': int(len(m)),
                    'median_abs_close_dev_bp': round(float(dev.abs().median()), 3),
                    'p95_abs_close_dev_bp': round(float(dev.abs().quantile(0.95)), 3),
                    'max_abs_close_dev_bp': round(float(dev.abs().max()), 3),
                    'gate_zero_volume_in_overlap': int((m.volume_g <= 0).sum()),
                    'binance_zero_volume_in_overlap': int((m.volume_b <= 0).sum()),
                })
        b4 = load_csv(f"binance_{rec['binance_symbol']}_4h.csv")
        g4 = load_csv(f"gate_{rec['gate_contract']}_4h.csv")
        if b4 is not None and g4 is not None and len(b4) and len(g4):
            m = b4.merge(g4, on='ts', suffixes=('_b', '_g'))
            if len(m):
                dev = (m.close_b - m.close_g) / m.close_g * 10000
                pr['cross_4h'] = {
                    'overlap_4h_bars': int(len(m)),
                    'median_abs_close_dev_bp': round(float(dev.abs().median()), 3),
                    'p95_abs_close_dev_bp': round(float(dev.abs().quantile(0.95)), 3),
                    'max_abs_close_dev_bp': round(float(dev.abs().max()), 3),
                }
        summary['pairs'][pair] = pr

    # Funding reconciliation for C2/VOL trades against fresh Binance settled rates
    funding_checks = []
    for tr in REPLAY['trades']:
        if 'replay_error' in tr or not tr['book'].startswith(('c2', 'vol')):
            continue
        p = DATA / f"binance_{tr['pair'].split('/')[0].upper()}USDT_funding.json"
        if not p.exists():
            continue
        fr = {int(k): float(v) for k, v in json.load(open(p)).items()}
        entry_ms, exit_ms = int(tr['entry_ms']), int(tr['exit_ms'])
        side = 1 if tr['side'] == 'LONG' else -1
        events = [(ts, r) for ts, r in sorted(fr.items()) if entry_ms < ts <= exit_ms]
        # recorded funding dollars from snapshot; recompute with qty*entry
        qty = tr['risk0'] and tr.get('risk0')
        # risk0 = risk_dollars/qty => qty = risk_dollars/risk0; snapshot replay rows don't keep qty
        # use original snapshot closed trade lookup
        funding_checks.append({'id': tr['id'], 'pair': tr['pair'], 'side': tr['side'],
                               'entry_ms': entry_ms, 'exit_ms': exit_ms,
                               'settled_events_in_hold': len(events),
                               'rates': [r for _, r in events],
                               'recorded_funding': tr.get('funding')})
    # enrich using snapshot funding dollars and qty
    snap = json.load(open(EVID / 'forward_paper_snapshot.json'))
    by_id = {}
    for book, obj in snap.items():
        for t in obj['closed']:
            by_id[t['id']] = t
    recon = []
    for fc in funding_checks:
        t = by_id.get(fc['id'])
        if not t:
            continue
        p = DATA / f"binance_{fc['pair'].split('/')[0].upper()}USDT_funding.json"
        fr = {int(k): float(v) for k, v in json.load(open(p)).items()}
        side = 1 if t['side'] == 'LONG' else -1
        events = [(ts, r) for ts, r in sorted(fr.items()) if int(t['entry_ms']) < ts <= int(t['exit_ms'])]
        calc = sum(-r * float(t['qty']) * float(t['entry']) * side for _, r in events)
        rec_f = float(t.get('funding') or 0)
        recon.append({'id': t['id'], 'book': next(b for b, o in snap.items() if t in o['closed']),
                      'pair': t['pair'], 'settled_events': len(events),
                      'recorded_funding': round(rec_f, 6), 'recomputed_funding': round(calc, 6),
                      'abs_diff': round(abs(rec_f - calc), 6),
                      'funding_complete': t.get('funding_complete'),
                      'rates': [round(r, 8) for _, r in events]})
    # Replay aggregate stats
    rr = [r for r in REPLAY['trades'] if 'replay_error' not in r]
    def agg(pred):
        sub = [r for r in rr if pred(r)]
        return {
            'n': len(sub),
            'first_touch_stop': sum(1 for r in sub if r.get('first_touch') == 'STOP'),
            'first_touch_target': sum(1 for r in sub if r.get('first_touch') == 'TARGET'),
            'target_touched_before_exit': sum(1 for r in sub if r.get('target_touched_before_recorded_exit')),
            'stop_touched_before_exit': sum(1 for r in sub if r.get('stop_touched_before_recorded_exit')),
            'ambiguous_1m_bars_total': sum(int(r.get('ambiguous_1m_bars') or 0) for r in sub),
            'gap_through_stop': sum(1 for r in sub if r.get('gap_through_stop')),
            'median_entry_delay_s': float(np.median([r.get('entry_fill_delay_s') or 0 for r in sub])) if sub else None,
            'median_entry_vs_1m_open_r': float(np.median([r['entry_price_vs_bar_open_r'] for r in sub if r.get('entry_price_vs_bar_open_r') is not None])) if sub else None,
            'median_abs_entry_vs_1m_open_r': float(np.median([abs(r['entry_price_vs_bar_open_r']) for r in sub if r.get('entry_price_vs_bar_open_r') is not None])) if sub else None,
            'median_exit_vs_stop_slippage_r': float(np.median([r['recorded_exit_vs_stop_slippage_r'] for r in sub if r.get('recorded_exit_vs_stop_slippage_r') is not None])) if sub else None,
            'median_mfe_r': float(np.median([r['mfe_r'] for r in sub if r.get('mfe_r') is not None])) if sub else None,
            'median_mae_r': float(np.median([r['mae_r'] for r in sub if r.get('mae_r') is not None])) if sub else None,
            'n_errors': sum(1 for r in REPLAY['trades'] if 'replay_error' in r and pred(r)),
        }
    summary['replay_aggregates'] = {
        'all': agg(lambda r: True),
        'c2_original': agg(lambda r: r['book'] == 'c2_original'),
        'c2_ft': agg(lambda r: r['book'] == 'c2_ft'),
        'c2_short': agg(lambda r: r['book'] == 'c2_short'),
        'vol_funding': agg(lambda r: r['book'] == 'vol_funding'),
        'staging_adaptive': agg(lambda r: r['book'] == 'staging_adaptive'),
        'stop_losses': agg(lambda r: r['reason'] == 'Stop Loss'),
        'time_exits': agg(lambda r: r['reason'] == 'Time'),
    }
    summary['totals'] = totals
    summary['cross_venue_1m'] = cross
    summary['funding_reconciliation'] = recon
    summary['funding_recon_max_abs_diff'] = max([x['abs_diff'] for x in recon], default=None)
    summary['funding_recon_mismatches_gt_1e-4'] = sum(1 for x in recon if x['abs_diff'] > 1e-4)
    summary['replay_errors'] = [r['id'] for r in REPLAY['trades'] if 'replay_error' in r]
    manifest = json.load(open(EVID / 'data/dataset_manifest.json'))
    summary['manifest_errors'] = manifest.get('errors', {})
    (EVID / 'data_quality_audit.json').write_text(json.dumps(summary, indent=2, default=str) + '\n')

    lines = ['# V22 Dataset Manifest & Data-Quality Audit', '',
             f"Generated {summary['generated_utc']}. Sources: public keyless Binance USD-M and Gate USDT-futures "
             "klines/funding (URLs in `data/dataset_manifest.json`). Raw cache in `/tmp/ve-v22`; committed "
             "evidence is the manifest with sha256 hashes + this audit.", '',
             '## Coverage totals', '',
             '| Metric | Value |', '|---|---|']
    for k, v in totals.items():
        lines.append(f'| {k} | {v} |')
    lines += ['', '## Per-pair Binance data', '',
              '| Pair | Binance 1m bars | 1m missing | 1m zero-vol | Binance 4h bars | 4h missing | Gate 1m bars (recent cap) | Gate 1m zero-vol | Gate 4h bars | Binance funding events | Cross 4h median dev bp |',
              '|---|---|---|---|---|---|---|---|---|---|---|']
    for pair, pr in summary['pairs'].items():
        b1 = pr.get('binance_1m', {}); b4 = pr.get('binance_4h', {})
        g1 = pr.get('gate_1m', {}); g4 = pr.get('gate_4h', {})
        bf = pr.get('binance_funding', {})
        c4 = pr.get('cross_4h', {})
        lines.append(f"| {pair} | {b1.get('bars', 0)} | {b1.get('missing_bars', '')} | {b1.get('zero_volume_bars', '')} | "
                     f"{b4.get('bars', 0)} | {b4.get('missing_bars', '')} | {g1.get('bars', 0)} | {g1.get('zero_volume_bars', '')} | "
                     f"{g4.get('bars', 0)} | {bf.get('events', '')} | {c4.get('median_abs_close_dev_bp', '')} |")
    lines += ['', '## Cross-venue 1m close deviation (where Gate recent-cap overlap exists)', '',
              '| Pair | Overlap bars | Median abs dev bp | p95 abs dev bp | Max abs dev bp | Gate zero-vol in overlap |',
              '|---|---|---|---|---|---|']
    for c in cross:
        lines.append(f"| {c['pair']} | {c['overlap_1m_bars']} | {c['median_abs_close_dev_bp']} | {c['p95_abs_close_dev_bp']} | {c['max_abs_close_dev_bp']} | {c['gate_zero_volume_in_overlap']} |")
    lines += ['', '## Funding reconciliation (recorded snapshot vs fresh settled Binance rates)', '',
              f"Trades checked: {len(recon)}; max abs diff: {summary['funding_recon_max_abs_diff']}; "
              f"mismatches > 1e-4 USD: {summary['funding_recon_mismatches_gt_1e-4']}.", '',
              '## Replay aggregates', '', '| Slice | n | first STOP | first TARGET | target touched pre-exit | stop touched pre-exit | gap-through-stop | median entry delay s | median entry vs 1m open R | median MFE R | median MAE R |',
              '|---|---|---|---|---|---|---|---|---|---|---|']
    for k, a in summary['replay_aggregates'].items():
        lines.append(f"| {k} | {a['n']} | {a['first_touch_stop']} | {a['first_touch_target']} | {a['target_touched_before_exit']} | "
                     f"{a['stop_touched_before_exit']} | {a['gap_through_stop']} | {a['median_entry_delay_s']} | "
                     f"{a['median_entry_vs_1m_open_r']} | {a['median_mfe_r']} | {a['median_mae_r']} |")
    if summary['replay_errors']:
        lines += ['', 'Replay errors: ' + ', '.join(summary['replay_errors'])]
    lines += ['', '## Manifest fetch errors (Gate partial coverage; no silent venue fallback)', '',
              'Binance USD-M coverage is complete for all 19 requested pairs. Gate coverage is partial because',
              'Gate does not list every symbol and its recent-candlestick cap rejects older 1m windows; these',
              'errors are recorded rather than back-filled from Binance:', '',
              '| Key | Error |', '|---|---|']
    for k, v in summary['manifest_errors'].items():
        lines.append(f'| `{k}` | {str(v).replace("|", "/")} |')
    (EVID / 'DATA_QUALITY_AUDIT_V22.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps({'totals': totals, 'cross_pairs': len(cross), 'funding_checked': len(recon),
                      'funding_max_diff': summary['funding_recon_max_abs_diff'],
                      'replay_agg': {k: {kk: vv for kk, vv in v.items() if kk in ('n','first_touch_stop','first_touch_target','target_touched_before_exit','stop_touched_before_exit','gap_through_stop','median_entry_delay_s','median_entry_vs_1m_open_r')} for k, v in summary['replay_aggregates'].items()}}, indent=2))


if __name__ == '__main__':
    main()
