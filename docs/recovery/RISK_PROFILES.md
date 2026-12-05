# VERSIONED RISK PROFILES

Date: 2026-12-04 · `core/risk_profiles.py` · no live change

## 1. Why this exists
Earlier reports said "live defaults (2 %)" while `config.yaml` ships
`risk_per_trade_percent: 3.0`, `max_open_trades: 5`,
`max_total_stop_risk_pct: 10.0`, `max_drawdown_percent: 15.0` and
`daily_loss_limit_percent: 10.0`. Research used a hard-coded 2 % unit and
paper-forward inherited production without saying which budget it ran.

That made three different things share one label. It is now explicit:

| Profile | Risk/trade | Slots | Total stop risk | DD hold | Use |
|---|---:|---:|---:|---:|---|
| `production` (derived from `config.yaml`) | **3.0 %** | 5 | 10 % | 15 % | Live deployment budget; unchanged |
| `adaptive_baseline_v1` | 2.0 % | 5 | 10 % | 15 % | Frozen historical research baseline |
| `adaptive_conservative_v1` | **0.5 %** | **3** | 10 % | 15 % | Paper-forward candidate only |
| `supply_demand_baseline_v1` | 2.0 % | 5 | 10 % | 15 % | Frozen S&D research baseline |

`production` is read from the live config at run time. Research profiles are
immutable; changing one requires a new `*_v2` name. Unknown names fail closed.

## 2. Effective slots
`slots_within_total_risk()` still caps the book by the total-stop-risk budget.
With production 3 % × 5 slots = 15 % offered against a 10 % cap, the effective
slot count is reduced to 3. The conservative profile 0.5 % × 3 = 1.5 %, well
under the 10 % cap, so all 3 slots are available. `baseline 2 % × 5 = 10 %`
exactly meets the cap.

This is why "5 slots" does not mean 15 % stop risk in production. The engine
already enforced it; the research label did not.

## 3. Where each profile is used
- `tools/adaptive_root_cause.py`: production, baseline and conservative are
  reported separately; the old ambiguous "live_defaults" label is gone.
- `tools/paper_forward.py`: three independent paper books —
  `supply_demand` (production), `adaptive_baseline_v1`,
  `adaptive_conservative_v1` — each with its own equity, open count and
  strategy-scoped trade rows.
- `tools/adaptive_walkforward.py`: the same profiles over non-overlapping,
  unseen-pair test windows.
- Live config and live defaults: **not changed**.

## 4. Attribution rule
A paper or replay result must name its profile. Results from different
profiles are never summed into one equity curve, and a strategy-scoped DB row
carries the profile in `strategy`. The status file records
`risk_percent`, `max_open`, `max_total_stop_risk_pct`, equity and open count
per profile.

## 5. A real defect found and fixed
The first version of `tools/adaptive_root_cause.py` still called
`portfolio_kwargs(profile)` **without** the loaded config. `production` then
fell back to its hard-coded defaults and every "production / live defaults"
figure in the earlier reports was in fact the **2 % research baseline**.

Detected by comparing runs: `production_live_defaults` and
`research_baseline_v1` produced *identical* returns on all three datasets,
which is impossible at 3 % vs 2 % risk. Fixed by forwarding the config, with a
regression test (`test_root_cause_tool_passes_config_to_production_scenario`)
that fails if the config is dropped again.

Corrected 12k Binance figures:

| Scenario | Closed | Return | Max DD |
|---|---:|---:|---:|
| production (3 %, effective 3 slots) | 6 | **−16.95 %** | **17.34 %** |
| research baseline (2 %, 5 slots) | 7 | −14.57 % | 15.71 % |
| conservative (0.5 %, 3 slots) | 93 | +10.84 % | 8.34 % |

The correction is material: production is **worse** than the number previously
reported, and its mark-to-market drawdown (17.34 %) exceeds the configured
15 % hold because that hold gates new entries rather than liquidating.

## 6. Verdict
**Risk-configuration inconsistency: RESOLVED, and one mislabelling defect
fixed.** The production config remains the owner's 3 % / 5-slot budget; the
research baseline remains 2 %; the conservative candidate is explicitly
0.5 % / 3 and is not promoted.

## 6. Post-R03 result under each profile
12,000-bar Binance, real Adaptive, corrected leader join:

| Profile | Closed | Return | Max DD |
|---|---:|---:|---:|
| production (3 %, 5) | 6 | **−16.94 %** | 17.33 % |
| research baseline (2 %, 5) | 7 | **−14.58 %** | 15.71 % |
| conservative (0.5 %, 3) | 95 | **+9.62 %** | 8.40 % |

The production budget is worse than the research baseline on this window,
which is exactly the mismatch this module removes. The conservative profile
is positive but post-observation and still loses fold 1 of the unseen
walk-forward; it is not promoted.
