# V25 Pre-Registration Independent Review

**Reviewer:** independent (GLM 5.3 Flash via authenticated native `free-pi-cli`)
**Date of review:** inside isolated directory `/home/ubuntu/vizhi-autonomous/v25/prereg_review/work`
**Files reviewed (all files present in this directory):** `TASK.md`, `SOURCE_PACK.md`,
`CANDIDATES_V25.md`, `CANDIDATES_V25.json`, `V25_COMMON_PROTOCOL.md`,
`V25-H1_SESSION_MOMENTUM_PREREGISTRATION.md`, `V25-H2_XS_FUNDING_CARRY_PREREGISTRATION.md`,
`V25-H3_VOLSHOCK_REVERSAL_PREREGISTRATION.md`, `UNIVERSE_AUDIT_V25.json`.

**Data-integrity confirmation:** No market, kline, funding, ticker or other evaluation
data was fetched or analysed. No network/server tool was used. No existing file in this
directory was modified; this review is the only file written.

---

## VERDICT: REJECT

The three hypotheses are genuinely distinct from each other and from every binding
rejected family, the fixed rules are largely causal and well specified, and the gate
structure is strong. However, the pre-registration record contains **material internal
contradictions** between `CANDIDATES_V25(.md/.json)` and the binding
`V25_COMMON_PROTOCOL.md` + trial files (universe, window length, bootstrap parameters,
DSR trial count, PBO definition, gap tolerance, H2 invalid-week handling), plus one
arithmetically impossible funding-completeness requirement (22 vs 21 settlements) and
several under-specified definitions that would make G7/G8/G9 non-reproducible. These
must be fixed **before** the pre-registration commit and any data fetch. No data has
been touched, so fixing them now is process-clean.

### Required changes (numbered; all must be applied before commit)

1. **Resolve the universe contradiction (blocking).** `CANDIDATES_V25.md` §3.1 and
   `CANDIDATES_V25.json` propose `INJUSDT, TIAUSDT, SEIUSDT, SUIUSDT, APTUSDT,
   ARBUSDT, OPUSDT, NEARUSDT, FILUSDT, ATOMUSDT, LDOUSDT, STXUSDT` with a 12-name
   reserve list, while `V25_COMMON_PROTOCOL.md` §1, all three trial files §2, and
   `UNIVERSE_AUDIT_V25.json` lock `STRK, ONDO, TAO, MEME, XLM, EGLD, ETHFI, LDO,
   PENDLE, JTO, CKB, NOT` (USDT perps). `LDO` appears in **both** lists. Two
   different universes in one pre-registration record make the commit ambiguous and
   invite post-hoc universe choice. **Required:** declare the audited/protocol
   universe (STRK…NOT, per `UNIVERSE_AUDIT_V25.json`) as the sole authoritative
   universe, and explicitly mark the §3.1 pair list, reserve list, and
   "metadata verified after commit" language in `CANDIDATES_V25.md`/`.json` as
   superseded (or correct them to the locked list), so no document in the committed
   record names an alternative universe.

2. **Fix the impossible H2 funding-completeness count.** `CANDIDATES_V25.md` §5 and
   `CANDIDATES_V25.json` require "all 22 expected settlements" in the 7-day signal
   window `[prev Monday 00:00Z, current Monday 00:00Z)`. A 168-hour window on an 8h
   grid contains exactly **21** grid buckets/settlements (00:00, 08:00, 16:00 × 7
   days), matching `V25_COMMON_PROTOCOL.md` §2 ("at least one settled funding event
   in every 8h grid bucket") and the H2 trial file's bucket rule. Requiring 22 named
   settlements is unsatisfiable and would fail every week under fail-closed rules; it
   also contradicts the bucket rule. **Required:** replace every "22 expected
   settlements" with the protocol's explicit rule: every 8h grid bucket in
   `[prev Monday 00:00Z, current Monday 00:00Z)` must contain ≥1 settled event; for
   dynamic 1h/4h intervals the bucket rule (not a fixed count) is the requirement.
   Keep the hold-window requirement as stated (21 buckets over `(entry, exit]`).

3. **Fix evaluation-window and benchmark-exit inconsistencies.** `CANDIDATES_V25.md`
   §3.2 states window end `2026-12-21T00:00:00Z` and "714 calendar days"; the
   protocol and all three trial files state `2026-12-22T00:00:00Z` / 715 daily
   buckets / days 2025-01-06..2026-12-21 inclusive (715 days is correct). The same
   off-by-one appears in benchmark exits: `CANDIDATES_V25` BUY_HOLD exit
   `2026-12-21T00:00Z open` vs protocol/trial files `2026-12-22T00:00Z open`, and
   `CANDIDATES_V25` H3 event window "exit open <= 2026-12-21T00:00Z" vs the H3 trial
   file "exit <= 2026-12-22T00:00:00Z". **Required:** make
   `2026-12-22T00:00:00Z` / 715 daily buckets the single stated window everywhere,
   including BUY_HOLD exit and the H3 event-exit bound.

4. **Fix the G7 bootstrap contradiction.** `CANDIDATES_V25.md` §3.3 G7 and
   `CANDIDATES_V25.json` specify "10,000 resamples with replacement, fixed seed
   20260101" (i.i.d. calendar-day bootstrap); the protocol specifies a **stationary
   block** bootstrap, 5,000 runs, seed 20260101, block length from
   `tools/mc_robustness.optimal_block_length` (fallback 5). Different method and run
   count can change the P(maxDD ≥ 15%) verdict. **Required:** adopt one definition
   (recommend the protocol's stationary block bootstrap) and state it identically in
   all documents.

5. **Pin the G7 block-length rule.** The protocol's fallback references
   `tools/mc_robustness.optimal_block_length`, a repository function not defined in
   this record; without its exact estimator and parameters the gate is not
   reproducible by an independent party. **Required:** specify the exact algorithm
   (estimator name, e.g. Politis-White automatic block length, and its inputs) or
   replace it with a fixed block length, so G7 is reproducible from the
   pre-registration text alone.

6. **Fix the DSR trial-count contradiction.** `CANDIDATES_V25.md`/`.json` G8 say
   "DSR >= 0.95 using daily returns and N=3 trials"; the protocol specifies
   `n_trials=110` (107 prior trials + 3 V25) with empirical trial-Sharpe variance
   from "the 7 pre-registered non-flat V25 candidate/benchmark daily streams". N=3
   would dramatically inflate DSR relative to N=110. **Required:** adopt N=110
   everywhere (the stricter, protocol-consistent choice) and explicitly enumerate
   the 7 variance streams: V25-H1, V25-H2, V25-H3, BUY_HOLD, ALWAYS_LONG_SESSION,
   STATIC_LS, CONTINUATION.

7. **Fix the PBO definition contradiction.** `CANDIDATES_V25` G8 says "PBO <= 0.20
   via CSCV with S=8 contiguous blocks on daily returns" (ambiguous: per-stream
   CSCV), while the protocol defines a specific cross-candidate relative PBO (70
   splits over the 3 candidate streams; fraction of splits where the in-sample-best
   candidate's OOS Sharpe is below the cross-candidate median OOS Sharpe). These can
   give different numbers. **Required:** state the protocol's cross-candidate
   definition verbatim as the only PBO definition in every document.

8. **Fix the G1 gap-tolerance contradiction.** `CANDIDATES_V25` G1 allows
   "required-bar gap rate <= 1.0%", while the protocol's data-quality gate is
   fail-closed with **zero** missing 1h bars in each fetched range and zero missing
   funding buckets, and the trial files route any missing required bar to G1 failure.
   **Required:** remove the ≤1.0% tolerance from all documents; zero-missing,
   fail-closed is the standard (any tolerated gap is a tunable weakening).

9. **Fix the H2 invalid-week contradiction.** `CANDIDATES_V25.md` §5 rule 4 says an
   invalid week means "liquidate to flat at 02:00 and stay flat until the next valid
   signal" (trial continues), while the H2 trial file §3 says an invalid week
   "fails G1 (fail-closed; no partial cross-section)" i.e. rejects the hypothesis.
   Both cannot bind. **Required:** state the H2 trial file's fail-closed rule as
   binding (invalid signal week ⇒ G1 fail ⇒ hypothesis rejected), and remove or
   correct the candidates-document fallback.

10. **Define PnL attribution for halves/quarters for all three trials.** Only the H1
    file states the attribution rule ("events realized by exit timestamp; daily
    return buckets use bar-open UTC date"). H2 and H3 leave quarter/half attribution
    and pair-level attribution implicit. **Required:** add the same explicit rule to
    the protocol (or to H2/H3): a trade/period's PnL is attributed to the
    chronological bucket containing its realized exit (H1/H3) or to daily MTM buckets
    (H2), and pair-level PnL attribution (price + funding + attributed fees) is
    defined exactly, since G5/G6 depend on it.

11. **Specify the exact daily-return/NAV computation.** G7 (Sharpe, drawdown
    bootstrap), G8 (bootstrap p-values, DSR, CSCV) and G9 (±0.5 pp parity) all
    operate on "daily mark-to-market returns", but the record never defines whether
    daily returns are NAV ratios (`NAV_t/NAV_{t-1} - 1` with costs and funding
    applied at their timestamps inside the day), how sleeve PnL maps to portfolio
    return units (`w * simple price return` plus `-w*rate` plus fee fractions), and
    how intra-day cost/funding timing folds into the daily bucket. **Required:**
    write the exact equations (one worked example per trial type) into the protocol
    so a clean-room implementation can match to ±0.5 pp deterministically.

12. **Define NO_TRADE Sharpe explicitly.** NO_TRADE has zero return variance, so its
    Sharpe is undefined; the gates compare "strictly > NO_TRADE (0)". **Required:**
    state that NO_TRADE's Sharpe is defined as 0 for gate purposes (it already reads
    this way; make it explicit to avoid an implementation dispute).

13. **Disclose the volume-ranked universe selection as a recorded limitation.**
    `UNIVERSE_AUDIT_V25.json` ranks eligible pairs by 24h quote volume at
    `2026-12-23T10:00Z`. A 24h quote-volume ticker is a market statistic whose
    window ends one day after the evaluation window's end; ranking on it is
    metadata-only per the protocol but is contemporaneous with the end of the
    evaluation period and could correlate with recent performance/regime
    (recency/selection bias), which interacts with H3's "effect concentrates in
    lower-activity pairs" rationale. **Required:** add an explicit limitation
    statement to the protocol and to the future `PREREGISTRATION_COMMIT.json`
    recording (a) that 24h quote volume was the only market statistic consulted and
    covers only the final 24h before selection, (b) that no evaluation-window bar,
    return, or funding value was consulted, and (c) that this ranking rule was fixed
    before any kline/funding fetch.

14. **H2: specify pair-level fee attribution inside G6.** The H2 file says pair PnL
    "includes price/funding contribution and attributed turnover fee" without the
    attribution method (pro-rata by |Δw|, by trade, or by leg). **Required:** fix the
    exact attribution formula, since the 35% single-pair concentration gate depends
    on it.

15. **Minor consistency cleanups (required, mechanical).** (a) H1: replace the
    candidates-document "skip and log the gap" language for a missing 23:00 bar with
    the trial file's fail-closed G1 routing (see change 8). (b) G8 p-value
    bootstrap: state "stationary block bootstrap" (not just "block-bootstrap") in
    `CANDIDATES_V25` so it matches the protocol. (c) Ensure the phrase "10,000
    resamples" appears only for the G8 p-value bootstrap and "5,000 runs" only for
    the G7 drawdown bootstrap, in every document.

---

## Numbered findings (review substance)

### A. Distinctness of the three hypotheses — CONFIRMED

1. H1 (time-of-day session momentum, 1h hold, price sign of first UTC bar), H2
   (cross-sectional 7-day funding-rank long/short factor, weekly), and H3 (event-driven
   1h 3σ + 2×-volume shock, 4h contrarian hold) use different signals (price time-of-day
   vs funding cross-section vs volume-confirmed shock), different horizons (1h / 7d /
   4h), and different structures (directional sleeves / market-neutral 6-leg book /
   event sleeves with cap). No two collapse into the same rule under any relabelling.
2. Checked against every binding rejected family in the source pack: SD-V1/V2/U/RJ;
   Adaptive/ADP1-3 and V24-T4 (no regime/vol gate in any V25 rule); trend/EMA
   continuation; M1/M2/M3 momentum (V25-H1 is a 1-hour time-of-day effect, not
   multi-day momentum; H3 is contrarian); H4 range mean reversion (no range state);
   H5 volatility-contraction breakout (H3 requires expansion + volume and trades
   contrarian); H6/CARRY-8H/CARRY-7D (single-asset time-series carry — V25-H2 is
   cross-sectional relative-value across 12 pairs; the only shared primitive is the
   funding data field, with different construction, universe, leg structure and
   horizon — **not a relabel**); Gold/Oil Donchian; DERISK/CORR-0.8/XASSET/V5-BUDGET
   (no risk overlay); C2/VOL funding-tailwind, V19-IMP-1/2/3, V19-CORR1 (no
   single-asset funding/vol overlay); V21 breadth/correlation/same-side and
   V21-T1..T4; V20-C2-E4; V24-T1 (regime/side guards), V24-T2 (pair-centred funding
   *gate* — not a standalone factor), V24-T3 (+1R scale-out — no V25 rule has stops,
   targets or scale-outs). The duplicate-check matrix in `CANDIDATES_V25.md` §2 is
   complete and correct in its D-entries. The reserved requirement to re-audit
   against the authoritative ledgers before data fetch is present and correct.

### B. Rule exactness, causality, timing — SOUND (after required fixes)

3. Bar convention is consistent and causal throughout: bar stamped `t` covers
   `[t, t+1h)`, known only at `t+1h`; all features use closed bars; entries at next
   open at or after decision; H1's 22-hour signal-to-entry delay, H2's one-hour
   decision-to-entry gap, and H3's entry at the open coincident with bar `t`'s close
   are all lookahead-free. H3's `sigma_t`/`M_t` use only returns/bars strictly before
   `t` (31 prior closes / 30 prior volume bars), correctly stated.
4. Funding inclusivity is consistent and conservative: `entry_ms < funding_ts <=
   exit_ms`, signed cash flow `-w * rate`, exit-boundary settlement included
   fail-closed. H1's every-trade 00:00 UTC settlement exposure is correctly
   disclosed as a cost risk rather than hidden.
5. Rolling-window strictness is correct: H3's 30-bar windows strictly exclude bar
   `t`; H2's signal window `[prev Monday 00:00, current Monday 00:00)` ends strictly
   before the 01:00 decision; no window overlaps the decision instant.
6. Cooldown/cap rules are deterministic: H3's 24h same-pair cooldown from entry and
   12-sleeve cap with ascending-symbol FIFO admission are fully specified and
   reproducible (path dependence of FIFO skipping is disclosed as a risk, not
   hidden). H1's one-position-per-pair-per-day and H2's weekly non-overlap are
   airtight.
7. Benchmark definitions are fixed and side-information-free: NO_TRADE, BUY_HOLD
   (identical window/costs/funding), and per-trial active benchmarks
   (ALWAYS_LONG_SESSION for H1, STATIC_LS with correctly enumerated alphabetical
   legs for H2, CONTINUATION with identical events/sizing/cap/costs for H3).
   CONTINUATION is a particularly strong falsification control.
8. No parameter grid or sweep exists anywhere: each rule has exactly one variant,
   thresholds are fixed ex ante (3σ, 2× median, 24h cooldown, 1/12 and ±1/6 sizing,
   3/3 legs, Monday 01:00/02:00 schedule), and G10 voids the test on any threshold
   change. The source pack's candidate-B timing deliberation is properly resolved
   in the H2 trial file, not left open.

### C. Universe, manifest, data quality, funding completeness — fail-closed and
mostly consistent (after required fixes 1, 13)

9. `UNIVERSE_AUDIT_V25.json` is a real audit record: 12 pairs, TRADING/PERPETUAL/
   USDT status, onboard timestamps all ≤ 2024-06-01 (NOT 2024-05-16 is the latest,
   satisfying the eligibility rule), `prior_pair_token_matches: []` for all,
   `no_market_data_fetched: true`, metadata-only method stated. The eligibility rule
   (onboard ≤ 2024-06-01) guarantees ≥ ~7 months of warm-up history before the
   2025-01-06 window start, which H3's 30-bar warm-up and H2's first signal window
   require.
10. The unseen-ness claim is correctly qualified in `CANDIDATES_V25` §3.1: this
    isolated directory cannot certify zero overlap with authoritative prior
    manifests, so the manifest-difference audit is correctly staged as a mandatory
    pre-fetch gate with fixed reserve substitution and a block if fewer than 12
    valid pairs remain. This is the right fail-closed structure. (Note: with the
    audit already recorded in `UNIVERSE_AUDIT_V25.json`, the stale candidates-file
    framing must be corrected per required change 1.)
11. The data-quality gate is fail-closed and strict (zero missing bars, zero
    duplicates, zero OHLC violations, zero NaN, funding on hour grid with 60s
    tolerance, ≥1 settled event per 8h bucket, no zero-funding fallback), the
    manifest spec includes both file hash and canonical self-hash (explicitly
    avoiding the V24-T4 hash-alias defect), and the raw cache is never committed.
    Dynamic funding intervals are handled via actual settled records, never an
    assumed 8h schedule. Consistent with VIZHI standards.

### D. Costs, stress, gates, multiple testing, reproduction — strong; contradictions
must be removed (required changes 3–8, 10–12, 14–15)

12. Cost model (7.0 bps/side baseline; 14/21 bps stress applied to identical fixed
    trades with no re-selection; turnover-proportional rebalance cost
    `0.0007 * Σ|Δw|`; entry/exit on gross 1.0 charged) is explicit, conservative in
    structure, and its no-spread/slippage limitation is disclosed with 2x/3x stress
    as the sensitivity. G4 (PF > 1.00 at both stress levels) is a meaningful cost
    floor given the falsification evidence cited for funding strategies.
13. Gate ladder is demanding and not weakened: net expectancy > 0 (portfolio **and**
    per-trade/per-week), PF ≥ 1.10, both halves > 0, ≥5/8 quarters positive with
    ≤50% max-quarter concentration, side/leg subsets each positive with ≥20% share,
    ≥100 trades (H1/H3) / ≥40 weeks (H2), ≤35% single-pair concentration, Sharpe
    strictly above all named benchmarks, drawdown bootstrap P(DD≥15%) ≤ 0.10 with
    reported P(DD≥10%), BH-FDR q=0.10 across the 3 hypotheses with BH-adjusted
    p ≤ 0.10, DSR ≥ 0.95 at n_trials=110 (strict), PBO ≤ 0.20, clean-room
    reproduction (exact trade counts; net and funding PnL within ±0.5 pp), and
    G10 process-integrity with honest-failure termination. Nothing here is weaker
    than the source pack's stated requirements; several are stricter.
14. Failure handling is honest: any gate failure rejects; no relabelling or re-running;
    if none passes, an honest failure report ends new experiments. No rescue path,
    no "re-test after tweak", no post-hoc benchmark selection.

### E. Contradictions and ambiguities — the reason for REJECT

15. The contradictions enumerated in required changes 1–9 are real and material:
    they affect which data would be fetched (universe), which trades exist
    (event-exit bound), whether the trial is even computable (22 vs 21 settlements),
    and which statistical verdicts follow (bootstrap method/runs, DSR N, PBO
    definition, gap tolerance, invalid-week severity). Committing as-is would leave
    the implementing agent to resolve ambiguities after seeing data — exactly the
    post-hoc-choice risk the pre-registration exists to prevent.
16. The under-specified items (required changes 10–12, 14) do not change any rule but
    would surface as G9 parity disputes between the primary and clean-room
    implementations; specifying them now is cheap and removes the only remaining
    reproducibility gaps.

### F. Process confirmation

17. No evaluation, market, funding, or ticker data was fetched, fetched-and-discarded,
    or analysed during this review. No file outside this directory was accessed. No
    existing file was modified or deleted; the single file written is
    `V25_PREREG_REVIEW.md`. All findings derive solely from the nine documents listed
    above.
18. Re-run condition: after required changes 1–15 are applied (universe
    reconciliation, 21-bucket funding rule, window/benchmark-exit unification, one
    bootstrap/DSR/PBO definition set, fail-closed gap and invalid-week rules,
    attribution and NAV-return specifications, volume-ranking disclosure), the
    package is ready to commit and fetch with no further review required; the
    statistical and mechanism content of the three hypotheses is sound and the gate
    structure meets or exceeds VIZHI standards.

---

**VERDICT: REJECT** — 15 required changes above; none requires new research, only
consistency and precision fixes to the pre-registration record before commit.
