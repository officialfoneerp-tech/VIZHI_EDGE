# PORTFOLIO RISK REPORT

Date: 2026-12-04 · real-money entries disabled from this work

## 1. Enforced in code
| Control | Shipped value / rule | Evidence |
|---|---|---|
| Per-trade risk | 3 % of equity, capped by stop distance | sizing tests |
| Open slots | min(5, 10 % total stop risk / 3 %) = **3 effective** | `test_slots_*` |
| All stops at once | ≤ 10 % of equity; slot cap derived from it | `test_risk_guards` |
| Margin per trade | ≤ 30 % of available × leverage; too-big signal sized **down**, never up | `fit_notional_to_margin` |
| Total margin | open + resting ≤ 80 % with 5 % reserve | margin-policy tests |
| Same-side exposure | `max_same_side_positions` null → half slots (3) | `test_third_short_is_capped` |
| Daily loss | real realized today ≥ 10 % → entries held; fails closed | `test_all_losses_trip`, `test_bad_data_fails_open` |
| Peak drawdown | realized peak-to-trough ≥ 15 % → entries held; fails closed | `test_drawdown_guard` (5) |
| Losing streak | optional courtesy hold; fails open | streak tests |
| Liquidation | stop must sit inside `1 − liq_stop_buffer` of estimated liquidation | `test_far_stop_inside_liq_buffer_is_held` |
| Kill switch | platform `bot_state` + per-account `bot_enabled`; SAFE latches until `/resume` | dashboard/security tests |
| Stale data/connectivity | reconciliation failure holds entries; management continues | `test_engine_loop_safety` |
| Protective orders | stop placed and verified before position is considered protected; failure → flatten + SAFE | `test_live_safety` |
| Restart | rows written before orders; fills/cooldowns hydrated; half-finished BE finished next cycle | restart/incident tests |
| Isolation | every real query `REAL_ONLY`; cross-user tests | `test_security_scoping` |

## 2. Capital-constrained portfolio simulation
`tools/portfolio_sim.py` (real `slots_within_total_risk`, real
`fit_notional_to_margin`, same-side cap, $10 start, 10x isolated, mark-to-market
equity and per-observation drawdown). Results: Adaptive only **+139.66 % /
DD −12.72 %**; S&D V1 only **−18.23 % / DD −20.01 %**; V1+V2+Adaptive
**+13.50 % / DD −18.33 %** but only 23 executed trades before the drawdown
guard holds 267 signals. Full evidence: `PORTFOLIO_SIMULATION_REPORT.md`.
Adding V1/V2 to Adaptive destroys the edge.

## 3. Load / concurrency
250 accounts × 20 pairs on MariaDB staging: 34 s wall, p95 account cycle
6.87 s, 0 scan errors, 0 failed writes. Practical limit **250 accounts/process**;
shard beyond. See `LOAD_TEST_REPORT.md`.

## 4. Portfolio evidence still missing
- No combined historical portfolio run of Adaptive + gold/oil with correlated
  exposure and shared margin. The crypto portfolio simulator covers V1/V2/
  Adaptive, not gold/oil.
- No cross-exchange shared-margin model.
- No value-at-risk, correlation matrix or simultaneous-shock backtest.
- Drawdown guard is tested in isolation, not yet with deposits/withdrawals and
  multiple open books in one historical run.
- Same-side cap and total-stop-risk cap are unit/integration tested, not
  stress-tested with real multi-exchange fills.

## 5. Verdict
**Per-account risk controls: PASS** (tests cited). **Portfolio-level
optimization: PARTIAL / NOT COMPLETE.** No real-money promotion.
