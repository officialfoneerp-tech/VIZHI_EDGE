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
Frozen baseline remains the benchmark. Research focuses on leader dependency,
ADX regime, instrument-specific conditions, liquidity/relative volume,
breakout/retest quality, volatility, fill quality and portfolio correlation.
No filter is loosened to manufacture frequency. Adaptive stays PAPER_TEST until
a completed forward record and owner approval.

## 4. VIZHI Momentum (M1/M2/M3)
Bounded, pre-registered rules evaluated on 8 cached Gate.io 1h pairs over 5,000
bars with 0.07 %/side + funding, next-bar-open entry and fixed 24-bar hold.
M1 = time-series momentum; M2 = cross-sectional long/short; M3 = M2 ranking
filtered by own momentum. Results in `MOMENTUM_RESEARCH.md`; none passes the
acceptance gates, so **no momentum strategy is registered or live-ready**.

## 5. Gold & Oil
Kept independent from crypto. Current engines remain paper-only. Contract
identity, sessions, funding/settlement, gaps, liquidity, precision, minimum
notional and rollover risk are recorded in `STRATEGY_DISPOSITION.md` and the
commodity lab evidence. No spot/tokenized proxy is substituted for a derivative
contract without an explicit contract note.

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
