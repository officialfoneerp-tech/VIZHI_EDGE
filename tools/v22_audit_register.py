#!/usr/bin/env python3
"""Build deduplicated V1-V21 audit register + source index from committed docs."""
from __future__ import annotations
import hashlib, json, re
from pathlib import Path

ROOT = Path('/home/ubuntu/edge-v22')
EVID = ROOT / 'research/external_tech/evidence/v22'
EVID.mkdir(parents=True, exist_ok=True)


def parse_md_table(path):
    rows = []
    lines = Path(path).read_text().splitlines()
    header = None
    for line in lines:
        if not line.strip().startswith('|'):
            header = None
            continue
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if header is None:
            header = cells
            continue
        if all(re.fullmatch(r':?-{2,}:?', c) for c in cells):
            continue
        if len(cells) != len(header):
            continue
        rows.append(dict(zip(header, cells)))
    return rows


def classify(decision):
    d = decision.upper()
    if 'REJECT' in d:
        return 'REJECTED'
    if 'CORRECTED' in d or 'FIXED' in d:
        return 'CORRECTED_FIXED'
    if 'PAPER_ONLY' in d or 'RUNNING' in d or 'PROMISING' in d:
        return 'PAPER_OR_RESEARCH_ONLY'
    if 'NOT ENABLED' in d or 'NO ALLOCATION' in d or 'NO RULE CHANGE' in d or 'NO DEFECT' in d:
        return 'NOT_ADOPTED'
    if 'REJECT' in d:
        return 'REJECTED'
    return 'OTHER'


entries = []
# Trial ledger
for r in parse_md_table(ROOT / 'docs/recovery/STRATEGY_TRIAL_LEDGER.md'):
    if 'ID' not in r or not r['ID']:
        continue
    entries.append({
        'id': r['ID'], 'source': 'docs/recovery/STRATEGY_TRIAL_LEDGER.md',
        'hypothesis': r.get('Hypothesis', ''),
        'data_costs': r.get('Data / costs', '') or r.get('Pre-registration', ''),
        'result': r.get('Result', ''),
        'decision_raw': r.get('Decision', ''),
        'status': classify(r.get('Decision', '')),
    })
# Experiment ledger
for r in parse_md_table(ROOT / 'STRATEGY_EXPERIMENT_LEDGER.md'):
    rid = r.get('ID') or r.get('Field')
    if not rid or rid in ('Field', 'Weakness'):
        continue
    # normalise variant tables that use ID | Variant | ...
    if 'Variant' in r:
        rid = r['ID'] + '/' + r['Variant']
    if any(e['id'] == rid for e in entries):
        continue
    decision = r.get('Decision', '')
    if not decision and 'Weakness' in r:
        # narrative table rows: skip non-trial fields
        continue
    entries.append({
        'id': rid, 'source': 'STRATEGY_EXPERIMENT_LEDGER.md',
        'hypothesis': r.get('Hypothesis', '') or r.get('Weakness', ''),
        'data_costs': r.get('Pre-registration / gate', '') or r.get('Data / costs', ''),
        'result': r.get('Result', '') or r.get('Finding', ''),
        'decision_raw': decision or r.get('Decision', ''),
        'status': classify(decision or r.get('Decision', '')),
    })

# Manual dedup family roll-up (V1-V21). Source-of-truth decisions from ledgers/reports.
families = [
    {'family': 'Supply & Demand (V1/V2/Unified/Rejection-confirmed)', 'versions': 'V1-V17',
     'ids': ['SD-V1', 'SD-V2', 'SD-U', 'SD-RJ'],
     'dedup_conclusion': 'REJECTED/RETIRED; repeated filters (structure, BOS, quality, rejection) all negative after costs/funding',
     'source': 'docs/recovery/STRATEGY_TRIAL_LEDGER.md; STRATEGY_EXPERIMENT_LEDGER.md V17-SD'},
    {'family': 'Adaptive Pro / Adaptive market filter', 'versions': 'V1-V19',
     'ids': ['ADP-0', 'ADP-MF', 'ADP-WF', 'ADP-WF2', 'ADP-CONC', 'V17-ADP/ADP1/ADP2/ADP3', 'V18-730', 'V18-ADP-LOCK'],
     'dedup_conclusion': 'PAPER_ONLY / downgraded INSUFFICIENT_EVIDENCE: 730d +0.094R PF1.12, fold1 negative, edge concentrated in June 2026 short crash; variants not material',
     'source': 'STRATEGY_EXPERIMENT_LEDGER.md V17/V18; V18_STRATEGY_MASTER_REPORT.md'},
    {'family': 'Trend continuation / EMA pullback (TREND)', 'versions': 'V1-V17',
     'ids': ['TREND'], 'dedup_conclusion': 'REJECTED', 'source': 'STRATEGY_TRIAL_LEDGER.md'},
    {'family': 'Crypto momentum & mean reversion (M1-M3, H4, H5)', 'versions': 'V1-V17',
     'ids': ['M1', 'M2', 'M3', 'H4', 'H5'],
     'dedup_conclusion': 'REJECTED across Gate and Binance; no portfolio-level edge',
     'source': 'STRATEGY_TRIAL_LEDGER.md; MOMENTUM_RESEARCH.md'},
    {'family': 'Perp funding carry (H6, CARRY-8H, CARRY-7D, H7)', 'versions': 'V1-V17',
     'ids': ['H6', 'CARRY-8H', 'CARRY-7D'],
     'dedup_conclusion': 'REJECTED: gross carry real but negative net at taker fees; 7d amortisation negative expectancy',
     'source': 'STRATEGY_TRIAL_LEDGER.md; FUNDING_CARRY_RESEARCH.md'},
    {'family': 'Gold/Oil/PAXG Donchian breakout', 'versions': 'V1-V17',
     'ids': ['GOLD-XAU', 'OIL-CL', 'GOLD-PAXG', 'GOLD/OIL-R2', 'V5-GOLD', 'V17-GOLD'],
     'dedup_conclusion': 'PAPER_ONLY/INSUFFICIENT_EVIDENCE (n small); PAXG spot shorts and incomplete funding withdrawn then corrected',
     'source': 'STRATEGY_TRIAL_LEDGER.md; GOLD_OIL_RESEARCH.md; STRATEGY_EXPERIMENT_LEDGER.md V17-GOLD'},
    {'family': 'Portfolio risk controls (DERISK, CORR-0.8, XASSET, V5-BUDGET)', 'versions': 'V1-V18',
     'ids': ['DERISK', 'CORR-0.8', 'XASSET', 'V5-BUDGET'],
     'dedup_conclusion': 'REJECTED/NOT ENABLED/INCONCLUSIVE: no rule improves matched-risk portfolio across folds',
     'source': 'STRATEGY_TRIAL_LEDGER.md; DRAWDOWN_CONTROL_RESEARCH.md; CORRELATION_CONTROL_RESEARCH.md'},
    {'family': 'C2 trend_pullback frozen baseline', 'versions': 'V4-V20',
     'ids': ['B-C2', 'V20-C2-E1'],
     'dedup_conclusion': 'RESEARCH BASELINE: 730d +0.061R, 365d +0.126R; unseen pre-2024 PASS n=1833 +0.0724R PF1.118; paper book running',
     'source': 'STRATEGY_EXPERIMENT_LEDGER.md V17-B; V20_CONSOLIDATED_REPORT.md'},
    {'family': 'C2 funding tailwind / short-only / E4', 'versions': 'V17-V20',
     'ids': ['V17-C2F', 'V17-C2T', 'V18-BOOKS', 'V18-C2-REGIME', 'V20-C2-E2', 'V20-C2-E3', 'V20-C2-E4'],
     'dedup_conclusion': 'RESEARCH CANDIDATES (E2/E3 unseen PASS; E4 REJECTED_OOS); forward books c2_ft/c2_short running, not qualified',
     'source': 'STRATEGY_EXPERIMENT_LEDGER.md; V20_CONSOLIDATED_REPORT.md'},
    {'family': 'V18 mechanism family (MOM/TREND/VOL/RSI2/FUNDING_DIV)', 'versions': 'V18',
     'ids': ['V18-MECH-1', 'V18-MECH-2', 'V18-MECH-3', 'V18-MECH-4', 'V18-MECH-5', 'V18-CONT-1', 'V18-OI'],
     'dedup_conclusion': 'MECH1/2/4 REJECTED; MECH5 INSUFFICIENT; MECH3 PROMISING then VOL+funding (V19-CORR1) research candidate; OI pilot rejected',
     'source': 'STRATEGY_EXPERIMENT_LEDGER.md V18; V18_STRATEGY_MASTER_REPORT.md'},
    {'family': 'VOL expansion + funding tailwind', 'versions': 'V18-V21',
     'ids': ['V19-CORR1', 'V19-E1', 'V19-E2', 'V19-IMP-1', 'V19-IMP-2', 'V19-IMP-3', 'V19-VOL-IMPL'],
     'dedup_conclusion': 'CORR1 corrected gate-first n=357 +0.4483R PF1.978; E1 unseen PASS n=436 +0.1408R PF1.254; improvement variants REJECTED_OOS; paper book running',
     'source': 'STRATEGY_EXPERIMENT_LEDGER.md V19; V19_CONSOLIDATED_REPORT.md'},
    {'family': 'V21 breadth/portfolio trials', 'versions': 'V21',
     'ids': ['V21-T1', 'V21-T2', 'V21-T3', 'V21-T4'],
     'dedup_conclusion': 'ALL REJECTED_AT_DEV (expectancy/PF/return-retention gates); holdout/unseen not evaluated',
     'source': 'STRATEGY_TRIAL_LEDGER.md; V21_CONSOLIDATED_REPORT.md'},
    {'family': 'Risk/measurement tools & monitor fixes', 'versions': 'V5-V20',
     'ids': ['V5-MTM', 'V5-REGIME', 'V5-META', 'V16.7 windows', 'V20-MON-FIX', 'V20-VOL-GLITCH'],
     'dedup_conclusion': 'V5-MTM ADOPTED as risk engine; V5-REGIME diagnostic only; V5-META rejected; V16.7 windows PASS except historical FAIL kept; monitor fix verified not deployed',
     'source': 'STRATEGY_TRIAL_LEDGER.md; V20_CONSOLIDATED_REPORT.md; V21_CONSOLIDATED_REPORT.md'},
]

# Source index: hash every doc/report/evidence file relevant to V1-V21
files = []
for pattern in ['*.md', 'docs/recovery/*.md', 'research/external_tech/evidence/**/*']:
    for p in sorted(ROOT.glob(pattern)):
        if not p.is_file():
            continue
        rel = str(p.relative_to(ROOT))
        if rel.startswith('research/external_tech/evidence/v22/'):
            continue
        if p.suffix not in ('.md', '.json', '.txt', '.csv'):
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        files.append({'path': rel, 'bytes': p.stat().st_size, 'sha256': h})

out = {
    'generated_utc': '2026-12-21',
    'scope': 'V1-V21 strategies, experiments, rejections, corrections and forward evidence',
    'entry_count': len(entries),
    'family_count': len(families),
    'entries': entries,
    'deduplicated_families': families,
    'source_index': files,
    'source_file_count': len(files),
}
(EVID / 'audit_register.json').write_text(json.dumps(out, indent=2) + '\n')

# markdown summary
lines = ['# V22 Audit Register — V1–V21 (deduplicated)', '',
         f'Generated 2026-12-21. Parsed {len(entries)} experiment/trial rows and rolled them into '
         f'{len(families)} deduplicated families. Source index hashes {len(files)} committed files.',
         '', '## Deduplicated families', '',
         '| Family | Versions | IDs | Conclusion | Source |', '|---|---|---|---|---|']
for f in families:
    lines.append(f"| {f['family']} | {f['versions']} | {', '.join(f['ids'])} | {f['dedup_conclusion']} | {f['source']} |")
lines += ['', '## All recorded rows', '',
          '| ID | Status | Decision | Result (truncated) | Source |', '|---|---|---|---|---|']
for e in entries:
    res = (e['result'] or '').replace('|', '/')[:220]
    dec = (e['decision_raw'] or '').replace('|', '/')[:120]
    lines.append(f"| {e['id']} | {e['status']} | {dec} | {res} | {e['source']} |")
(EVID / 'AUDIT_REGISTER_V22.md').write_text('\n'.join(lines) + '\n')
print('entries', len(entries), 'families', len(families), 'source files', len(files))
