#!/usr/bin/env python3
"""P23-REGIME supplementary tables: forward entry/exit quality and giveback detail."""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
from tools import p23_common as pc  # noqa: E402

EVID = pc.EVID
TRADES = EVID / 'trades'


def _num(s):
    return pd.to_numeric(s, errors='coerce')


def main():
    out = {'generated_utc': datetime.now(timezone.utc).isoformat(),
           'read_only': True, 'streams': {}}
    for name in ('c2_baseline', 'c2_funding_tailwind', 'vol_funding_tailwind',
                 'adaptive_committed', 'gold_oil_actual', 'forward_mainnet'):
        d = pd.read_csv(TRADES / f'trades_{name}.csv.gz')
        r = _num(d['r'])
        mfe = _num(d['mfe_r']); mae = _num(d['mae_r']); gb = _num(d['giveback_r'])
        rec = {
            'n': int(len(d)),
            'side_counts': dict(Counter(d['side'])),
            'reason_counts': dict(Counter(d['reason'].fillna('NA').astype(str))),
            'winners_n': int((r > 0).sum()), 'losers_n': int((r <= 0).sum()),
            'giveback_median_r_winners': round(float(gb[r > 0].median()), 4) if (r > 0).any() else None,
            'giveback_median_r_losers': round(float(gb[r <= 0].median()), 4) if (r <= 0).any() else None,
            'mfe_median_r_winners': round(float(mfe[r > 0].median()), 4) if (r > 0).any() else None,
            'mfe_median_r_losers': round(float(mfe[r <= 0].median()), 4) if (r <= 0).any() else None,
            'mfe_ge_0p5r_but_loss_n': int(((mfe >= 0.5) & (r <= 0)).sum()),
            'mfe_ge_0p5r_but_loss_pct': round(float(((mfe >= 0.5) & (r <= 0)).mean() * 100), 2),
            'mfe_ge_1r_but_loss_n': int(((mfe >= 1.0) & (r <= 0)).sum()),
            'mfe_ge_1r_but_loss_pct': round(float(((mfe >= 1.0) & (r <= 0)).mean() * 100), 2),
            'mfe_ge_2r_but_loss_n': int(((mfe >= 2.0) & (r <= 0)).sum()),
        }
        if name == 'forward_mainnet':
            rec.update({
                'entry_fill_delay_s': {
                    'median': round(float(_num(d['entry_fill_delay_s']).median()), 2),
                    'mean': round(float(_num(d['entry_fill_delay_s']).mean()), 2),
                    'min': round(float(_num(d['entry_fill_delay_s']).min()), 2),
                    'max': round(float(_num(d['entry_fill_delay_s']).max()), 2)},
                'entry_price_vs_bar_open_bp': {
                    'median': round(float(_num(d['entry_price_vs_bar_open_bp']).median()), 3),
                    'mean': round(float(_num(d['entry_price_vs_bar_open_bp']).mean()), 3)},
                'entry_price_vs_bar_open_r': {
                    'median': round(float(_num(d['entry_price_vs_bar_open_r']).median()), 4),
                    'mean': round(float(_num(d['entry_price_vs_bar_open_r']).mean()), 4)},
                'first_touch_counts': dict(Counter(d['first_touch'].fillna('NA').astype(str))),
                'gap_through_stop_count': int(d['gap_through_stop'].fillna(False).astype(bool).sum()),
                'books': dict(Counter(d['book'].fillna('NA').astype(str))),
                'pairs': dict(Counter(d['pair'])),
                'btc_regime_counts': {
                    'btc_trend': dict(Counter(d['btc_trend'].fillna('NA').astype(str))),
                    'btc_vol': dict(Counter(d['btc_vol'].fillna('NA').astype(str))),
                    'btc_reversal': dict(Counter(d['btc_reversal'].fillna('NA').astype(str))),
                },
                'mfe_mae_giveback_percentiles': {
                    'mfe_r_p10_p50_p90': [round(float(x), 4) for x in mfe.quantile([.1, .5, .9])],
                    'mae_r_p10_p50_p90': [round(float(x), 4) for x in mae.quantile([.1, .5, .9])],
                    'giveback_r_p10_p50_p90': [round(float(x), 4) for x in gb.quantile([.1, .5, .9])],
                },
            })
        out['streams'][name] = rec
    (EVID / 'forward_quality_summary.json').write_text(json.dumps(out, indent=2, default=str) + '\n')
    lines = ['# P23-REGIME Forward / Exit-Quality Detail', '',
             f"Generated: {out['generated_utc']}", '',
             '| Stream | n | Winners | Losers | MFE>=0.5R then loss | MFE>=1R then loss | Giveback med W / L |',
             '|---|---:|---:|---:|---:|---:|---|']
    for name, r in out['streams'].items():
        lines.append(f"| {name} | {r['n']} | {r['winners_n']} | {r['losers_n']} | "
                     f"{r['mfe_ge_0p5r_but_loss_n']} ({r['mfe_ge_0p5r_but_loss_pct']}%) | "
                     f"{r['mfe_ge_1r_but_loss_n']} ({r['mfe_ge_1r_but_loss_pct']}%) | "
                     f"{r['giveback_median_r_winners']} / {r['giveback_median_r_losers']} |")
    fw = out['streams']['forward_mainnet']
    lines += ['', '## Forward mainnet entry/exit detail (n=37, all SHORT)',
              f"- Entry fill delay (s): {fw['entry_fill_delay_s']}",
              f"- Entry vs bar open (bp): {fw['entry_price_vs_bar_open_bp']}",
              f"- Entry vs bar open (R): {fw['entry_price_vs_bar_open_r']}",
              f"- First touch: {fw['first_touch_counts']}",
              f"- Gap-through-stop count: {fw['gap_through_stop_count']}",
              f"- Exit reasons: {fw['reason_counts']}",
              f"- Books: {fw['books']}",
              f"- BTC causal context: {fw['btc_regime_counts']}",
              f"- MFE/MAE/giveback percentiles (p10,p50,p90): {fw['mfe_mae_giveback_percentiles']}",
              '', 'Forward MFE/MAE come from the committed 1m replay; historical stream '
              'MFE/MAE use unified 1h bars during hold; Gold/Oil uses 4h bars. '
              'OHLC extremes do not claim intrabar order.']
    (EVID / 'FORWARD_QUALITY_P23.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps(out, indent=2, default=str)[:4000])


if __name__ == '__main__':
    main()
