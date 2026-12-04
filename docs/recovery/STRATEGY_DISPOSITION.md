# STRATEGY DISPOSITION

Date: 2026-12-04 · every registered / legacy strategy

| Strategy | Lifecycle | Real-money availability | Evidence | Disposition |
|---|---|---|---|---|
| **Supply & Demand V1** (`supply_demand`) | REJECTED for new real-money entries; legacy positions still managed | Currently owner-switched on; **should be switched off** | 20 pairs: −0.212 R, PF 0.73, DD −42.9 R; 5,000 bars −0.211 R, both halves negative | **REJECT / PAPER_ONLY** |
| **Supply & Demand V2** (`supply_demand_v2`) | REJECTED; saved V2 accounts run V1 | Not offered as a new live strategy | 20 pairs: −0.160 R, PF 0.77; 5,000 bars +0.025 R but halves −0.280/+0.329 | **REJECT / PAPER_ONLY** |
| **Adaptive** (`adaptive`) | VALIDATION / PAPER_TEST | Owner switch exists but evidence does not support live money | 20 pairs +1.040 R, PF 3.35; 5,000 bars +0.983 R; both halves/all regimes positive; forward 0 trades | **PAPER_ONLY until forward-proven** |
| **Adaptive Pro** | Same engine/config family as Adaptive | Pro-gated; no separate live promotion | Adaptive evidence above; Pro plan gate tested | **PAPER_ONLY** |
| **Gold & Oil** (`gold_oil`) | PAPER_TEST | `paper_only: true`, `live_enabled: false` | XAU +10.1 R, CL +5.0 R, PAXG +36.3 R; 19–21 trade perp samples | **PAPER_ONLY** |
| **Trend continuation candidate** (research tool only) | REJECTED | Not registered, not routed | 20 pairs −0.056 R, PF 0.92; 5,000 bars −0.191 R | **REJECT** |
| **Legacy/unknown saved names** | No engine runs them | Never real money | Registry mismatch is logged once; rows are not managed under an unknown engine | **BLOCKED for live** |

## Compatibility rules
- Historical trades are never deleted or relabelled.
- Existing open positions continue to be managed by the engine that owns them,
  even when new entries are blocked.
- A saved `supply_demand_v2` account reads as `supply_demand` (V1); it does not
  silently open V2 trades.
- No strategy is promoted automatically. Approval is an explicit owner action.
- New entries of rejected strategies must stay off; existing protective orders
  are unchanged.

## Current gap
The lifecycle is enforced by code gates (`strategy_allowed`,
`LIVE_OPT_IN_STRATEGIES`, `LIVE_ENABLED_STRATEGIES`, `paper_only`) rather than a
persisted per-strategy state table. A persisted lifecycle registry with
approval timestamps is **not implemented**; it is an owner/architecture
decision. This document is the authoritative disposition until then.
