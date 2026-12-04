# RISK AUDIT — controls, defaults and gaps

Audited code: `main.py` (dispatch/SAFE), `core/supply_demand.py` (sizing,
brackets, caps, paper), `core/user_runtime.py` (reconciliation, daily limits),
`core/exchange_handler.py` / `core/gateio_handler.py` (orders), `config.yaml`.

## 1. What is enforced, and where

| Control | Rule in the code | Test evidence |
|---|---|---|
| Per-trade risk | `risk_per_trade_percent` × start-of-day wallet / stop distance; account value overrides for S&D, 0.1–5 % accepted, anything else ignored (strategy default). | `test_risk_guards`, sizing tests |
| Margin per trade | Notional ≤ `max_margin_per_trade_pct` × available × leverage; a too-big signal is taken **smaller**, never larger. | `fit_notional_to_margin` tests |
| Total margin | Sum over open + resting ≤ `max_margin_utilization_pct`, with `margin_reserve_pct`. | margin-policy tests |
| Open slots | `slots_within_total_risk`: min(`max_open_trades`, `max_total_stop_risk_pct // risk_pct`). Shipped: min(5, 10//3) = **3**. | `test_slots_*` |
| All-stops-at-once loss | ≤ `max_total_stop_risk_pct` (10 %) of equity; the slot cap is derived from it and the per-trade cap is applied to each entry. | `test_risk_guards` |
| Same-side correlation | `max_same_side_positions` (null = half the slots, ≥ 2); counted over open **and** same-cycle accepted entries. | `test_third_short_is_capped`, same-side cycle test |
| Daily loss limit | Real-money realized PnL today vs `daily_loss_limit_percent` of day-start equity; holds **entries only**, fails closed if it cannot compute. | `test_all_losses_trip`, `test_bad_data_fails_open` |
| Losing streak | Last N real closes all losses; courtesy brake, fails open. | `test_short_history_does_not_trip` etc. |
| Peak drawdown | Peak-to-trough realized equity ≥ `max_drawdown_percent` (15 %); holds entries only, per-strategy for paper, fails closed if unreadable. | `test_drawdown_guard` (5 tests) |
| Stale data / unreadable account | Reconciliation failure clears `can_enter` for the cycle, management continues. | `test_engine_loop_safety`, reconciliation tests |
| Exchange-side stop | Stop placed and **verified** before the position is considered protected; failure → emergency flatten + SAFE. | `test_live_safety` (fill then SL fails, SL cancel failure, orphan size) |
| Break-even | One key (`risk.breakeven_at_r`), paper and live. New stop placed **before** the old is cancelled; a failed cancel keeps both and retries. | `test_sd_live_breakeven`, `test_review_fixes` |
| Kill switch | Platform `bot_state` + per-account `bot_enabled`; `/api/control`, `/api/set_mode`; SAFE mode latches until `/resume`. | dashboard/security tests |
| Duplicate orders | `entry_client_id(trade_id)`; adoption/ambiguity rules; an unmatched same-side limit is never cancelled on a guess. | `test_live_entry_safety` |
| Restart recovery | Rows written before orders; hydrate zone fills/cooldowns from DB; half-finished break-even finished next cycle. | restart/incident tests |
| Paper/live isolation | Every real query `REAL_ONLY`; `is_paper` per row; mode switch blocked while the mode’s book is open. | `test_paper_*`, `test_security_scoping` |
| Liquidation buffer | Stop must sit within `1 − liq_stop_buffer` of estimated liquidation; far stops are held. | `test_far_stop_inside_liq_buffer_is_held` |
| Trade-through fills | Paper fills only when price trades through the level; a bar that already ran the stop is not taken. | `test_sd_fill_or_cancel` |

## 2. Shipped risk defaults (`config.yaml`)
```
risk_per_trade_percent: 3.0      max_open_trades: 5       -> 3 effective slots
max_margin_per_trade_pct: 30     max_margin_utilization_pct: 80 (config)
max_total_stop_risk_pct: 10      daily_loss_limit_percent: 10
max_drawdown_percent: 15
leverage: 10x isolated           max_stop_loss_percent: 5
breakeven_at_r: 0                max_same_side_positions: null -> 3
```

## 3. Verified boundaries
- Disabling entries (`can_enter=False`) never stops:
  settlement of closed positions, stop re-placement, TTL cancellation, or
  management of open positions — the branches run management **before**
  consulting `can_enter`.
- An unreadable exchange holds entries for the cycle but does **not** latch
  SAFE (a 429/network blip must not require `/resume`); an orphan position or
  order **does** latch SAFE.
- A paper account is never orphan-checked against a real exchange account.
- A real account with no API key can still be administered but cannot enter.

## 4. Findings
| ID | Finding | Severity | Status |
|---|---|---|---|
| R1 | No martingale / averaging / risk escalation exists | — | verified absent |
| R2 | Real exchange-side stop cancellation/partial-fill path cannot be exercised without testnet keys | Evidence gap | **BLOCKED** (see REAL_CLIENT_TEST_REPORT) |
| R3 | `supply_demand` V1 is still in `LIVE_ENABLED_STRATEGIES` while the replay is negative | **Release-blocking for real money** | owner decision; recommended off |
| R4 | In-memory login throttle resets on restart | Low (defence in depth) | accepted, documented |

## 5. Verdict
Risk **software** controls are PASS on the code and test evidence. Risk
**policy** for real money is FAIL until V1 is paper-only or a positive forward
record exists. The engine does not escalate risk to recover losses.

## V3.1 — paper/production risk parity (2026-12-04)

Four defects were found and closed. Evidence is in code + tests, and one real
single-cycle paper run (`/tmp/ve-forward-parity/status.json`).

1. **Per-profile brakes.** Paper-forward enforced neither the daily-loss nor
   the peak-drawdown limit, and both guards read the live config. Each book now
   has its own `PaperRiskBook` fed its *profile* limits and its own equity
   curve (`core/paper_risk.py`; tests `test_paper_risk.py`,
   `test_paper_book_isolation.py`). A losing day in one book cannot stop
   another book's entries; unreadable input fails closed.
2. **Leverage and venue constraints.** Paper entries were sized at a 1x
   fallback and ignored the venue's amount step, minimum amount/cost and
   contract size. Paper-forward now passes `margin_leverage_for(exchange)`
   (the same figure the live margin check uses) and per-pair rules read from
   public ccxt market metadata (`core/order_constraints.market_rules_from_ccxt`,
   `apply_order_rules`: floor to step, reject rather than bump). A pair whose
   rules cannot be read is refused (`NO_MARKET_RULES`) instead of filled
   blindly.
3. **No silent production fallback.** `production_profile()` now raises
   `RiskConfigError` when the risk section or any required budget
   (`risk_per_trade_percent`, `max_open_trades`, `max_total_stop_risk_pct`,
   `max_drawdown_percent`, `daily_loss_limit_percent`) is missing or unusable.
   The old code substituted 2 %/5/10 %/15 %/10 %.
4. **Isolation verified.** Real run, 3 pairs, 1 cycle: three books, one
   equity each (100.00), own pending count, own `risk_state`, leverage 10x,
   venue rules resolved 3/3.

Behavior when a brake fires is unchanged: only NEW entries are held; existing
positions and resting orders are still managed.
