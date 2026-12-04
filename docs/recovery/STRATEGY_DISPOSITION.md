# STRATEGY DISPOSITION

Date: 2026-12-04 · every registered / legacy strategy

| Strategy | Lifecycle | Real-money availability | Evidence | Disposition |
|---|---|---|---|---|
| **Supply & Demand V1** (`supply_demand`) | **REJECTED** | Blocked for new real-money entries; existing positions still managed | 20 pairs −0.212 R/PF 0.73; 5k −0.211 R; 9k −0.180 R/PF 0.77; holdout +0.179 R then −0.281 R | **REJECT / PAPER_ONLY** |
| **Supply & Demand V2** (`supply_demand_v2`) | **REJECTED**; saved V2 names route to V1 | Blocked; not offered live | 20 pairs −0.160 R; 5k +0.025 R; 9k −0.181 R/PF 0.73; holdout **−0.245 R** | **REJECT / PAPER_ONLY** |
| **Supply & Demand Unified** (`supply_demand_unified`) | **REJECTED (research)** | Not registered, never routed | 8p 5k: +0.048R/PF 1.08; 1st half −0.035R; doubled cost −0.087R/PF 0.88 | **REJECT** |
| **Adaptive** (`adaptive`) | **PAPER_TEST** | Blocked until an explicit owner promotion to APPROVED_FOR_LIVE | 20p +1.040 R/PF 3.35; 5k +0.983 R; 9k +0.718 R/PF 2.32; doubled cost +0.969 R; bootstrap p05 +0.489; holdout **+0.545 R/PF 1.90**; forward 0 trades | **PAPER_ONLY candidate** |
| **Adaptive Pro** | Same engine/config family | Pro-gated; no separate promotion | Adaptive evidence above; plan gate tested | **PAPER_ONLY** |
| **Gold & Oil** (`gold_oil`) | **PAPER_TEST** | `paper_only: true`, `live_enabled: false` | XAU +10.1 R, CL +5.0 R, PAXG +36.3 R; 19–21 trade perp samples | **PAPER_ONLY** |
| **Trend continuation candidate** | **REJECTED** | Not registered, not routed | 20 pairs −0.056 R/PF 0.92; 5k −0.191 R | **REJECT** |
| **Legacy/unknown saved names** | **LEGACY** / absent | Never real money; rows logged and unmanaged | Registry mismatch logged once | **BLOCKED for live** |

## Compatibility rules
- Historical trades are never deleted or relabelled.
- Existing open positions continue to be managed by the engine that owns them,
  even when new entries are blocked.
- A saved `supply_demand_v2` account routes to V1 (`STRATEGY_ALIASES`); it does
  not silently open V2 trades. The alias is covered by
  `tests/test_legacy_strategy_attribution.py`.
- No strategy is promoted automatically. Promotion needs an admin, a reason,
  and `confirm == strategy`; a saved strategy is only opened for real money in
  `APPROVED_FOR_LIVE`.
- Rejected strategies' new entries stay off; their existing protective orders
  are unchanged.

## Implemented control (was a gap)
`core/strategy_lifecycle.py` stores the registry in DB
`meta.strategy_lifecycle_v1` with state, version, evidence, reason, actor,
timestamp and 20-entry history. The engine reads it **every cycle before a real
entry**. Unknown/unreadable registry fails closed to paper-only defaults.
Admin API: `GET/POST /api/strategy_lifecycle`. Details:
`STRATEGY_LIFECYCLE.md`, tests `tests/test_strategy_lifecycle.py` (8 passed).
