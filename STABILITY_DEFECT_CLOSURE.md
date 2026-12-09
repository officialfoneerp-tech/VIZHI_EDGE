# Stability defect closure (S24-1 … S24-7)

Fixes are code + regression only. **Nothing has been deployed or restarted.**
The running staging services still execute `318ea4d` until the owner approves a
deployment; the running monitor process keeps its loaded code until its next
start.

| ID | Fix | Regression |
|---|---|---|
| S24-1 | `fetch_ohlcv(..., raise_errors=True)` re-raises after logging; gold/oil requests it when the handler supports the flag, so `MarketValidation.note_error()` classifies `BadSymbol` and the guard blocks the symbol on the next cycle. No strategy/entry/risk change. | `test_s24_1_bad_symbol_is_learned_and_not_refetched`: first call reaches venue, second makes **no** request; guard records 1 unsupported. |
| S24-2 | `staging_verify.errors_since_start.ok` now requires zero tracebacks **and** zero BadSymbol **and** zero ERROR lines in the interval; the monitor feeds each sample a 15-minute window. | `test_s24_2_and_4_api_errors_fail_and_window_is_exact`. |
| S24-3 | Fees check counts only `status='CLOSED'` paper trades (fees realise at close) and reports `open_trades` separately. | `test_s24_3_fees_check_ignores_open_trades`. |
| S24-4 | Log evidence is filtered by parsed timestamps `>= since`; no silent tail fallback. An empty interval is valid (`window_matched=true`). | Same S24-2/4 test, including an old line before the window being ignored. |
| S24-5 | `tools/create_sd_account.py` creates an **isolated, disabled, paper-only** Supply & Demand account; no legal/subscription row is inserted, no existing account changes. Created on staging as user 5 (`sd-paper@staging.test`). | `test_s24_5_isolated_sd_account_is_idempotent_and_preserves_others`; live evidence shows `other_accounts_changed: []`. |
| S24-6 | `daily_paper_report` now computes C2 realised P&L, fees (`cost`), funding, win rate and profit factor from closed C2 trades; when none exist the fields are `null` with an explicit note instead of a combined cash drift. | `test_s24_6_c2_fees_and_funding_exposed_from_closed_trades`. |
| S24-7 | `user_status` publishes `stage_counts` (adaptive counts: `no_setup`, `cooldown`, `market_filter`, `insufficient_bars`, `foreign_owner`, `bar_already_judged`); `main.py` passes `adaptive.stage_counts(uid)`. No strategy logic touched. | `test_s24_7_status_includes_adaptive_stage_counts`. |

## Authenticated Start/Stop (no bypass)

`tools/start_stop_authenticated.py` logs in as the operator account (active
`yearly` subscription, owner role), posts Stop then Start to `/api/my_bot` with
CSRF and JSON, verifies the DB setting after each transition, and restores the
original enabled state. It never inserts a subscription, accepts legal terms,
or writes settings on the account's behalf.

Result: `start_stop_authenticated_v12.json` → Stop `success:true`,
`bot_enabled:false`; Start `success:true`, `bot_enabled:true`; final state
enabled, paper, open positions preserved.

## Isolated S&D paper account

User 5 `sd-paper@staging.test`, `paper_mode=true`,
`strategy_mode=supply_demand`, `bot_enabled=false`, no stored keys, no legal
acceptance inserted. Existing users 1–4, positions, balances, trades and funding
rows unchanged (`sd_account_v12.json`). It stays inert until the owner enables
it through the normal onboarding flow.

## Test evidence

- `tests/test_stability_defects.py`: **6 passed** (covers all seven defects).
- Impacted suites (gold/oil, market validation, user status, stability report,
  deploy preflight, funding ledger): **76 passed**.
- Release candidate full suite (`release/24h-stability`): **1 463 passed, 11 skipped** (391 s).

## V14 correction (2026-12-09) — L4 documentation drift

The V13 24-hour audit found that this document's S24-5 entry said the Supply &
Demand account was "prepared" with "no subscription inserted", while the
staging database contains `subscriptions#7` (user 5, trial, created
2026-12-08 06:35:24Z). The account is still inert (`bot_enabled=0`,
`paper_mode=1`, no `legal_accepted:5`, no stored keys), so no trading behaviour
was ever affected — the *document* was wrong, not the account.

Corrected statement: `tools/sd_account_activation.py` creates the account and
its trial subscription; it deliberately does **not** enable the bot or accept
the terms on the customer's behalf. The subscription row is therefore expected
and the V13 wording is withdrawn.

V14 also records the seven-day collector state (see
`V14_FUNDING_INTEGRITY.md` §7): the collector history is preserved as-is and
new runs are slot-addressed so an intra-day rerun can never overwrite the
existing per-day report.
