# Research-engine correction and before/after evidence

Date: 2026-12-05 · Branch `research/strategy-v4` · Base `a67c485`

Five correctness defects were found before any new hypothesis was judged. No
strategy conclusion was allowed to rest on the old numbers.

| Defect | Before | After | Effect |
|---|---|---|---|
| Incomplete 4h bucket | partial 1–3 bar bucket could become a 4h candle | buckets with `n != 4` dropped | 0 dropped in archived data; live partial bar cannot signal |
| ATR entry causality | H10/H11 used entry-bar ATR | signal-bar ATR(14) | H10 PF 1.116 → 1.091; H11 1.074 → 1.037 |
| Funding coverage | every row counted if the series was globally "complete" | per-trade first/last settlement must span entry/exit | 6 Binance trades excluded; Gate 318 → **158** funded |
| Impact volume | entry bar (H8) or exit bar (variants) | signal-bar quote volume | H8 holdout PF 1.133 → **1.065** |
| Diagnostic errors | failed block/stage reads returned empty | errors force `UNVERIFIED`, `data_complete=False` | no false starvation |

## H8 before/after (Binance)

| Metric | Old artifact | Corrected |
|---|---:|---:|
| Trades | 1,390 | 1,384 |
| PF | 1.130 | **1.111** |
| Total R | +138.5 | **+118.6** |
| Holdout PF | 1.133 | **1.065** |
| Gate funded n / PF | 318 / 1.163 | **158 / 1.228** |

The correction does **not** rescue H8. It makes the holdout weaker and the Gate
sample properly funded. The 20-pair breadth check is PF 1.005 over 874 trades.

## MFE/MAE before/after (1h chronology)

The old method used each 4h bar's high/low, including movement after a stop.
The corrected method walks 1h bars and stops at the first protective trigger.

| Observation | 4h method | 1h method |
|---|---:|---:|
| Losing trades that reached +1R | 396 | **371** |
| Losing trades that never reached +0.5R | 370 | 405 |
| Median MFE | 1.215 R | 1.122 R |

**The give-back is genuine:** 25 observations were post-stop artefacts, but 371
losses still reached +1R before the stop. This is why H18 (partial at +1R) was
tested rather than dismissed.

## H16–H18 independent result

Seven never-before-used instruments in a disjoint era: LINK, AVAX, DOT, BCH,
TRX, ATOM, NEAR on 2019-12→2022-09.

| Variant | Core 2022–26 PF | Unseen 7 PF | Verdict |
|---|---:|---:|---|
| H8 base | 1.111 | 0.944 | reference |
| H16 1.5×ATR stop | 1.193 | 1.026 | REJECT |
| H17 2-bar failure exit | 1.112 | 0.909 | REJECT |
| H18 50 % at +1R + BE | 1.063 | 0.941 | REJECT |

No variant reaches PF 1.5, and the unseen base is negative. H8 stays
research/paper only.

## Verification

- `pytest tests/test_h8_engine.py tests/test_entry_diagnostics.py tests/test_research_v4.py -q` → 23 passed.
- `h8_path_audit_v4.json`, `h8_variants_dev_v4.json`, `h8_variants_unseen_v4.json`.
