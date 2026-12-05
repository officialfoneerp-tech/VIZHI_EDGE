# STRATEGY DISPOSITION

Date: 2026-12-04 · every registered / legacy strategy

| Strategy | Lifecycle | Real-money availability | Evidence | Disposition |
|---|---|---|---|---|
| **Supply & Demand V1** (`supply_demand`) | **REJECTED** | Blocked for new real-money entries; existing positions still managed | 20 pairs −0.212 R/PF 0.73; 5k −0.211 R; 9k −0.180 R/PF 0.77; holdout +0.179 R then −0.281 R | **REJECT / PAPER_ONLY** |
| **Supply & Demand V2** (`supply_demand_v2`) | **REJECTED**; saved V2 names route to V1 | Blocked; not offered live | 20 pairs −0.160 R; 5k +0.025 R; 9k −0.181 R/PF 0.73; holdout **−0.245 R** | **REJECT / PAPER_ONLY** |
| **Supply & Demand Unified** (`supply_demand_unified`) | **REJECTED (research)** | Not registered, never routed | 8p5k +0.048R/PF1.08; down-only independent test worse; 8p3k Binance −0.259R/PF0.66, Gate +0.029R/PF1.04; both fail robustness | **REJECT** |
| **Adaptive** (`adaptive`) | **PAPER_TEST** | Blocked until explicit owner promotion to APPROVED_FOR_LIVE | 20p +1.040R/PF3.35; 9k +0.718R/PF2.32; holdout +0.545R/PF1.90; post-R03 extended Binance production −16.94%/DD17.33% vs Gate +89.45%/DD11.34%; forward 0 trades | **PAPER_ONLY / venue-unstable** |
| **Adaptive Pro** | Same engine/config family; no separate executable class | Pro-gated; no separate promotion | Adaptive extended evidence above | **PAPER_ONLY** |
| **Gold & Oil** (`gold_oil`) | **PAPER_TEST** | `paper_only: true`, `live_enabled: false` | Gate XAU +10.1R/PF2.07, Binance XAU +8.8R/PF1.60; Gate CL +5.0R/PF1.40, Binance CL +4.0R/PF1.29; 19–26 trades each | **PAPER_ONLY** |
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


## Extended exit / validation evidence (2026-12-04)
- `docs/recovery/EXIT_RESEARCH.md` — actual OHLC stops, strategy-specific
  exits, strict completeness, funding audit, benchmarks, independent venues.
- `docs/recovery/ADAPTIVE_EXTENDED_VALIDATION.md` + `ADAPTIVE_ROOT_CAUSE.md` —
  Adaptive / Adaptive Pro family paper-only; early risk cluster at 2 % risk,
  0.5 % / 3 slots is a paper-forward candidate only.
- `docs/recovery/GOLD_OIL_RESEARCH.md` — actual Gate and Binance XAU/CL.
- `docs/recovery/SD_UNIFIED_FAILURE_ANALYSIS.md` — down-regime redesign
  rejected on independent data.
- `docs/recovery/MOMENTUM_RESEARCH.md` — final frozen M1/M2/M3/H4/H5 rules.
