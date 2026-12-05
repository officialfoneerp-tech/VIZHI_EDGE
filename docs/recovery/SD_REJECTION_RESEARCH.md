# S&D CONFIRMED-REJECTION-AFTER-ZONE-TAP — RESEARCH

Date: 2026-12-04 · branch `recovery/production-v2` · research only, not registered

Candidate: `core/supply_demand_rejection.py` (`SupplyDemandRejection`)
Tool: `tools/sd_unified_extended.py --strategy rejection`
Evidence: `sd_rejection_binance_8x3000.json`, `sd_rejection_gate_8x3000.json`
Tests: `tests/test_supply_demand_rejection.py` (5 passed)

## 1. Hypothesis
The rejected V1 / V2 / Unified family all entered when price merely *reached* a
zone edge. The open criticism was that touching a zone says nothing about
whether the zone is being defended. This candidate states a different
economic claim and nothing else:

1. the zone must first be **tapped** (long: low at/below zone top;
   short: high at/above zone bottom);
2. the same bar must **close back out of the zone** against the tap
   (long: close above zone top and above the open; short: close below zone
   bottom and below the open);
3. the close must sit in the rejection end of the bar's range
   (`rejection_wick_fraction = 0.35` of range);
4. entry is that rejection close, with the V2 structure stop/target and the
   unified BOS/score filter unchanged.

Only the entry trigger changed. Zone book, quality score, structure, stops and
costs are the already-tested V2/Unified engine, so the result isolates the
trigger rather than re-tuning the strategy.

## 2. Run
8 default USDT perps, 1h, 3,000 bars, 0.07 %/side plus per-trade funding,
independent Binance and Gate datasets (0 gaps, 0 duplicates), complete funding
coverage enforced (`funding_valid=True` on both venues). Portfolio sim is the
real shared-capital engine (mark-to-market, per-trade margin cap, total
stop-risk cap, drawdown and daily-loss holds). `validation_ok=True` both venues.

| Venue | Trades | Expectancy | Total R | PF | Max DD (R) | Win % | Portfolio |
|---|---:|---:|---:|---:|---:|---:|---:|
| Binance 8×3k | 29 | **−0.3549 R** | −10.29 R | **0.345** | −10.83 | 37.9 % | −13.63 % / DD 15.15 % |
| Gate 8×3,000 | 25 | **−0.3166 R** | −7.92 R | **0.409** | −8.85 | 40.0 % | −14.95 % / DD 14.95 % |

Exit mix is balanced (Binance: 14 stops, 15 targets), so the failure is not a
truncated-sample artefact where every trade stopped out. The trigger selects
bars whose close is already extended; the structure target is then too close
relative to the remaining risk.

## 3. Pre-registered screen
| Gate | Required | Result |
|---|---|---|
| Positive net expectancy (fees + funding) | yes | **no** (−0.355 / −0.317 R) |
| PF ≥ 1.5 | yes | **no** (0.345 / 0.409) |
| Positive in both chronological halves | yes | **no** (both halves negative) |
| Enough observations | ≥ 30 | borderline (29 / 25) |
| Survives doubled costs | yes | **no** (already negative at 1×) |
| Venue-independent | yes | **no** — both venues negative, so consistently bad |
| Parameter-neighbour robustness | yes | not reached; base case fails |

## 4. Verdict
**REJECTED.** Confirming the rejection after the tap makes S&D materially
*worse* than the plain touch entry (Unified was +0.048 R on 8p×5k; this is
−0.355 R on 8p×3k), and it fails identically on both venues rather than
flipping sign. That is a consistent negative result, not an unstable one, and
there is no basis to promote, register or paper-forward it.

The module stays in the tree as documented research code with tests, exactly
as the other rejected candidates (momentum M1/M2/M3/H4/H5, trend continuation,
Unified down-regime) were kept so the result is reproducible and cannot be
re-proposed as "untested".

## 5. Limitation
3,000 bars ≈ 4 months, one flat TP/SL geometry (3 % / 6 % lab defaults are not
used here; the V2 structure stop applies) and no forward record. A broader
wick-fraction sweep was deliberately **not** run: searching the trigger
parameter after the base case failed would be exactly the post-hoc tuning the
acceptance rules forbid. If this hypothesis is revisited, it needs a new
pre-registered variant with a stated reason, on the 12,000-bar dataset.
