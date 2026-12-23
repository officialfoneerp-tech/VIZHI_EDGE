# Independent Review — V25-H2-XS-FUNDING-CARRY Audit Draft

**Reviewer:** independent GLM 5.3 Flash session via authenticated native `free-pi-cli`
**Review date:** 2026-12-23 (UTC)
**Scope:** review of `V25_H2_INDEPENDENT_AUDIT.md` against `RAW_RECHECK_V25_H2_AUDIT.json`,
the three recheck CSVs, the pre-registration/protocol/failure-report/result evidence,
and the audit tool + tests copied into this isolated directory. Audit/diagnostic review
only; no strategy, config, risk, paper-state or service change; no real-money order;
no retry, re-tuning or promotion; the binding V25 verdict remains **REJECT**.

**VERDICT: PASS_WITH_REQUIRED_CHANGES**

The draft audit is arithmetically accurate, gate-faithful and conservatively worded.
Every headline number I could recompute independently reproduces. The required changes
below are documentation-precision fixes only; none changes a number, a gate outcome or
the verdict.

## 1. Independently verified numbers

All recomputations below were run locally with `/home/ubuntu/edge/.venv/bin/python` on
the copied CSV/JSON files only (read-only; no market data fetched, no network tools).

### 1.1 Return attribution and accounting

| Item | Report claim | Independent recomputation | Result |
|---|---:|---:|---|
| Weekly periods | 102 | 102 rows; all entries Monday 02:00Z, 2025-01-06..2026-12-21 exit | match |
| Total net (linear fixed-base) | +143.0907% | sum weekly net = 1.4309068765447235; daily sum = 1.4309068765447228 | match (≤7e-16) |
| Price PnL | +132.4276% | 1.3242761715447235 | match |
| Funding PnL | +16.8231% | 0.1682307049999960 | match |
| Fee cost | 6.1600% | 0.0615999999999954 = turnover 88.0 × 7 bps; weekly fee = fee_open + fee_close (≤1e-16) | match |
| Per-week identity | net = price + funding − fee | max abs diff 1.94e-16 across 102 weeks | match |
| Profit factor (weekly) | 2.26003 | 2.260030406 | match |
| Positive weeks | 62/102 | 62 | match |
| Annualized daily Sharpe | 2.163991 | mean 0.0020012684 / std(ddof=1) 0.0176683609 × √365 = 2.1639912 | match |
| Additive realized maxDD | 12.04% | 0.12041632 | match |
| Halves (protocol G5, daily buckets split 2025-12-29) | +78.7849% / +64.3057% | 0.7878498441 / 0.6430570324 | match |
| Quarters | 7/8 positive; max share 21.25% | 7/8; 2025Q4 = 0.304133 → share 0.212545; 2026Q3 = −16.24% | match |
| Long / short leg net | +53.2814% / +89.8093% | JSON recomputed 0.53281419537 / 0.89809268117 (diff ≤3.3e-16 vs committed) | match |
| Max pair share | 26.3948% (CKB) | 0.263948 (CKB net 0.3776854); pair shares sum to 1.0000000 | match |
| Fee stress 2x / 3x | +136.9307% / +130.7707%; PF 2.180026 / 2.103314 | recomputed exactly | match |
| Breakeven fee | ~169.6 bps/side | (price+funding)/turnover = 169.6031 bps | match |
| Compounded diagnostics (disclosure only) | +269.38% weekly-comp; maxDD 22.26% weekly / 24.89% daily | 2.693793 / 0.222646 / 0.248858 | match |
| Top-5 weeks share / top-5 days share | 50.47% / 31.33% | 0.504725 / 0.313293; ex-top5 total +70.87%, PF 1.6241, Sharpe 1.3616, maxDD 13.49% | match |
| Provenance mix | 92.55% price / 11.76% funding of net; 88.73% price of gross | 0.925480 / 0.117569 / 0.887283; funding ann. on initial base 8.588% | match |

### 1.2 Risk bootstrap (G7)

| Item | Report claim | Independent recomputation | Result |
|---|---:|---:|---|
| P(DD ≥ 15%), 5,000 runs, seed 20260101, block 1.0 | 0.4636 | my own re-implementation of the same seeded stationary-bootstrap scheme: **0.4636** | match |
| P(DD ≥ 10%) | 0.844 | 0.8440 | match |
| P(DD ≥ 20%) / median / p95 | 21.72% / 14.51% / 28.41% | 0.2172 / 0.14507 / 0.28413 | match |
| Block sensitivity 5/10/21/42/63 days (2,000 runs) | 0.436 / 0.405 / 0.407 / 0.3865 / 0.392 | 0.4360 / — / — / 0.3865 / 0.3920 re-run (blocks 5, 42, 63 re-executed) | match |
| Gate limit ≤ 0.10 | FAIL | every variant ≥ 0.3865 → FAIL robust to block length | confirmed |

### 1.3 Multiplicity (G8)

| Item | Report claim | Independent recomputation | Result |
|---|---:|---:|---|
| H2 raw bootstrap p | 0.00159984 | (1+15)/10001 = 0.0015998400 (15 exceedances / 10,000 draws) | match |
| BH q across 3 V25 hypotheses | 0.00479952 | step-up on {H1 1.0, H2 0.0016, H3 0.9987} → H2 q = 0.00479952 | match |
| Trial-Sharpe variance (7 named streams) | 0.01802875 | variance of the 7 listed daily Sharpes = 0.018028754446019 | match |
| Expected max daily Sharpe, n=110 | 0.34426548 | Euler–Mascheroni EV formula → 0.34426548 | match |
| DSR | 7.61e-11 (reported 0.0) | PSR z = (0.11326848 − 0.34426548)·√714/√(1 − 0.932803·SR + (11.876161−1)/4·SR²) → 7.6096e-11; PSR vs 0 = 0.999155 | match |
| DSR sensitivity | fails even at 2 trials | JSON: n=2 → 0.8859 < 0.95; n=3 → 0.4863 | confirmed |
| Skew / kurtosis | +0.933 / 11.88 | 0.932803 / 11.876161 | match |
| CSCV PBO | 0.0 (H2 best in 70/70) | JSON independent + reported agree; 8 blocks, 70 splits | match |

### 1.4 Rule, timing and funding completeness (recomputed from the weekly CSV itself)

- For **all 102 weeks**, the recorded longs equal the 3 lowest `sig_mean_*` values and the
  shorts the 3 highest, with symbol-ascending tie-break (week 0 tie EGLD/LDO at 1.0e-4
  resolves exactly as pre-registered): **0 mismatches**.
- Timing identity holds for all 102 weeks: decision = entry − 1h; exit = entry + 7 days;
  every entry is a Monday 02:00Z open; first entry 2025-01-06T02:00Z, last exit
  2026-12-21T02:00Z. Signal window `[prev Mon 00:00Z, curr Mon 00:00Z)` with ≥1 settled
  event per 8h bucket in every pair-week (`sig_n ≥ 21` for all 12×102; 0 missing).
- `sig_mean × sig_n = sig_sum` to ≤2.5e-15 for sampled pairs — the per-event mean is
  genuinely the mean of settled events, supporting the confound analysis.
- Event counts: 4h pairs 42/week and 8h pairs 21/week nominally, with occasional 41
  (e.g. week 77) and MEME 41–131/week (334 one-hour + one 2h events in the window, per
  the JSON histograms) — consistent with dynamic schedules and the ≥1-event-per-bucket
  fail-closed rule; no completeness violation.

### 1.5 Funding-schedule / ranking confound (recomputed)

- Selection counts from the weekly CSV longs/shorts columns: long4 = 216, short4 = 53,
  long8 = 90, short8 = 253; total 612; aligned share (long4 + short8)/612 = **0.766340**
  vs 0.500 random (random-slot expectation: longs 178.5 = 306×7/12, shorts 127.5 =
  306×5/12). The tilt is statistically strong (binomial z ≈ +4.4 long side, +14.6 short
  side), so the report's "structurally entangled" wording is well supported.
- Aligned sleeves contribute 0.775186 of gross price+funding (long4 0.2502, short8
  0.5250, long8 0.1296, short4 0.0952) — matches the report's 77.52%.
- Genuine carry differences also present (medians from pair CSV: 8h weekly sum 10.212 bp
  vs 4h 6.580 bp; per-event mean 0.4863 bp vs 0.1567 bp), so the report's statement that
  the tilt is "not solely a unit error" is accurate and appropriately hedged.
- The audit-only sum-ranked diagnostic (+144.71% net, funding +11.74%, price +139.78%,
  fees −6.81%, 64/102 positive weeks, halves +119.22%/+25.49%) matches the JSON
  (`diagnostic_sum_ranked`) and is labeled in both report and JSON as "AUDIT DIAGNOSTIC
  ONLY — not a candidate, not a rerun for promotion". No test asserts it as a candidate.
  **Correctly marked; not a retry.**

### 1.6 Liquidity, capacity, integrity fields

- Turnover 88.0 gross units; total fees 0.0616 = 88.0 × 0.0007 (JSON cross-check
  `fee_check_from_turnover` agrees); 495 transition events.
- $1M book: median 0.876% / p95 11.06% / max 58.94% of trailing 24h volume; 45.9% >1%,
  14.5% >5%, 6.3% >10%; entry-hour median 18.28% — all match the report.
- $10M: median 8.76%, p95 110.62%, 45.9% >10%; $100M median 87.6% — match; "no spread or
  impact model" flag is set true and disclosed.
- Pre-registration timeline (commit `d5909e0…` at 10:19:33Z, record written
  10:19:33.318Z with `validation_data_fetched=false`, manifest 10:24:44.979Z), manifest
  self-hash reproducibility, 24 raw files hash-ok, 391,256 bars / 71,051 funding rows,
  0 quality issues: all recorded in the JSON `checks` map with `all_reproduction_checks_ok:
  true`, consistent with the failure report's G1/G9/G10 PASS rows.

## 2. Gate interpretation — verified

Per `result_raw_v25.json` and `V25_FAILURE_REPORT.md` §4.2, cross-checked against the
protocol's locked thresholds:

- **G2, G3, G4, G5, G6: PASS** (net >0 and mean weekly >0; PF 2.26003 ≥ 1.10; 2x/3x
  stress positive with PF > 1; both halves >0, 7/8 quarters, max quarter 21.25% ≤ 50%;
  102 ≥ 40 weekly periods, both legs >0, max pair 26.39% ≤ 35%).
- **G7: FAIL** — Sharpe comparisons pass (2.164 > 0, > −0.653, > −0.510) but
  P(DD ≥ 15%) = 0.4636 > 0.10. Robust to block length 1–63 days (0.3865–0.474).
- **G8: FAIL** — DSR = 7.61e-11 < 0.95 at n_trials=110. BH q = 0.0048 ≤ 0.10 and
  PBO = 0.0 ≤ 0.20 pass individually, but G8 is a conjunction; neither rescues DSR.
- **G1, G9, G10: PASS** (data quality/causality/parity; independent reproduction;
  pre-registration integrity).
- No gate was weakened, reinterpreted or retried by the audit; all block-length and
  trial-count variants are explicitly labeled diagnostic-only; the committed verdict
  (REJECT, failed gates G7+G8, `stop_new_experiments`) is asserted unchanged by
  `test_v25_h2_audit.py`.

## 3. Mechanism and verdict-language assessment

- **"92.55% price / 11.76% funding": supported.** Verified from weekly sums and the
  JSON provenance block. The report correctly notes the funding component metric
  (positive 601/715 days, PF 8.11) excludes the price risk of the same positions and is
  not independently investable — an appropriate caveat, not overstatement.
- **Confound statement: fair, not overstated.** The report states both the mechanical
  tilt (76.6% aligned vs 50% random; 77.5% of gross PnL) and the genuine carry
  differential (median weekly sum 10.21 bp 8h vs 6.58 bp 4h), and concludes only that
  the factor "mixes" annualized carry with schedule frequency and that the
  "funding carry" label overstates what was tested. That is calibrated.
- **Diagnostic isolation: correct.** The sum-ranked rerun is labeled audit-only in the
  report (§4) and in the JSON label field; the headline uses it as fragility evidence
  (late-half collapse to +25.49%), never as a candidate.
- **Verdict language: defensible.** "INSUFFICIENT EVIDENCE — NOT A GENUINE VALIDATED
  SIGNAL" is the correct middle position: the arithmetic reproduces exactly (so it is
  not a fabrication or pure artifact), the funding component is genuinely positive, but
  two pre-registered gates (G7, G8) fail under the locked protocol, the return is
  price-dominated and schedule-tilted, and capacity/selection biases are undressed but
  unmodeled. The report does not call it a genuine signal and does not dismiss it as a
  pure statistical artifact; both extremes are explicitly avoided. The bottom-line
  "binding REJECT under the pre-registered gates; stop for owner review" matches the
  protocol's selection rule (§5) and G10.

## 4. Required corrections (documentation precision only)

1. **BH p-value notation (§3 of the audit).** "H2 = 0.00159984 (15/10001)" is
   ambiguous/misleading: hits = 15 out of 10,000 draws and p = (1 + 15)/(10,000 + 1) =
   16/10001. Rephrase to "p = (1+15)/10001 = 0.00159984 (15 bootstrap means ≥ observed
   in 10,000 draws)". The value itself is correct.
2. **Two different "halves" figures in the evidence JSON.** `reconstruction.halves_*`
   (weekly-index 51/51 split: +78.6876% / +64.4031%) and `daily_buckets.halves` (the
   protocol G5 calendar split at 2025-12-29: +78.7850% / +64.3057%) coexist. The report
   quotes the protocol-correct daily-bucket values, but the JSON field naming invites a
   future reader to quote the weekly-index numbers as the G5 gate values. Add a note
   field (or rename to `halves_weekly_index_split_*`) clarifying that only the
   `daily_buckets` halves are the G5 quantities.
3. **§8 "Independent native review: Pending".** Once this review is accepted, the
   section must be updated from "Pending" to record the completed review (this file)
   so the finalized audit does not ship with a stale status. (Owner/editorial action;
   this reviewer does not modify existing files.)
4. *(Minor, optional)* In the reproduction scorecard, "Additive realized maxDD 12.04% |
   12.0416% | exact" should say "exact (reported rounded to 2 dp)" for consistency with
   the rounding caveat used on the total-net row.

## 5. Residual limitations that should remain disclosed (not gate changes)

- **Out-of-directory evidence not re-verified here.** The raw cache
  (`/home/ubuntu/vizhi-autonomous/public-data/V25`), `RESULT_V25.json`,
  `verification_v25.json`, the manifest and the git objects are outside this review
  directory and were not touched. Hash integrity, the exchange sample refetch, and the
  six non-H2 trial streams' daily series (H1, H3, ALWAYS_LONG_SESSION, CONTINUATION,
  etc.) are accepted here on the strength of the JSON `checks` map, the failure report
  and the passing test file; the trial-Sharpe variance was verified arithmetically from
  the JSON's listed Sharpes (0.018028754446019), not from raw stream data.
- **Bootstrap reproduction is seed/algorithm-conditional.** The exact 0.4636/0.844
  reproduction depends on the seeded draw order of the Politis–Romano scheme; a
  different RNG stream would move these by Monte-Carlo error (a few tenths of a
  percent), which is immaterial against the 0.10 limit but should be understood as
  "reproduces under the locked seed/algorithm", not as a distribution-free constant.
- **Additive (non-compounded) NAV convention.** The official 12.04% maxDD is the
  pre-registered linear fixed-base metric; compounded maxDD is 22.26% (weekly) /
  24.89% (daily). The report discloses this correctly; it should stay disclosed in any
  future reuse of these numbers.
- **Concentration and fragility.** Top-5 weeks = 50.47% of net; 2026Q3 = −16.24%; only
  50.3% positive days with kurtosis 11.88. Ex-top-5 remains positive (+70.87%) but the
  headline is substantially tail-driven. Keep disclosed.
- **Capacity/execution.** No spread, funding-borrow/margin, slippage, order-book or
  impact model beyond 7 bps/side; at $1M gross, 14.5% of rebalance trades exceed 5% of
  trailing 24h volume. Descriptive only; keep disclosed.
- **Universe selection.** 12 pairs ranked by 24h quote volume one day after the window
  end, conditioned on still-TRADING status: survivor/recency bias cannot be excluded;
  12-pair cross-section is small. The protocol discloses this as a binding limitation;
  it strengthens, not weakens, the rejection.
- **Multiplicity scope.** BH/PBO cover only the 3 V25 candidates; the 107 prior trials
  enter solely through DSR (n=110). This is the locked design and is disclosed; PBO=0.0
  should continue to be read as "H2 beat H1/H3 in-sample", not as robustness against
  the broader search record.
- **No spot leg / no hedge.** Long/short perp relative-value, exposed to short squeezes
  and basis risk; the funding component is not a standalone investable return.

## 6. Operational and safety constraints — confirmed

- The audit tool writes only to its evidence output directory; it imports neither
  `v25_core` nor `v25_run`; no gate/threshold constant is altered; diagnostics are
  labeled non-gate. The test file explicitly asserts the committed verdict stays
  REJECT with failed gates G7+G8 and `stop_new_experiments` true.
- This review changed no strategy, config, risk limit, paper state, service or
  monitoring component; executed no orders; performed no retry, tuning or promotion;
  the pre-registration hashes and thresholds are untouched.
- **No network/server tools were used by this review** (no `web_search`,
  `docs_lookup`, `look_at_image`, `generate_image`, credit/usage tools, delegation,
  subagents or `freepi_stack`). Only local read/bash/write on files in this directory
  were used, plus local arithmetic with the permitted venv Python.
- **Exactly one new file was written: `V25_H2_AUDIT_REVIEW.md`** (this file). No
  existing file was modified.

**Review outcome:** the audit draft is accepted subject to the four documentation
corrections in §4. The binding V25 verdict remains **REJECT** for
V25-H2-XS-FUNDING-CARRY; the audit's "INSUFFICIENT EVIDENCE — NOT A GENUINE VALIDATED
SIGNAL" characterization is defensible and should stand.
