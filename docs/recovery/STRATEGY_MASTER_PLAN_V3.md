# VIZHI EDGE — STRATEGY MASTER PLAN V3

Status date: 2026-12-04 · branch `recovery/production-v2` · production untouched

## 1. Product lineup and current decision
| Product | ID | Current state | Decision |
|---|---|---|---|
| Supply & Demand V1 | `supply_demand` | REJECTED | no new real money |
| Supply & Demand V2 | `supply_demand_v2` | REJECTED | no new real money |
| Supply & Demand Unified | `supply_demand_unified` | candidate / research | only if evidence clears gates |
| Adaptive | `adaptive` | PAPER_TEST | paper only |
| Adaptive Pro | adaptive engine family | PAPER_TEST | paper only |
| VIZHI Momentum | `vizhi_momentum` | research | reject unless gates clear |
| Gold & Oil | `gold_oil` | PAPER_TEST, `paper_only: true` | paper only |

The lifecycle registry remains the authority. Only `APPROVED_FOR_LIVE` can open
real money, promotion needs owner authorization + artifact-backed evidence, and
an approval is invalidated automatically when the strategy source or active
configuration changes.

## 2. Supply & Demand consolidation
V1 and V2 share the zone foundation but differ in quality scoring, structure,
entry selection, targets and filters. The unified candidate (`core/supply_demand_unified.py`)
composes the tested V2 zone/structure engine with:
- V2 zone quality scoring;
- V1 near-edge entry;
- explicit market-structure break confirmation;
- structure-based take profit;
- stricter trade score and fill-or-cancel.

It is compared on identical candles, costs, funding and exit assumptions. It
is **not** routed into any account. Historical identifiers are preserved; V2
saved names route to V1 for execution but no old row is relabelled.

## 3. Adaptive Pro
There is no separate executable AdaptivePro class on this branch; the product
label is the same engine/config family as Adaptive. Extended validation:
Binance 8×12,000 raw +0.205R/PF1.29 but production portfolio −16.94 %/DD17.33 %
(drawdown hold; baseline 2 % −14.58 %/15.71 %), Gate 8×3,000 raw +0.842R/PF2.68
and +89.45 %/DD11.34 % (baseline +67.06 %/11.12 %). Venue-unstable →
PAPER_ONLY. No filter is loosened to manufacture frequency.

## 4. VIZHI Momentum (M1/M2/M3/H4/H5)
Bounded, pre-registered rules with real OHLC stops, signal-time ATR sizing,
0.07 %/side + funding, next-bar-open entry and strategy-specific exits (not a
universal 24h hold). Independent Binance 12k and Gate 3k runs, shared-capital
portfolio and funding audits. All fail the acceptance gates; none is
registered or live-ready. See `EXIT_RESEARCH.md`.

## 5. Gold & Oil
Kept independent from crypto. Actual Gate and Binance XAU/CL perpetual
contracts were tested on 4h bars: XAU +10.1R/+8.8R and CL +5.0R/+4.0R across
the two venues. Both remain PAPER_ONLY; small samples and rollover/session risk
are not yet forward-proven. No spot/tokenized proxy is substituted for an oil
derivative. See `GOLD_OIL_RESEARCH.md`.

## 6. Architecture and safety
Common interfaces remain: market data, strategy registration, signal creation,
risk validation, execution, management, reporting, lifecycle and monitoring.
No router is added without portfolio evidence. No merge to `main`, deployment,
live promotion or real-money order without explicit owner approval.

## 7. Acceptance gates
Positive net OOS expectancy, costs+funding included, PF preferably >= 1.5,
defined-risk drawdown <= 10–15 % at the chosen budget, stability across
chronological halves/regimes, sufficient observations, doubled-cost survival,
parameter-neighbour robustness, adverse execution checks, accounting identity,
and operational reliability. A candidate failing any gate is rejected or kept
paper-only; no profitability is fabricated.

## 8. Current blockers
Authenticated testnet keys, production VPS/SSH, real production fills, external
penetration test and human pixel-level UI review are BLOCKED. MariaDB 10.11
staging and public real-client verification are complete.


## 9. Latest evidence (2026-12-04)
- `EXIT_RESEARCH.md` — real stops, strategy-specific exits, benchmarks.
- `ADAPTIVE_EXTENDED_VALIDATION.md` — Adaptive/Pro family paper-only.
- `GOLD_OIL_RESEARCH.md` — actual Gate + Binance XAU/CL.
- `SD_UNIFIED_FAILURE_ANALYSIS.md` — down-regime redesign rejected.
- `extended_dataset_manifest.json` — 20 Binance × 12,005 and 20 Gate × 9,005
  bars, 0 gaps/duplicates, onboarding dates, survivorship limitation.
- Full suite **1147 passed / 0 skipped / 0 failed / 31 subtests**.

## 10. V3.1 evidence (2026-12-04)
- `RISK_PROFILES.md` — versioned budgets; production 3 %/effective 3 slots is
  now visibly distinct from the 2 % research baseline, and one mislabelled
  run was corrected (production 12k −16.95 %/DD 17.34 %).
- `HOLDOUT_REPORT.md` §6 — genuine walk-forward on 12 unseen instruments;
  fold 1 negative in all profiles → not a pass.
- `SD_REJECTION_RESEARCH.md` — confirmed rejection after tap is negative on
  both venues; REJECTED.
- `MIN_ORDER_AUDIT.md` — small-account minimum-order limits quantified.
- `adaptive_walkforward_unseen.json`, `sd_rejection_*.json`,
  `min_order_audit.json`, `adaptive_root_*.json` in
  `research_artifact_hashes.txt`.
- Full suite **1166 passed / 0 skipped / 0 failed / 31 subtests**.
