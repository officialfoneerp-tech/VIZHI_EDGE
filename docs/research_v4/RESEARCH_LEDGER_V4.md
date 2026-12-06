# V4 RESEARCH LEDGER (append-only)

Branch: `research/strategy-v4` · Worktree: `~/edge-research-v4` · Base `1b82159`
Rules: nothing above is edited. Each entry records the command, the outcome and
the verdict. A rejected hypothesis stays in this file.

Window/timestamp conventions: candle stamps are OPEN times; everything is UTC.

**Corrections after audit:** H5 is INAPPLICABLE because break-even is already
off (L19/AMENDMENT 7); PAXG spot shorts were non-executable and the H2/H9
numbers were recomputed (L17/L19). Later entries supersede earlier ones.

---

## L0 — Provenance and isolation (2026-12-05T00:00Z)

- Worktree created from `1b82159` on `research/strategy-v4`; the live
  `~/edge` checkout was never modified (it stays on `recovery/production-v2`).
- Reference venv `~/edge/.venv` is used read-only (no installs); all new code
  lives under `tools/research_v4/` in this branch.
- First gate: `python -m pytest tests/test_research_v4.py -q` → **10 passed**.

## L1 — Pre-registration (2026-12-05T00:05Z)

- `docs/research_v4/PREREGISTRATION_V4.md` written before any V4 result:
  frozen windows (DEVELOPMENT 2022-09-24→2024-12-31, VALIDATION
  2025-01-01→2025-10-31, HOLDOUT 2025-11-01→2026-12-04), acceptance gates
  (expectancy > 0, PF ≥ 1.5, portfolio DD ≤ 10 %, both halves positive, 2x cost
  survival, not-top2-dependent, n ≥ 30, same sign on holdout) and hypothesis
  families H1–H7.
- Digest recorded: `67cd1ec3…60dba6` (`windows.preregistration_digest()`).

## L2 — Datasets (2026-12-05T00:30Z)

- Binance USDT-M 1h, 8 core pairs, **36,792 bars each (2022-09-24 → 2026-12-04)**,
  0 gaps, 0 duplicates; settled funding complete for all 8 (4,599–4,674 events).
- Gate.io 1h, 20 pairs, 9,000 bars each (2025-11-25 → 2026-12-04); Gate funding
  endpoint refuses `since` older than 180 days → coverage starts **2026-06-09**.
  Any Gate number before that date is inspection-only for costs, and is labelled
  so everywhere.
- Manifest with per-series sha256: `evidence/dataset_manifest_v4.json`.
- **Found and fixed a research defect:** `tools/gold_oil_lab.py`'s paging
  produced only 3,704 PAXG bars (2025-03-27 →). A correct paged fetch returns
  **12,985 bars from 2021-01-01**. The committed gold/oil artifact therefore
  covered a single regime; V4 re-fetches the full history (V4 only, the old
  artifact is left untouched).

## L3 — Gold/Oil under all-in costs (2026-12-05T00:10Z)

Command: `python -m tools.research_v4.gold_oil --json docs/research_v4/evidence/gold_oil_v4.json`

| Instrument | Bars | n | Exp R | PF | Total R | Funding/trade | Slip/trade |
|---|---:|---:|---:|---:|---:|---:|---:|
| Binance PAXG spot (proxy, 2021→2026) | 12,985 | 54 | +0.567 | 1.863 | +30.6 | n/a (spot) | +0.008 |
| Binance XAU perp | 2,153 | 15 | +0.363 | 1.489 | +5.4 | +0.045 | +0.007 |
| Binance CL perp | 1,487 | 19 | +0.407 | 1.619 | +7.7 | −0.037 | +0.007 |
| Gate XAU perp | 1,949 | 9 | +0.965 | 2.716 | +8.7 | −0.075 | +0.007 |
| Gate CL perp | 1,314 | 17 | +0.587 | 1.962 | +10.0 | −0.049 | +0.007 |

- PAXG by frozen window: development +1.72 R (PF 1.15, n=15), validation
  +15.66 R (PF 4.76, n=10), holdout +17.06 R (PF 2.82, n=17).
- Cost stress 2×/3× changes PF by <0.04: spread and impact are **small** against
  a 3 % stop / 10 % target; funding is the larger of the two new costs.
- **Verdict:** `INSUFFICIENT_EVIDENCE` for promotion (per-instrument n = 9–19;
  Binance XAU PF 1.489 misses the 1.5 gate). The 5-year PAXG series is the only
  evidence this rule works outside one regime, and it is a token proxy, not the
  perp. Gate XAU is partially unfunded (funding starts 2026-06).

## L4 — Adaptive with timestamp-aligned BTC leader (in progress)

Command: `python -m tools.research_v4.runner --venue binance --strategies adaptive --pairs 8 --out docs/research_v4/evidence/binance_adaptive_long.json`

- Leader join is by closed timestamp (`searchsorted` on close times), verified
  per decision; `assert_leader_causality` raises on any future bar.
- Engine equivalence: v4 replay reproduces `tools/strategy_matrix.replay_pair`
  trade-for-trade at zero fees (entries, exits, reasons identical) before adding
  costs and funding, so the strategy's behaviour has not drifted.

## L4 — Adaptive, corrected leader join, complete (2026-12-05T00:55Z)

Command: `python -m tools.research_v4.runner --venue binance --strategies adaptive --pairs 8 --out evidence/binance_adaptive_long.json`

- 8 pairs × 36,792 bars, 318 trades, +17.92 R, expectancy +0.056 R, PF 1.077,
  max drawdown −44.7 R. Every decision passed the leader-causality assertion
  (36,542 leader reads per pair).
- Frozen windows: DEV −0.82 R (PF 0.993), VAL **−25.76 R (PF 0.565)**, HOLD
  +44.49 R (PF 1.758). Removing ETH+BNB: −22.9 R over 240 trades.
- Last 12,000 bars slice: 126 trades, +0.248 R, PF 1.369 (the committed sample
  size reproduced exactly).
- **Verdict: REJECT as shipped.** Prior profitability is a 2026 phenomenon.
- Engine equivalence evidence: `evidence/engine_equivalence.json` — 3 pairs,
  both strategies, 0 mismatches at zero fees.

## L5 — Gold/oil, final (2026-12-05T00:10Z)

As L3; the PAXG leg now uses the corrected 12,985-bar fetch and is positive in
all three frozen windows (DEV +1.72 R, VAL +15.66 R, HOLD +17.06 R).
**Verdict: INSUFFICIENT_EVIDENCE** (n = 9–19 per perp instrument).

## L6 — Pre-registered improvement hypotheses (2026-12-05T02:00Z)

Command: `python -m tools.research_v4.run_exits` (H3/H4/H6/H7),
`python -m tools.research_v4.crypto_trend --policies` (H10/H11),
`python -m tools.research_v4.trend_book` (H12).

| H | Change | DEV | VAL | Verdict |
|---|---|---|---|---|
| H3 | trail 2×ATR, no target | +19.9 R, PF 1.289 | −20.6 R, PF 0.453 | REJECT |
| H4 | target + trail | +17.3 R, PF 1.249 | −20.3 R, PF 0.487 | REJECT |
| H6 | skip extension > 1 ATR | no-op (median extension −1.46 ATR) | — | INAPPLICABLE |
| H7 | funding-paid filter | −4.0 R (worse) | no-op | REJECT |
| H8 | 4h Donchian trend on crypto | +60.4 R, PF 1.111 | +39.3 R, PF 1.170 | FAIL on PF gate only |
| H10 | trend + trail 2×ATR | full PF 1.116, HOLD +4.3 R | — | REJECT |
| H11 | trend + hybrid | full PF 1.074 | — | REJECT |
| H12 | drawdown ladder | combined book −7.4 % → +17.8 % | — | PARTIAL (safety only) |

- H8 detail: all 8 pairs positive; same-date cross-venue Binance PF 1.407 vs
  Gate PF 1.396; validation fails only `pf_ge_1_5` and `survives_2x_cost`.
- H6's premise was wrong for this strategy (retest entries, never above the
  range). Recorded, not silently dropped.

## L7 — Portfolio layer (2026-12-05T01:55Z)

Command: `python -m tools.research_v4.portfolio_study ...`, `tools/research_v4/trend_book.py`.

- **The shipped `max_drawdown_percent` brake is a latch.** With the 10 % limit,
  the crypto trend book earns +1.0 % instead of +170.8 % (1,155 entries
  rejected, book never resumes). Reported to production as a safety issue.
- Risk budget: 0.28 %/trade keeps natural drawdown ≈ 10–11 %; the shipped 3 %
  implies 66 % drawdown on the same trades.
- Correlation guard 0.8: DD 10.94 % → 9.54 %, PF 1.173 → 1.199.
- Small accounts: identical results at $100/$250/$1,000/$5,000 (no minimum or
  margin rejections at 0.28 % risk).
- Combined crypto+gold daily correlation +0.05; gold-only PF 1.754 over 94
  trades / 2 years.

## L8 — Gate.io baseline (2026-12-05T02:01Z)

Command: `python -m tools.research_v4.runner --venue gate --strategies adaptive,supply_demand,supply_demand_v2,supply_demand_unified --pairs 8 --out evidence/gate_all_8p.json`

- Funding-covered window 2026-06-09 → 2026-12-04 only (venue limit):
  S&D V1 PF 0.684 (−34.6 R, n=140), V2 PF 1.071 (+1.9 R, n=42), Unified
  PF 1.060 (+1.5 R, n=39), Adaptive PF **2.080** (+21.4 R, n=35).
- Binance same dates: Adaptive PF 1.508 (+13.9 R, n=42) but −1.35 R without its
  top-2 pairs → cross-venue agreement does not fix concentration.

## L9 — Verification (2026-12-05T02:05Z)

- `python -m pytest tests/test_research_v4.py -q` → **14 passed**.
- `python -m tools.research_v4.verify_engine --pairs 3 --bars 3000` →
  **all_equivalent: True**, 0 mismatches.
- Pre-registration digest `67cd1ec3…60dba6` unchanged for windows/gates;
  amendments 1–3 appended before their runs (timestamps in the file).

## L10 — Verdicts (2026-12-05T02:10Z)

- Adaptive (shipped): **REJECT** — fails 6 of 9 gates on validation.
- S&D V1/V2/Unified: **REJECTED** (unchanged, re-confirmed with real funding).
- H8 crypto trend: **FAIL ON GATE** (PF 1.13–1.17 vs 1.5) but durable and
  cross-venue; remains research-only / paper candidate.
- Gold/oil: **INSUFFICIENT_EVIDENCE**.
- No strategy is promoted to live trading. Owner decision required for anything
  beyond paper.

## L11 — H13 and universe breadth (2026-12-05T02:30Z)

- **H13 (daily 200-EMA alignment on H8): REJECT.** DEV PF 1.010 (+3.9 R),
  VAL PF 1.030 (+5.7 R), HOLD PF 1.244 (+55.1 R), full PF 1.082 — worse than
  base H8 in two of three windows. Evidence:
  `evidence/crypto_trend_h13_v4.json`.
- **Breadth check, same 9,000-bar window:** 8 majors PF 1.173 (+41.4 R, n=315)
  vs 20 pairs PF 1.040 (+27.6 R, n=883). Eight of the twelve added pairs are
  negative. H8 is a majors-liquidity effect; it does not survive universe
  expansion. Evidence: `evidence/crypto_trend_20p_v4.json`.
- Cost sensitivity (declared, not judged): a maker entry would save ~0.01 R a
  trade, moving H8 PF from 1.130 to ~1.14 — costs are not the binding
  constraint; the payoff ratio is.

## L12 — Final state (2026-12-05T02:35Z)

- No strategy meets the owner's gates (net expectancy > 0, PF ≥ 1.5, portfolio
  DD ≤ 10 %) across regimes, windows and venues. The strongest family found
  (H8, 4h Donchian trend on 8 majors) passes 7 of 9 gates and fails only the PF
  threshold and the 2× cost gate that depends on it.
- Everything is committed to `research/strategy-v4`; no live setting, no
  production file, no `~/edge` file was touched.
- Owner decisions outstanding: (a) the drawdown-latch production fix, (b) a
  paper-test mandate for H8 with the 0.8 correlation guard at ~0.28 % risk,
  (c) whether the PF ≥ 1.5 target should stand as a hard gate.

## L13 — Protocol disclosure: holdout read discipline (2026-12-05T02:40Z)

Honest accounting of a deviation, so the record is not cleaner than the work:

- The frozen runs compute all three windows in a single pass, so H8's HOLDOUT
  numbers were **computed** in the same evaluation that produced VALIDATION.
  The pre-registration said the holdout is read once only if VALIDATION passes;
  VALIDATION failed the PF gate, so the holdout figures are reported as
  **descriptive corroboration and were not used to promote, tune or select**
  anything. No parameter, filter or universe choice was changed after seeing
  them.
- The gold/oil holdout figures are descriptive for the same reason (the
  per-instrument gate already fails on sample size).
- Adaptive's holdout was already published evidence before this branch existed
  and is restated for completeness, not as fresh confirmation.
- The windows, gates and digests in `PREREGISTRATION_V4.md` were never edited
  after results were seen; the four amendments were appended before their runs.

## L13 — H1, H5 and H8 independent validation (2026-12-05T03:55Z)

Commands:
`python -m tools.research_v4.portfolio_study --evidence .../crypto_trend_v4.json ...`
and the same for `binance_adaptive_long.json`; exit simulation on the frozen
Adaptive signal stream for H5.

- **H1 volatility-target sizing: REJECT.** Adaptive: fixed 1 % → +4.25 %
  return / 10.62 % DD / PF 1.076; vol target at 1 % → +14.09 % / 38.14 % /
  1.065; scaled to 10 % DD → +5.27 % / **11.08 %** / 1.086. H8: fixed
  +30.91 % / 8.35 % / 1.175; scaled → +48.71 % / **11.69 %** / 1.200. PF does
  not improve materially and the target-DD variant still breaches 10 %.
  Evidence: `evidence/h1_vol_target_adaptive_v4.json`,
  `evidence/h1_vol_target_crypto_v4.json`.
- **H5 break-even removal: REJECT.** BE at 1R: DEV +12.21 R (PF 1.152),
  VAL −22.96 R (PF 0.473), HOLD +39.56 R (PF 1.921). Removed: DEV −0.82 R
  (PF 0.993), VAL −25.76 R (PF 0.565), HOLD +44.49 R (PF 1.758). Removal
  improves only the holdout and worsens development/validation. Evidence:
  `evidence/h5_break_even_v4.json`.
- **H8 independent validation.** Fresh era 2019-09→2022-09: n=1,138,
  PF **1.208**, +180.4 R, 7/8 pairs positive, +110.2 R without top-2.
  Gate funding-covered 2026-06→2026-12: n=318, PF **1.163**, +39.3 R.
  Binance 2022–2026: n=1,390, PF 1.130. Cost stress 2×/3× changes PF by
  0.004–0.008. The edge is real and broad but fails PF ≥ 1.5 in every sample.
  Tested improvements (H10 1.116, H11 1.074, H13 1.082, H1 1.200 @ 11.69 % DD)
  all fail. **H8 stays RESEARCH-ONLY / paper candidate.**
- **H2/H9 diversified portfolio: REJECT for promotion.** Combined no brake:
  +33.57 % / DD 11.68 % / PF 1.159; risk ladder +17.76 % / DD 9.11 % /
  PF 1.135; correlation guard −7.42 % / DD 10.50 % / PF 0.798. Gold-only
  PF 1.754 is n=94 over two years. Diversification helps DD, not PF.
- **H12 drawdown ladder (confirmation):** safety rule only — combined DD
  11.68 % → 9.11 %, PF 1.135, below gate. Not an alpha source.
- **Adaptive starvation: no defect.** 318 trades / 50 months / 8 pairs;
  47.2 % of pair-months empty; 121–191 day per-pair gaps; expected 1.06 trades
  per 5 days across the book, P(no trade in 5 days) = 0.346. Frequency is
  genuinely low; no threshold changed and no trade forced. Evidence:
  `evidence/adaptive_frequency_v4.json`.

## L14 — Engine/diagnostic sync from production (2026-12-05T04:15Z)

- Synced verbatim from `origin/recovery/production-v2` (`661f9af`):
  `core/adaptive_strategy.py` (per-stage counters only, +24 lines) and
  `core/entry_diagnostics.py` (new helper). No entry, exit, stop, target or
  sizing code changed.
- A full merge was attempted and **aborted**: `core/supply_demand.py` conflicted
  with the research branch's next-open-v4 execution semantics. Replacing them
  after pre-registration would invalidate every replay result. The unsynced
  production changes are execution/reconciliation-only and are covered on that
  branch.
- `python -m pytest tests/test_research_v4.py -q` → **15 passed** after the
  sync. See `docs/research_v4/ENGINE_SYNC_V4.md`.

## L15 — H8 failure anatomy and H14/H15 (2026-12-05T05:35Z)

- Diagnostics: 1,390 trades, signal-bar features only, MFE/MAE walked forward.
  Win 26.33 %, avg win +3.33 R, avg loss −1.00 R; PF 1.5 needs 31.03 %.
  Gross PF 1.191, net 1.130 after 0.052 R costs/funding.
- 370 trades never reached +0.5 R; 396 losers reached ≥+1 R first. Median MFE
  1.215 R against a 3.33 R target. Low-volume breakouts (vol ratio 0.8–1.2)
  PF 0.821; entries <1 ATR from EMA50 PF 0.855.
- **H14 (decisive close + volume 1.2–2.0 + ≥2 ATR from EMA50): REJECT.**
  2022–26 n=194 PF 1.748, HOLD 1.362, independent 2019–2022 n=197 PF **1.115**
  (+17.4 R, DD −22.8 R). Evidence: `crypto_trend_h14_v4.json`,
  `crypto_trend_h14_pre2022_v4.json`.
- **H15 (volume + separation, no close-location): REJECT.** 2022–26 n=685
  PF 1.257, HOLD 1.275, independent n=556 PF **1.116** (+49.4 R, DD −42.8 R).
  Evidence: `crypto_trend_h15_v4.json`, `crypto_trend_h15_pre2022_v4.json`.
- Both amendments were written before their independent reads. No threshold
  changed after a failed read.

## L16 — Adaptive validation/concentration and diagnostic defect (2026-12-05T06:05Z)

- Validation −25.76 R is one bucket: 42 `down/SHORT` trades = −25.20 R. The
  same bucket is +31.00 R in holdout, so filtering it would overfit the failed
  window. Hit-1R trades average +0.405 R in validation vs +0.940/+1.464 in
  development/holdout: the 2025 market gives back the first R.
- Top two pairs are 227.8 % of full-sample net profit (ETH +25.94, BNB +14.87;
  total +17.92). Removing them leaves −22.90 R.
- Frequency 0.81 trades/pair-month; expected 1.06 per 5 days across 8 pairs;
  P(no trade in 5 days) = 0.346. Genuine sparsity.
- Exit-target sensitivity 2.0 R (−22.51 R) and 1.5 R (−21.99 R) does not fix
  validation; not promoted, no threshold changed.
- **Diagnostic fix:** failed `signal_events`/`trades` reads now return an error
  and force `UNVERIFIED`, never `SIGNAL_STARVATION`; `data_complete`/`read_errors`
  exposed. Tests `tests/test_entry_diagnostics.py` 3 passed.
- Evidence: `evidence/adaptive_failure_v4.json`.

## L17 — Gold/Oil executable-instrument correction (2026-12-05T06:45Z)

- **Defect:** the earlier PAXG artifact simulated 21 short trades on a spot
  token that cannot be sold short. Re-ran with spot shorts excluded (they are
  counted in `excluded_short_signals`, never silently dropped).
- PAXG long-only: n=33, +30.8 R, expectancy +0.933 R, PF 2.642. By frozen
  window DEV +7.13 R/PF 1.760 (n=14), VAL +15.66 R/PF 4.756 (n=10), HOLD
  +8.01 R/PF 2.538 (n=9). No funding (spot).
- Tradable perps, funding-covered only: Binance XAU n=15 PF 1.489, Binance CL
  n=19 PF 1.619; Gate XAU n=5 PF 2.391, Gate CL n=15 PF 2.459. Gate funding
  starts 2026-06-09; earlier rows are not validated. Every perp sample is
  below n≥30 except Binance XAU/CL (15/19), and Binance XAU misses PF 1.5.
- **Verdict: INSUFFICIENT_EVIDENCE.** PAXG is a spot proxy, not a perp; no
  tradable instrument has enough fully-funded history to qualify.
- H9 re-run on the executable books: gold-only PF 1.968, DD 4.45 % (n=79);
  combined no-brake PF 1.189, DD 10.80 %; ladder PF 1.155, DD 8.87 %;
  correlation guard PF 0.831, DD 10.19 %. H9 still fails the PF gate.
- Evidence: `gold_oil_executable_v4.json`,
  `gold_oil_executable_summary_v4.json`, `trend_book_executable_v4.json`.
  The earlier artifact is retained for audit trail but is superseded for PAXG.

## L18 — H12 recovery and hard-limit validation (2026-12-05T07:15Z)

- Fresh-era 2019–2022 and original 2022–2026 artifacts re-audited. In the
  0.75 %-risk stress scenario: latch DD 12.20 %, ladder 11.19 %, cooldown_resume
  **14.93 % with 5 halts / 5 resumes**, all above the 10 % limit.
- Recovery adds return only by resuming after the hard halt; that weakens the
  safety limit and is rejected. Even latch can exceed 10 % mark-to-market
  through gaps in open positions after entries stop.
- **Verdict: NO_RECOVERY_POLICY_QUALIFIED.** Preserve the hard entry limit; the
  ladder is a throttle only, never a replacement. Evidence:
  `h12_validation_v4.json`.

## L19 — Integrity corrections and evidence reconciliation (2026-12-05T07:35Z)

- **H5 correction.** `config.yaml` ships `breakeven_at_r: 0`; the prior "H5
  removal: REJECT" wording implied a shipped 1R rule that this branch does not
  have. H5 is **INAPPLICABLE as a change**: removal is already in effect. The
  counterfactual (enable 1R) improves DEV/VAL but still leaves validation at
  −22.96 R and lowers holdout; it is not promoted. AMENDMENT 7 records this.
- **H2/H9 correction.** The old L13 numbers used the PAXG artifact that
  contained 21 non-executable spot shorts. The executable re-run is in L17:
  gold-only PF 1.968, combined PF 1.189, ladder PF 1.155. All conclusions
  (H9 fails PF, no promotion) are unchanged, but the old numbers are superseded.
- **Report reconciliation.** `tools/research_v4/reconcile_evidence.py` recomputes
  the headline numbers cited in this plan/ledger from the raw evidence JSONs and
  fails on any mismatch. Output: `evidence/reconciliation_v4.json`.

## L20 — Engine correctness and H16–H18 (2026-12-05T09:30Z)

- Fixed: incomplete 4h buckets; ATR read from entry bar; per-trade funding
  coverage; impact volume from entry/exit bar; remaining diagnostic read errors.
- Before/after: H8 PF 1.130 → **1.111**, total R +138.5 → **+118.6**, holdout PF
  1.133 → **1.065**. Gate funded n 318 → **158**, PF 1.163 → **1.228**. The
  correction weakens, not rescues, H8.
- 1h chronological MFE: 396 old "+1R losers" → **371 genuine**; 25 were
  post-stop artefacts. 405 losses never reached +0.5R. Give-back is real.
- **H16 (1.5×ATR stop): REJECT.** Core PF 1.193 / +202.5 R; unseen 7 PF
  **1.026** / +14.3 R.
- **H17 (2-bar breakout-failure exit): REJECT.** Core 1.112; unseen **0.909**.
- **H18 (50 % at +1R + BE): REJECT.** Core 1.063; unseen **0.941**.
- Unseen base H8 itself is **PF 0.944** on LINK/AVAX/DOT/BCH/TRX/ATOM/NEAR
  2019–2022. No variant qualifies; no promotion.
- Evidence: `h8_path_audit_v4.json`, `h8_variants_dev_v4.json`,
  `h8_variants_unseen_v4.json`, `crypto_trend_v4_fixed.json`,
  `crypto_trend_gate_v4_fixed.json`, `ENGINE_CORRECTION_V4.md`.

## L21 — Regime framework C1/C2/C3 (2026-12-05T11:10Z)

- Causal regimes: breakout, pullback, trend, range, uncertain (closed 4h only).
- Existing books' edge is breakout-only: Adaptive +45.3 R/50; H8 +140.5 R/1255.
  Both lose in range/pullback/uncertain, which justified the two candidate
  directions.
- **C1 range mean reversion: REJECT.** Unseen n=71, PF 0.653, −15.9 R.
- **C2 trend pullback: NOT QUALIFIED.** Unseen n=908, PF 1.245, +132.2 R,
  monthly win 71.9 % (9 losing months), DD 13.0 % > 10 %.
- **C3 router: NOT QUALIFIED.** PF 1.199, monthly 65.6 %, DD 15.4 %; worse than
  standalone C2.
- Confidence model: Brier 0.238; predicted bands 32.7/35.7/41.4 % vs actual
  33.8/42.5/40.8 %; top-half win 42.5 % vs 38.7 % base. Directional but weak;
  not used as a filter.
- No candidate meets PF ≥ 1.5 + DD ≤ 10 % + positive expectancy. C2 is the only
  paper candidate; prospective paper has not started and is not claimed.
- Evidence: `regime_dev_v4.json`, `regime_unseen_v4.json`,
  `existing_regime_v4.json`, `REGIME_FRAMEWORK_V4.md`.

## L22 — C2 audit corrections, improvements and paper book (2026-12-05T13:20Z)

- **Defects fixed:** development now strictly 2022-09-24→2024-12-31; monthly
  returns from portfolio equity with flat months; router one position per pair
  (15 overlaps skipped in dev and 15 unseen). Tests added.
- **C2 corrected:** dev n=833, PF 1.099, +51.3 R, DD 11.85 %; unseen n=908,
  PF 1.245, +132.2 R, monthly win **81.25 %**, DD **13.05 %**. Fails PF and DD.
- Losing months: 2024-05 −17.7 R, 2024-10 −11.8 R, 2023-09 −11.7 R.
  Longs +54.1 R; shorts −3.1 R. ADX >35 −31.5 R; ADX 30–35 +39.4 R.
  136/537 losses reached +1R before stop. Median winner captured 70 % MFE.
- **C2-A ADX≤35: REJECT.** Dev n=699 PF 1.079 (+35.1 R); unseen2 n=815
  PF 1.232 (+112.8 R). Better on unseen2 but worse on development and <1.5.
- **C2-B BE at +1R: REJECT.** Dev n=942 PF 1.019 (+8.6 R).
- Unseen2 = ALGO, XTZ, EGLD, ONE, ZIL, CRV, COMP, SNX, IOTA 2020–2022.
- Isolated prospective C2 book started 2026-12-06: 8 observations, all `trend`,
  no signal, no trades. No qualification claimed.
- **Verdict: PAPER ONLY / NOT QUALIFIED.** Evidence: `regime_dev_v4.json`,
  `regime_unseen_v4.json`, `c2_dev_*_v4.json`, `c2_unseen2_*_v4.json`,
  `c2_diagnostics_v4.json`, `paper/c2_paper_observations.jsonl`.

## L23 — C2 prospective paper execution service (2026-12-06T13:30Z)

- Development exit leakage fixed: exits must also be inside 2022-09-24→
  2024-12-31; C2 development n=833, PF 1.099, +51.3 R, DD 11.85 %.
- C2 paper engine added with persistent state, flock, atomic writes, restart
  replay, one position per pair, fees, funding, slippage, sizing, P&L and health.
- Historical execution equivalence: **1,583/1,583** entries/exits/reasons matched
  the research simulator (`c2_equivalence_v4.json`).
- Isolated `vizhi-c2-paper.service` installed, enabled, active; state at
  `/home/ubuntu/c2-paper`. Zero open/closed trades at start; no signal forced.
- Tests 33 passed. Staging and production unchanged.

## L24 — C2 paper engine correctness closure (2026-12-06T14:15Z)

- **Funding signs fixed:** positive rate now debits longs and credits shorts;
  `pos.funding` is signed P&L; cash, equity and net P&L reconcile
  (`ledger_reconciled=0`). Funding uses entry notional like the research engine.
- **Missing funding:** a read failure sets `funding_missing`,
  `funding_complete=false` and degrades health; it is never silently zero.
- **Persistent candles:** open positions store `last_bar_ms`; restart replays
  only newer exchange timestamps. Rolling array indexes removed.
- **Time exits:** 30-holding-bar boundary tested; no premature exit.
- **Entry fills:** new paper entries use the current public ticker mark, not a
  retrospective opening price; stale signals are missed.
- **Complete equivalence:** 1,583/1,583 trades matched entry, exit, reason,
  fees, funding, sizing and net R; max error 0.00223R (tolerance 0.005R).
- **Restart test:** open position persisted, recovered after state reload, and
  advanced/closed with new candles.
- Service restarted and verified: `active`, health `ok`, 0 open/closed, equity
  1000. Tests: 38 passed. Evidence: `c2_equivalence_v4.json`.

## L25 — Closed-candle and funding-closure correctness (2026-12-06T14:35Z)

- **Closed candles only:** `_closed_bars` drops the forming bar, rejects
  unsorted/duplicate/misaligned/non-finite timestamps and feeds stale by more
  than 8h. Exits and signals see only completed 4h candles.
- **No pre-entry exits:** a mid-bar paper entry skips its entry bar, so high/low
  movement before the fill cannot trigger a stop/target. Historical
  open-entry equivalence still processes the entry bar.
- **Funding closure failures:** an unreadable funding feed at exit closes the
  trade with `funding_complete=false`, persists the error, excludes it from
  qualified metrics and marks health `funding_unresolved`.
- **Retry reconciliation:** each cycle re-reads unresolved trades, applies the
  exact missing funding once, adjusts cash/net P&L/R, then admits the trade to
  metrics. Restart preserves unresolved state.
- **Tests:** 41 passed. Equivalence 1,583/1,583, max net-R error 0.00223R.
  Service restarted, `active`, health `ok`, 0 open/closed, 0 unresolved,
  cycles 26, last closed bar 2026-12-06 08:00 UTC (forming 12:00 bar ignored).

## L26 — Entry-candle LTF exits and 8h funding coverage (2026-12-06T15:20Z)

- **Entry candle not skipped:** a live fill stores `entry_fill_ms`; closed 1m
  bars opening at/after the fill are checked for stop/target. Pre-fill high/low
  cannot exit. `ltf_last_ms`/`entry_bar_done` survive restart; later exits use 4h.
- **Funding coverage:** every 8h settlement in the holding window is required.
  Millisecond timestamp offsets are canonicalised to the funding grid. A missing
  settlement is unresolved, excluded from qualified metrics and retried.
- **Verified:** 43 tests passed; 1,583/1,583 equivalence trades, all 1,583
  funding-complete; max net-R error 0.00223R; reconciliation 0 failed.
- Service restarted: `active`, health `ok`, cycles 35, 0 open/closed/unresolved,
  last closed 4h bar 08:00 UTC (forming 12:00 bar ignored).

