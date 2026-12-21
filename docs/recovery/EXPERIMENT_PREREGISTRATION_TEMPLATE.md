# Experiment Pre-Registration Template (V22)

**Use before running any new strategy or hypothesis test.** A trial that does
not have an approved copy of this record committed before its results exist is
an unregistered trial and cannot support adoption. The canonical register is
`docs/recovery/STRATEGY_TRIAL_LEDGER.md`; the current deduplicated snapshot is
`research/external_tech/evidence/v22/AUDIT_REGISTER_V22.md` / `.json`.
New research is frozen under V22 **D-V22-05** until the owner approves a
specific pre-registration.

## Required header

| Field | Value |
|---|---|
| Trial ID | `V##-<SHORT-ID>` (unique; add row to ledger first) |
| Date (UTC) | |
| Owner approval | decision ID + date (or `NOT APPROVED — DO NOT RUN`) |
| Pre-registration commit | git commit containing this completed template |
| Status | `PROPOSED` / `APPROVED_TO_RUN` / `RUNNING` / `REJECTED_AT_DEV` / `PASSED_DEV` / `REJECTED_OOS` / `ADOPTED` |
| Parent/family | existing family from audit register, or `NEW` with rationale |
| Cumulative trial count | new trials this cycle / family count after this trial |

## 1. Hypothesis and mechanism

- **Hypothesis:** one falsifiable sentence.
- **Economic/statistical mechanism:** why the edge should exist and who is on
  the other side.
- **What is new versus binding rejections:** cite the rejected family/IDs this
  does **not** re-run. No post-hoc overlays or threshold rescue of rejected
  trials.

## 2. Data and manifest

- **Primary venue/feed:** Binance USD-M (mainnet public data) unless a
  separate venue-native study is approved. Never use staging testnet data as
  strategy evidence.
- **Pairs / symbols:** exact list; venue-native symbol validation required.
- **Window(s):** dev start–end; holdout/unseen left untouched until dev gate
  passes (state explicitly that they are untouched).
- **Manifest:** path to dataset manifest with row counts, SHA-256 hashes,
  coverage and raw-cache location (`/tmp`, never committed).
- **Data-quality gate:** command and result of `tools/v22_data_quality_gate.py`
  (0 missing/duplicate/OHLC violations for required data, or documented
  exclusions).
- **Causality:** join timing proof (signal known at bar close, entry next
  open; synthetic contemporaneous-signal test must show future-return IC ~0).

## 3. Costs and funding

- **Fees:** baseline 0.07 %/side; stress 1× / 2× / 3×.
- **Funding:** settled funding included per venue schedule; fail-closed on
  missing coverage; no zero-funding fallback.
- **Slippage/execution model:** stated explicitly; if intrabar stop/target
  ordering matters, state both bounds or use 1m replay with ambiguous bars and
  gap-through reported.

## 4. Fixed trials and gates

- **Exact trials:** list every variant/parameter set to be run. No additional
  variants after results are seen.
- **Primary metric and gates:** e.g. expectancy R, PF, max DD, trade count,
  fold/regime stability, cost stress. State numeric thresholds **before**
  running.
- **Statistical correction:** number of new trials, family multiplicity,
  BH-FDR q (default q < 0.10 where applicable), DSR/PBO diagnostics where
  meaningful, non-overlapping targets for inference.
- **Portfolio/risk gates (if a risk/diversification claim):** matched total
  risk, calendar-bucket portfolio bootstrap, `P(DD >= limit)` at proposed risk,
  MTM cross-check, realised daily-P&L correlation, sequential monitor with
  stated false-alarm rate. Regime MC is diagnostic only.
- **Holdout/unseen rule:** evaluated once only after dev gates pass; a dev
  failure ends the trial (record measured effect; do not rescue).
- **Kill criteria:** conditions that stop the trial immediately.

## 5. Rollback and safety

- **Files/state touched:** research-only files; no frozen strategy, risk,
  `config.yaml`, paper state, service or live order change.
- **Rollback:** revert the research commit(s); no production impact.
- **Safety declaration:** paper/research only; no real-money orders; no paid
  API/model/credit.

## 6. Results and decision (filled after the run only)

| Field | Value |
|---|---|
| Completed UTC | |
| Raw evidence path(s) | |
| n / win % / expectancy R / PF / total R / max DD | |
| Cost stress 1× / 2× / 3× | |
| Fold/regime stability | |
| Out-of-sample result (if unlocked) | |
| Multiple-testing diagnostics | |
| Decision | `ADOPTED` / `PAPER_ONLY` / `REJECTED_AT_DEV` / `REJECTED_OOS` / `INCONCLUSIVE` |
| Limitations and next trigger | |
