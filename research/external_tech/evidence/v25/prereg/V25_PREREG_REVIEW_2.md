# V25 Pre-Registration — Independent Re-Review After Required Changes

**Reviewer:** independent (GLM 5.3 Flash via authenticated native `free-pi-cli`)
**Date of review:** inside isolated directory `/home/ubuntu/vizhi-autonomous/v25/prereg_review2/work`
**Files reviewed (all files present in this directory):** `TASK.md`, `SOURCE_PACK.md`,
`CANDIDATES_V25.md`, `CANDIDATES_V25.json`, `V25_COMMON_PROTOCOL.md`,
`V25-H1_SESSION_MOMENTUM_PREREGISTRATION.md`, `V25-H2_XS_FUNDING_CARRY_PREREGISTRATION.md`,
`V25-H3_VOLSHOCK_REVERSAL_PREREGISTRATION.md`, `UNIVERSE_AUDIT_V25.json`,
plus `PREVIOUS_REVIEW.md` (the prior REJECT with 15 required changes).

**Data-integrity confirmation:** No market, kline, funding, ticker or other evaluation
data was fetched or analysed. No network/server tool was used. No existing file in this
directory was modified or deleted; this review is the only file written. All findings
derive solely from local reads of the documents listed above.

---

## VERDICT: REJECT

Twelve of the fifteen required changes are fully and correctly resolved. However, three
required changes (2, 3 and 6) were applied to the authoritative documents but **left
stale, contradicting text inside `CANDIDATES_V25.json`**, so the committed record would
still contain the exact contradictions the prior review ordered removed: a residual
"22-settlement signal window" claim, a residual `2026-12-21` BUY_HOLD exit for H2, and
three residual "DSR >= 0.95 with N=3" gate lines contradicting the locked
`n_trials=110`. These are mechanical deletions/corrections in one file; no new research
is needed. They must be fixed before the pre-registration commit and any data fetch.

### Status of required changes 1–15 from PREVIOUS_REVIEW.md

1. **Universe contradiction — RESOLVED.** `CANDIDATES_V25.md` §3.1 now declares the
   audited 12-pair universe (`STRK, ONDO, TAO, MEME, XLM, EGLD, ETHFI, LDO, PENDLE,
   JTO, CKB, NOT` USDT perps) as the sole authoritative universe, states that no
   alternative pair list, reserve list or post-hoc replacement exists, and marks the
   Stage R provisional list superseded. `CANDIDATES_V25.json` `validation_universe`
   carries exactly the 12 audited symbols with `"reserve_list": null` and the audit
   citation. All three trial files §2 name the same locked list. The old
   INJUSDT/TIAUSDT/… list and the 12-name reserve list appear nowhere except as the
   quoted defect in `PREVIOUS_REVIEW.md`. No pair overlap ambiguity remains (single
   occurrence of LDO, in the locked list only).
2. **H2 funding-completeness count — PARTIALLY RESOLVED (residual defect R1).** The
   binding statements are now correct and consistent: `V25_COMMON_PROTOCOL.md` §2
   (≥1 settled event in every 8h grid bucket over each interval), `CANDIDATES_V25.md`
   §5 rules 1–2 and risk (vi) ("21 buckets"), the H2 trial file §3 rule 2 ("exactly 21
   contiguous 8h grid buckets", dynamic 1h/4h/8h events all included, no fixed event
   count), and `CANDIDATES_V25.json` `fixed_rule.signal`. **However**
   `CANDIDATES_V25.json` line 258 (H2 `risks`) still reads "22-settlement signal
   window and 21-settlement holding period require 100% funding completeness". The
   "22-settlement signal window" is the unsatisfiable count the prior review ordered
   removed; it contradicts the 21-bucket rule stated in the same JSON object four
   fields earlier. Required change 2 explicitly said "replace every '22 expected
   settlements'". Not fully applied.
3. **Evaluation window / benchmark exits — PARTIALLY RESOLVED (residual defect R2).**
   The window is now unified everywhere as `2025-01-06T00:00:00Z` through
   `2026-12-22T00:00:00Z`, 715 daily UTC buckets (2025-01-06..2026-12-21 inclusive),
   cutoff `2026-12-22T00:00:00Z` — including `CANDIDATES_V25.md` §3.2, the JSON
   `evaluation_window` block, all three trial files, and the H3 event-exit bound
   (`exit open <= 2026-12-22T00:00Z` in both MD and JSON). BUY_HOLD exits at
   `2026-12-22T00:00Z open` in `CANDIDATES_V25.md` §4/§5/§6, both trial files, and the
   JSON's H1 and H3 BUY_HOLD benchmark definitions. **However** the JSON's H2
   BUY_HOLD benchmark (line 205) still reads "exit 2026-12-21 00:00 UTC open" — the
   exact off-by-one required change 3 ordered removed. A one-day-shorter BUY_HOLD
   hold changes the benchmark daily stream (extra/missing day of price return, one
   funding settlement at 2026-12-21 00:00 vs 2026-12-22, final fee timing), which is
   an input to G7's "strictly > every fixed benchmark Sharpe". Not fully applied.
4. **G7 bootstrap definition — RESOLVED.** All documents now state the identical
   calendar-day **stationary** block bootstrap: 5,000 runs, seed `20260101`,
   `E_t = 1 + cumsum(r_resampled)`, `P(maxDD >= 15%) <= 0.10` at 1x gross, report
   `P(DD >= 10%)` (protocol §4 G7; `CANDIDATES_V25.md` §3.3 G7; JSON `common_gates`
   G7; H1/H2/H3 files G7). The i.i.d. "10,000 resamples with replacement, seed
   20260101" variant appears nowhere outside `PREVIOUS_REVIEW.md`.
5. **Block-length rule pinned — RESOLVED.** The estimator is now specified exactly and
   identically in protocol G7, MD G7 and JSON G7:
   `tools/mc_robustness.py::optimal_block_length(r_d)['stationary']`, Politis–White
   2004 flat-top lag-window automatic block length, c=2 stationary variant, capped at
   `min(3*sqrt(n), n/3)`, inputs the 715 daily returns, fallback fixed 5.0 days if the
   estimator raises or fewer than 10 nonzero daily returns, resampling via
   `stationary_bootstrap_indices` (Politis–Romano geometric). Reproducible from the
   pre-registration text alone.
6. **DSR trial count — PARTIALLY RESOLVED (residual defect R3).** The binding
   definitions are correct and consistent: protocol G8 (`n_trials=110`, empirical
   trial-Sharpe variance from exactly the 7 named streams `V25-H1`, `V25-H2`,
   `V25-H3`, `BUY_HOLD`, `ALWAYS_LONG_SESSION`, `STATIC_LS`, `CONTINUATION`, with the
   conservative-variance DSR demoted to diagnostic),
   `CANDIDATES_V25.md` §3.3 G8 (identical, 7 streams enumerated), the JSON
   `common_gates` G8 (`n_trials=110`, same 7 streams), and H2/H3 G8 ("n_trials=110
   and the seven named trial-Sharpe streams"). **However** the JSON's three
   per-hypothesis `gates` arrays (lines 126, 220, 311) still read "DSR >= 0.95 with
   N=3" — the inflated trial count the prior review ordered replaced everywhere.
   N=3 vs N=110 materially changes the DSR verdict, so both statements cannot bind.
   Not fully applied.
7. **PBO definition — RESOLVED.** The only PBO definition anywhere is the protocol's
   cross-candidate CSCV: S=8 contiguous daily blocks, all C(8,4)=70 IS/OOS splits,
   IS-best candidate by daily Sharpe (ties by hypothesis ID ascending), failure if its
   OOS Sharpe is below the cross-candidate median OOS Sharpe of the 3 candidates,
   `PBO = failures/70 <= 0.20`. Stated verbatim in protocol G8, `CANDIDATES_V25.md`
   G8, JSON `common_gates` G8, and referenced as "exactly as defined in protocol G8"
   in H1/H2/H3 G8. The per-hypothesis JSON shorthand "PBO <= 0.20 CSCV S=8" points to
   the same single gate and states no second definition; no per-stream CSCV variant
   remains.
8. **Gap tolerance — RESOLVED.** The ≤1.0% required-bar gap tolerance is gone. G1
   reads zero missing 1h bars / zero missing funding buckets, fail-closed, in the
   protocol §2, `CANDIDATES_V25.md` G1, JSON G1, and all three trial files; H1 rule 1
   and the JSON H1 `fallback_on_missing_data` route any missing required bar to G1
   failure with no skip-and-continue fallback (the only "skip-and-log" strings left
   are negations: "no skip-and-log fallback").
9. **H2 invalid week — RESOLVED.** The trial-continuation fallback is gone. H2 trial
   file §3 rule 3 and `CANDIDATES_V25.md` §5 rule 4 now both state: invalid signal
   week ⇒ G1 fails ⇒ hypothesis rejected (fail-closed, no partial cross-section, no
   flat fallback); the JSON `invalid_signal_action` says the same.
10. **PnL attribution — RESOLVED.** `V25_COMMON_PROTOCOL.md` §6 now defines the hourly
    bar engine, the weekly H2 engine, component-to-UTC-date attribution with the
    final-boundary rule (events at `2026-12-22T00:00Z` assigned to bucket
    2026-12-21), pair-level attribution (price + funding − own turnover fee), and
    long/short-leg attribution; H1 G5, H2 G5/G6 and H3 G5 all reference §6 with the
    same rule restated.
11. **Daily return / NAV equations — RESOLVED.** Protocol §6 gives the linear fixed
    base (`Nav_t = 1 + sum_{u<=t} daily_pnl_u`), `r_d = daily_pnl_d` as fraction of
    initial notional, the exact intra-bar open-to-close return plus close-to-open gap
    on old weights, fee charging at the bar open of the weight change, funding applied
    at settlement timestamps to pre-change weights, a worked H1 single-trade example,
    and the H2 weekly engine with the 102-period count (verified: Mondays
    2025-01-06..2026-12-14 inclusive = 102). Sufficient for ±0.5 pp clean-room parity.
12. **NO_TRADE Sharpe — RESOLVED.** Protocol §6 and G7 state explicitly that
    NO_TRADE daily returns and every PnL component are exactly 0 and its Sharpe is
    defined as 0 for gate purposes; JSON G7 and the trial files agree.
13. **Volume-ranking limitation disclosure — RESOLVED.** Protocol §1 carries the
    binding disclosure: 24h quote-volume ticker at `2026-12-23T10:00Z` was the only
    market statistic consulted (covering only the final 24h before selection, ending
    one day after the evaluation window end), no evaluation-window bar/return/funding
    value was consulted, the ranking rule was fixed before any kline/funding fetch,
    and no pair may be replaced after data is seen; it also names the interaction
    with H3's lower-activity-pair rationale. Mirrored in `CANDIDATES_V25.md` §3.1 and
    the JSON `remaining_limitations`. (The `PREREGISTRATION_COMMIT.json` record does
    not yet exist by design — it is created at commit; the protocol text is declared
    binding so the disclosure will carry into it.)
14. **H2 pair fee attribution — RESOLVED.** H2 G6 and protocol §6 fix the exact
    formula: pair PnL = Σ price contribution `w_i * price_return_i` + funding
    `-w_i * rate_i` − its own turnover fee `0.0007 * |w_new_i - w_old_i|` at every
    rebalance including the final exit fee; long/short legs sum the same per-pair
    weekly contributions by sign of `w_i`. Deterministic; the 35% concentration gate
    is now reproducible.
15. **Minor cleanups — RESOLVED.** (a) H1 missing-bar handling is fail-closed G1 in
    both `CANDIDATES_V25.md` §4 and the H1 trial file §3 rule 1. (b) The G8 p-value
    bootstrap is named "stationary block-bootstrap" in MD, JSON and protocol, with
    centered returns, seed `20260102`, fixed block length 5 days and
    `p = (1 + #{boot_mean >= obs_mean}) / 10001`. (c) Run counts are consistent:
    "5,000 runs" appears only in G7 contexts (protocol, MD, JSON) and "10,000
    resamples" only in G8 p-value contexts (protocol, MD, JSON); no cross-usage
    remains anywhere.

### Re-check of the specific items in the re-review task

- **Single locked universe; no alternative pairs/reserve lists:** confirmed (change 1).
- **H2 21-bucket rule and fail-closed invalid week:** confirmed in all binding
  documents; only the stale JSON risk bullet R1 remains (change 2).
- **Unified window / 715 daily buckets / benchmark exits:** confirmed except JSON H2
  BUY_HOLD exit R2 (change 3).
- **Single stationary block-bootstrap G7 definition and exact block-length function:**
  confirmed (changes 4, 5).
- **DSR n_trials=110 and 7 named streams:** confirmed in binding documents; residual
  "N=3" lines R3 (change 6).
- **Single cross-candidate CSCV PBO definition:** confirmed (change 7).
- **Zero gap tolerance:** confirmed (change 8).
- **Explicit daily PnL/NAV equations and attribution:** confirmed (changes 10, 11).
- **H2 pair fee attribution:** confirmed (change 14).
- **NO_TRADE Sharpe = 0:** confirmed (change 12).
- **Volume-ranking limitation disclosure:** confirmed (change 13).
- **Consistent bootstrap run counts (5,000 risk / 10,000 p-value):** confirmed
  (change 15c).
- **Causal bar/decision/entry ordering:** confirmed again. Bar stamped `t` covers
  `[t, t+1h)` and is known only at `t+1h`; all features use closed bars. H1: signal
  at 01:00 after the 00:00 bar closes, entry 22 hours later at 23:00, exit at next
  00:00. H2: decision Monday 01:00 after the 00:00–01:00 bar closes and after all
  funding through Monday 00:00 is settled; signal window
  `[prev Monday 00:00Z, current Monday 00:00Z)` ends strictly before the decision;
  entry Monday 02:00 (one full hour after decision). H3: event on closed bar `t`
  known at `t+1h`; `sigma_t`/`M_t` use only the 30 bars strictly before `t`
  (31 prior closes / 30 prior volume bars); entry at open `t+1` coincident with the
  signal bar's close; last-day events bounded by the 2026-12-22T00:00Z exit. All
  lookahead-free and mutually consistent.
- **Funding inclusivity:** confirmed identical everywhere: all settled events with
  `entry_ms < funding_ts <= exit_ms`, cash flow `-w * rate` on the signed weight held
  at the settlement, exit-boundary settlement included fail-closed, dynamic 1h/4h/8h
  intervals handled via actual settled records, no assumed 8h schedule, no
  zero-funding fallback.
- **Benchmark definitions:** confirmed fixed and side-information-free: NO_TRADE
  (flat 0, Sharpe defined 0); BUY_HOLD equal-weight 12 pairs, entry 2025-01-06 00:00Z
  open, exit 2026-12-22T00:00Z open, 7 bps/side, all settled funding (except residual
  R2 in the JSON H2 block); per-trial active benchmarks ALWAYS_LONG_SESSION (H1),
  STATIC_LS (H2, legs correctly enumerated alphabetically: long CKB, EGLD, ETHFI,
  JTO, LDO, MEME; short NOT, ONDO, PENDLE, STRK, TAO, XLM), CONTINUATION (H3,
  identical events/sizing/cooldown/cap/costs, shock direction).
- **Gate strictness and no tuning path:** confirmed. G1–G10 are unchanged in
  strictness from the prior review's assessment (net expectancy > 0 portfolio and
  per-trade/per-week; PF >= 1.10; 2x/3x stress net > 0 and PF > 1.00 on identical
  fixed trades; both halves > 0; >=5/8 quarters positive with <=50% max-quarter
  share; side/leg subsets positive with >=20% share; >=100 trades H1/H3, >=40 weeks
  H2 against 102 available; <=35% single-pair concentration; Sharpe strictly above
  every named benchmark; P(maxDD>=15%) <= 0.10 with P(DD>=10%) reported; BH-FDR
  q=0.10 with BH-adjusted p <= 0.10; DSR >= 0.95 at n_trials=110; PBO <= 0.20;
  clean-room reproduction exact counts and ±0.5 pp net/funding; G10 voids the test on
  any threshold change with honest-failure termination). No parameter grid, sweep or
  result-driven tuning path exists in any document; each rule has exactly one
  variant.
- **No new contradiction introduced:** the reconciliation header in
  `CANDIDATES_V25.md`, the `"stage": "V25-R (reconciled…)"` marker and the new
  protocol §6 are internally consistent with the trial files; no new defect was found
  beyond the three residuals below.

### Remaining items (numbered; all must be fixed before commit/fetch)

All three are mechanical corrections inside `CANDIDATES_V25.json`; no binding
document needs to change.

1. **R1 — remove the stale "22-settlement signal window" from the H2 `risks` array
   (line 258).** Replace with the binding 21-bucket rule, e.g. "21 8h grid buckets in
   the 7-day signal window and 21 buckets in each 7-day hold require 100% funding
   completeness (>=1 settled event per 8h bucket); dynamic funding intervals must be
   handled from actual settled records." This contradicts the 21-bucket rule stated
   in the same JSON object's `fixed_rule.signal` and in the protocol/H2 trial file,
   and is unsatisfiable if implemented literally.
2. **R2 — correct the H2 BUY_HOLD benchmark exit in `CANDIDATES_V25.json` (line 205)
   to `2026-12-22 00:00 UTC open`.** The current "exit 2026-12-21 00:00 UTC open"
   contradicts the unified window/exit in the protocol §2, `CANDIDATES_V25.md` §5,
   the H2 trial file §3 rule 5, and the JSON's own H1/H3 BUY_HOLD definitions, and
   changes the benchmark stream used by G7.
3. **R3 — replace "DSR >= 0.95 with N=3" by "DSR >= 0.95 with n_trials=110" in the
   three per-hypothesis `gates` arrays of `CANDIDATES_V25.json` (lines 126, 220,
   311).** The current text contradicts `n_trials=110` with the 7 named variance
   streams stated in the JSON's own `common_gates` G8, the protocol G8,
   `CANDIDATES_V25.md` G8 and the H2/H3 trial files; N=3 would materially inflate
   DSR and leaves the committed gate ambiguous.

### Process confirmation

- No evaluation, market, kline, funding or ticker data was fetched, fetched-and-
  discarded, or analysed during this review; no data exists in this directory.
- No file outside this directory was accessed; no existing file in this directory was
  modified or deleted. The single file written is `V25_PREREG_REVIEW_2.md`.
- Re-run condition: after R1–R3 are applied (stale "22-settlement" bullet, H2
  BUY_HOLD exit date, three "N=3" DSR lines — all in `CANDIDATES_V25.json` only),
  every one of required changes 1–15 is fully resolved with no remaining or new
  contradiction, and the package is ready to commit and fetch with no further review
  required.

---

**VERDICT: REJECT** — 3 residual defects (R1–R3), all stale text in
`CANDIDATES_V25.json`; no new research required.
