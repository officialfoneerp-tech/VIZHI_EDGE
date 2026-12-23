# V25 Pre-Registration — Final Independent Re-Review (Review 3)

**Reviewer:** independent (GLM 5.3 Flash via authenticated native `free-pi-cli`)
**Date of review:** inside isolated directory
`/home/ubuntu/vizhi-autonomous/v25/prereg_review3/work`
**Files reviewed (all files present in this directory):** `TASK.md`,
`SOURCE_PACK.md`, `CANDIDATES_V25.md`, `CANDIDATES_V25.json`,
`V25_COMMON_PROTOCOL.md`, `V25-H1_SESSION_MOMENTUM_PREREGISTRATION.md`,
`V25-H2_XS_FUNDING_CARRY_PREREGISTRATION.md`,
`V25-H3_VOLSHOCK_REVERSAL_PREREGISTRATION.md`, `UNIVERSE_AUDIT_V25.json`,
`PREVIOUS_REVIEW_1.md`, `PREVIOUS_REVIEW_2.md`.

**Data-integrity confirmation:** No market, kline, funding, ticker or other
evaluation data was fetched, fetched-and-discarded, or analysed. No
network/server tool was used (`web_search`, `docs_lookup`, `look_at_image`,
`generate_image`, `free_pi_usage`, subagent/delegate, `freepi_stack` — none
called). No file outside this directory was accessed. No existing file in this
directory was modified or deleted; the single file written is
`V25_PREREG_REVIEW_3.md`. All findings derive solely from local reads of the
documents listed above plus local `grep`/`find`/`ls` and a local arithmetic
sanity check (calendar counts only, no market data).

---

## VERDICT: PASS

The package is ready to commit and fetch with no required changes. All three
residual defects (R1–R3) from `PREVIOUS_REVIEW_2.md` are fixed in
`CANDIDATES_V25.json`, all fifteen required changes from `PREVIOUS_REVIEW_1.md`
remain resolved, both JSON documents parse, and a full fresh re-check of the
complete pre-registration record found no remaining contradiction, ambiguity,
lookahead, weakened gate, or alternative universe. Two cosmetic, non-blocking
wording observations are recorded at the end; neither affects any rule or gate.

### Verification of the three residual items R1–R3

1. **R1 (stale "22-settlement" bullet) — FIXED.** The H2 `risks` array in
   `CANDIDATES_V25.json` now reads: "21 contiguous 8h grid buckets in the 7-day
   signal window and 21 buckets in the 7-day holding period each require >=1
   settled event (100% funding completeness, fail-closed); dynamic 1h/4h/8h
   settled events handled from actual records." This matches the 21-bucket rule
   in the same JSON object's `fixed_rule.signal`, `CANDIDATES_V25.md` §5 rules
   1–2, `V25_COMMON_PROTOCOL.md` §2, and the H2 trial file §3 rule 2. The
   strings "22-settlement" and "22 expected settlements" now appear only inside
   `PREVIOUS_REVIEW_1.md`, `PREVIOUS_REVIEW_2.md` and `TASK.md` (quoted defects
   and task description), never in any binding pre-registration document.
2. **R2 (H2 BUY_HOLD exit date) — FIXED.** `CANDIDATES_V25.json` H2 `BUY_HOLD`
   now reads "enter 2025-01-06T00:00Z open, exit 2026-12-22T00:00Z open",
   identical to the JSON's own H1/H3 BUY_HOLD definitions, `CANDIDATES_V25.md`
   §5, the H2 trial file §3 rule 5, and protocol §2. The off-by-one
   `2026-12-21 00:00 UTC open` BUY_HOLD exit appears nowhere outside the prior
   review records. The remaining `2026-12-21` mentions in binding documents are
   correct and unrelated: H2's final liquidation at `2026-12-21T02:00Z` (the
   Monday 02:00 exit following the last 2026-12-14 decision, inside the window)
   and the last daily bucket label 2026-12-21.
3. **R3 (three "N=3" DSR gate lines) — FIXED.** All three per-hypothesis
   `gates` arrays in `CANDIDATES_V25.json` (H1, H2, H3) now read "DSR >= 0.95
   using daily returns with n_trials=110 and empirical trial-Sharpe variance
   from exactly the 7 streams (3 candidates, BUY_HOLD, ALWAYS_LONG_SESSION,
   STATIC_LS, CONTINUATION; conservative-variance DSR reported diagnostic
   only)", matching `common_gates.G8`, `V25_COMMON_PROTOCOL.md` G8,
   `CANDIDATES_V25.md` §3.3 G8, and the H2/H3 trial files G8. `n_trials=110`
   occurs in every binding document that states DSR; no "N=3" trial count
   remains anywhere outside the prior review records.

### Fresh re-check of the complete package

- **Single locked universe; no alternative pair list.** `UNIVERSE_AUDIT_V25.json`
  locks exactly 12 pairs (STRK, ONDO, TAO, MEME, XLM, EGLD, ETHFI, LDO, PENDLE,
  JTO, CKB, NOT USDT perps), all TRADING/PERPETUAL/USDT, onboard dates verified
  ≤ 2024-06-01 (latest NOT 2024-05-16), `prior_pair_token_matches: []` for all,
  `no_market_data_fetched: true`, `locked_pair_count: 12`. `CANDIDATES_V25.md`
  §3.1 declares this the sole authoritative universe with no reserve list;
  `CANDIDATES_V25.json` carries the same 12 symbols with `"reserve_list": null`
  and the audit citation; all three trial files §2 name the same list. The old
  INJUSDT/TIAUSDT/… list and any 12-name reserve list appear only as quoted
  defects in the prior-review records.
- **Unified window and counts.** Window `2025-01-06T00:00:00Z` through
  `2026-12-22T00:00:00Z`, cutoff `2026-12-22T00:00:00Z`, 715 daily UTC buckets
  (2025-01-06..2026-12-21 inclusive — arithmetic verified) stated identically
  in protocol §2, `CANDIDATES_V25.md` §3.2, JSON `evaluation_window`, and all
  three trial files. H2's 102 Monday periods (2025-01-06..2026-12-14 inclusive
  — arithmetic verified) match the ≥40-week minimum. G5 halves split
  `2025-12-29T00:00:00Z` and quarters 2025Q1..2026Q4 (8) are consistent
  everywhere.
- **Single statistical definitions.** G7: one calendar-day stationary block
  bootstrap (5,000 runs, seed 20260101, block length
  `tools/mc_robustness.py::optimal_block_length(r_d)['stationary']` —
  Politis–White 2004 flat-top, c=2, cap min(3√n, n/3), fallback 5.0 days if
  estimator raises or <10 nonzero days, `stationary_bootstrap_indices`
  Politis–Romano geometric; `E_t = 1 + cumsum(r_resampled)`; P(maxDD≥15%) ≤
  0.10 at 1x gross; P(DD≥10%) reported) identical in protocol, MD, JSON and all
  three trial files; the i.i.d. "10,000 resamples seed 20260101" variant exists
  nowhere. G8 p-value bootstrap: stationary block bootstrap, centered returns,
  10,000 resamples, seed 20260102, fixed block 5 days,
  `p = (1 + #{boot_mean >= obs_mean}) / 10001` — identical everywhere; run
  counts do not cross over (5,000 only in G7 contexts, 10,000 only in G8
  contexts). DSR: n_trials=110 with the seven named variance streams,
  conservative-variance DSR demoted to diagnostic. PBO: only the cross-candidate
  CSCV definition (S=8 contiguous daily blocks, C(8,4)=70 splits, IS-best
  candidate by daily Sharpe with ties by hypothesis ID ascending, failure if
  its OOS Sharpe is below the cross-candidate median OOS Sharpe of the 3
  candidates, PBO = failures/70 ≤ 0.20) — no per-stream CSCV variant remains.
- **Fail-closed data rules unchanged.** G1: zero missing 1h bars (zero gap
  tolerance), zero duplicates/misaligned/OHLC/NaN/non-positive, ≥1 settled
  funding event in every required 8h bucket, 100% funding completeness for
  held/signal intervals, no lookahead, parity exact, synthetic
  causality/truncation tests. No ≤1.0% gap tolerance anywhere. H1 and H3
  route any missing required bar to G1 failure (the only "skip-and-log" strings
  are negations); H1 skips only zero-return signal days; H3 skips only
  `sigma_t <= 0` events (std cannot be negative, so equivalent to the MD's
  `sigma_t == 0`); H2's invalid signal week fails G1 and rejects the
  hypothesis (no partial cross-section, no flat fallback) in MD §5 rule 4,
  JSON `invalid_signal_action`, and H2 trial file §3 rule 3.
- **Causality re-confirmed.** Bar stamped `t` covers `[t, t+1h)` and is known
  only at `t+1h`; all features use closed bars. H1: signal at 01:00 from the
  closed 00:00 bar, entry 22 hours later at 23:00, exit next 00:00 (trading
  days 2025-01-06..2026-12-20, last exit 2026-12-21T00:00Z, inside the window).
  H2: decision Monday 01:00 after the 00:00–01:00 bar closes and after all
  funding through Monday 00:00 is settled; signal window
  `[prev Monday 00:00Z, current Monday 00:00Z)` ends strictly before the
  decision; entry Monday 02:00 (one full hour after decision). H3: event on
  closed bar `t`, `sigma_t`/`M_t` from the 30 bars strictly before `t`
  (31 prior closes / 30 prior volume bars — consistent), entry at open `t+1`
  coincident with bar `t`'s close (causal: the open price is the first trade at
  that instant), entries ≥ 2025-01-06T01:00Z and exits ≤ 2026-12-22T00:00Z.
  BUY_HOLD enters at the 2025-01-06T00:00Z open (open prices are tradeable at
  the open). No lookahead found anywhere.
- **Funding inclusivity re-confirmed.** Identical everywhere: all settled
  events with `entry_ms < funding_ts <= exit_ms`, cash flow `-w * rate` on the
  signed weight held at settlement, exit-boundary settlement included
  fail-closed, dynamic 1h/4h/8h intervals from actual settled records, no
  assumed 8h schedule, no zero-funding fallback. H1's every-trade 00:00 UTC
  settlement exposure is disclosed as a cost risk.
- **Benchmarks fixed and side-information-free.** NO_TRADE (flat 0; Sharpe
  explicitly defined as 0 for gate purposes in protocol §6/G7, JSON G7, trial
  files). BUY_HOLD equal-weight 12 pairs, entry 2025-01-06T00:00Z open, exit
  2026-12-22T00:00Z open, 7 bps/side, all settled funding — now consistent in
  all documents including the JSON H2 block. Active benchmarks:
  ALWAYS_LONG_SESSION (H1), STATIC_LS (H2), CONTINUATION (H3, identical
  events/sizing/cooldown/cap/costs, shock direction). STATIC_LS legs are
  correctly enumerated alphabetically in the H2 trial file and the JSON
  (long CKB, EGLD, ETHFI, JTO, LDO, MEME; short NOT, ONDO, PENDLE, STRK, TAO,
  XLM), matching the sorted 12-symbol list.
- **Gate strictness unchanged; no tuning path.** G1–G10 are as assessed in both
  prior reviews: net expectancy > 0 (portfolio and per-trade/per-week), PF ≥
  1.10, 2x/3x stress net > 0 and PF > 1.00 on identical fixed trades, both
  halves > 0, ≥5/8 quarters positive with ≤50% max-quarter share, side/leg
  subsets positive with ≥20% share (H2: both funding legs > 0), ≥100 trades
  H1/H3 and ≥40 weeks H2 against 102 available, ≤35% single-pair
  concentration, Sharpe strictly above every named benchmark, drawdown
  bootstrap, BH-FDR q=0.10 with BH-adjusted p ≤ 0.10, DSR ≥ 0.95 at
  n_trials=110, PBO ≤ 0.20, clean-room reproduction (exact counts; net and
  funding within ±0.5 pp), G10 voids the test on any threshold change with
  honest-failure termination. No parameter grid, sweep or result-driven tuning
  path exists in any document; each rule has exactly one variant.
- **Attribution and PnL equations intact.** Protocol §6 (hourly bar engine,
  weekly H2 engine, component-to-UTC-date attribution with the final-boundary
  rule at 2026-12-22T00:00Z, linear fixed base `Nav_t = 1 + Σ daily_pnl_u`,
  `r_d = daily_pnl_d`, worked H1 example, H2 pair/leg fee attribution with the
  final exit fee) is unchanged and referenced by H1 G5, H2 G5/G6, H3 G5.
- **Distinctness intact.** The three hypotheses remain mutually distinct and
  distinct from every binding rejected family (SD-*, Adaptive/ADP*/V24-T4,
  trend/EMA, M1–M3, H4, H5, H6/CARRY-8H/CARRY-7D, Gold/Oil Donchian,
  DERISK/CORR-0.8/XASSET/V5-BUDGET, C2/VOL, V19-IMP-1..3, V19-CORR1, V21*,
  V20-C2-E4, V24-T1/T2/T3); the duplicate-check matrix D-entries are complete
  in both MD and JSON, with the mandatory pre-data-fetch ledger re-audit
  reserved.
- **JSON integrity.** `CANDIDATES_V25.json` and `UNIVERSE_AUDIT_V25.json` both
  parse as valid JSON; the `"stage": "V25-R (reconciled…)"` marker and the
  reconciliation header in `CANDIDATES_V25.md` are internally consistent with
  the trial files and introduce no new defect.

### Non-blocking cosmetic observations (no action required before commit)

1. `CANDIDATES_V25.md` §5 benchmarks (iii) describes STATIC_LS as "long the
   first 6 pairs alphabetically and short the last 6, 1/6 each (0.5/0.5)".
   "1/6 each" over 6 legs per side would give 1.0 per side (2.0 gross),
   contradicting the "(0.5/0.5)" in the same sentence, the +1/12-each
   definition in `CANDIDATES_V25.json` and the H2 trial file, and the 1x gross
   cap. The only self-consistent reading is +1/12 per pair (0.5/0.5, gross
   1.0), and no gate verdict can change either way: every gate that touches
   STATIC_LS compares its annualized Sharpe, which is exactly invariant under
   linear weight scaling in the protocol's fixed-base convention. Cosmetic
   only; may be tidied at commit time but is not required.
2. `V25-H2_XS_FUNDING_CARRY_PREREGISTRATION.md` G8 contains the typo "the seven
   named trial Sharpen streams" ("Sharpen" for "Sharpe"). The stream list is
   enumerated exactly in the protocol G8 and the JSON G8, so no ambiguity
   results. Cosmetic only.

### Process confirmation

- No evaluation, market, kline, funding or ticker data exists in this directory
  and none was fetched or analysed during this review; the only numerical
  checks were calendar arithmetic on fixed dates (715 daily buckets, 102
  Mondays) and validation that both JSON files parse.
- No existing file in this directory was modified or deleted; no file outside
  this directory was accessed. The single file written is
  `V25_PREREG_REVIEW_3.md`.
- All three residuals R1–R3 were in `CANDIDATES_V25.json` only, as the prior
  re-review stated, and all are now fixed. With them fixed, every one of the
  fifteen required changes from `PREVIOUS_REVIEW_1.md` is fully resolved, and
  the pre-registration package is internally consistent, lookahead-free,
  fail-closed, and reproducible from the committed text alone.

---

**VERDICT: PASS** — ready to commit and fetch with no required changes.
