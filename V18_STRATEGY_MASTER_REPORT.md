# VIZHI EDGE — V18 STRATEGY MASTER REPORT

**Cycle:** V18 autonomous strategy research and forward qualification
**Base:** `c8aad40e717d1a90cc4333b8ed532924a139f437` (independently accepted V17, branch `research/strategy-v5`)
**Research worktree / branch:** `research/strategy-v6` (VIZHI EDGE)
**Paper-engine code repository:** `edge-research-v4` branch `research/strategy-v4` at `00b36f0` (pushed with this cycle)
**Staging deployment:** unchanged `cbf4dee` (V16.7), verified and monitored; production and real-money trading disabled
**Date:** 2026-12-15
**Verdict in one line:** two C2 funding-filter books are now
**running in isolation** after independent implementation acceptance and
runtime safety verification; the completed 730-day baseline **downgrades
Adaptive Pro to INSUFFICIENT_EVIDENCE** (two-year expectancy +0.094 R is
indistinguishable from zero, three of four folds negative — the 365-day
strength is one crash month), and the pre-registered monthly profit lock does
**not** reduce that month's concentration once profit is booked on exit (an
earlier apparent gain was a look-ahead bug, caught and corrected in this
cycle); a genuinely new mechanism (**Volatility Expansion 4H**) survives costs,
every pair and every fold but is weakening; **Open-Interest divergence** produced one rejected
hypothesis and one unconfirmed lead; Supply & Demand stays retired.

---

## 1. What was delivered this cycle

| Task | Outcome |
|---|---|
| 1. Isolated paper books for C2 Funding Tailwind and C2 Short-only Funding Tailwind | **RUNNING** (`vizhi-c2-ft-paper.service`, `vizhi-c2-short-paper.service`), own state dirs, start equity 1000, 0.5 %/trade, 5 slots — identical to the original C2 book; original C2 and Adaptive Pro untouched |
| 2. Independent verification of the new engines against the historical replay | **exact trade-for-trade parity** (original 850/850, tailwind 321/321, short-only 290/290), accounting/constants/indicator checks; independent Free Pi implementation audit **ACCEPT** |
| 3. Pending 730-day crypto simulations | **completed** (10 pairs × 4 strategies; see §3) |
| 4. Adaptive Pro one-month dependence | quantified; portfolio-constraint and monthly-profit-lock study (§4) |
| 5. C2 Funding Tailwind negative quarter | diagnosed; regime robustness across bull/bear/range and low/mid/high volatility (§5) |
| 6. New genuinely distinct mechanisms | five tested: momentum breakout (rejected), trend retest (rejected), volatility expansion (**candidate**), RSI2 mean reversion (rejected), funding divergence (insufficient) + OI-pricedivergence pilot (hypothesis rejected, control lead unconfirmed) (§6) |
| 7. Portfolio-level evaluation | overlap, MTM equity, correlation, drawdown across six books at 0.5 % risk (§7) |
| 8. Candidate comparison | §8 and `STRATEGY_COMPARISON_REPORT.md` |
| Audits | implementation audit ACCEPT before books started; research audit rounds in `INDEPENDENT_STRATEGY_AUDIT.md` |

Nothing was promoted to a live/production service; no risk limit, `config.yaml`
or frozen strategy changed; no paid AI credits; no real-money orders.

---

## 2. Forward paper books (created, verified, running)

### 2.1 Implementation (edge-research-v4 `00b36f0`)

The C2 paper engine gained an **optional** funding gate selected by
`C2_PAPER_VARIANT`; the default (`original`) performs no extra read and follows
the identical code path (tested with a fetch that raises if called). The
filtered books:

- take the **last settled public funding rate with timestamp ≤ the entry bar
  open**; `carry = −side × rate`; take the trade only when `carry ≥ +0.00005`;
- `funding_short_only` rejects LONG unconditionally;
- **fail closed**: unreadable funding, empty history or no settlement before
  entry rejects the signal and writes a `filtered` event with reason/rate/carry;
- a filtered signal consumes the bar and no slot (matching the replay: the
  filtered books can take a later signal the unfiltered book would have missed
  while in a position).

### 2.2 Independent verification

`tools/research_v4/c2_variant_parity.py` re-ran the frozen research loop with
the **engine's own** `variant_gate()` and compared trade-for-trade with the
committed V17 trade lists:

| Stream | Expected | Engine gate | Missing | Extra |
|---|---:|---:|---:|---:|
| original | 850 | 850 | 0 | 0 |
| funding_tailwind | 321 | 321 | 0 | 0 |
| funding_short_only | 290 | 290 | 0 | 0 |

Plus accounting parity (engine R = gross − cost + funding, diff ≤ 2.2e-16),
risk-constant equality (0.5 %, 5 slots, 30 bars, 3R, 1000 start), and a live
vs research indicator-frame check (311 common BTC bars, relative deltas 0.0,
same signal state). 91 paper tests pass (29 new).

### 2.3 Independent audit and runtime safety

Free Pi (GLM 5.3 Flash, `free_unlimited`) audited the implementation at
`00b36f0` and returned **ACCEPT**, with one pre-start checklist. The checklist
was executed before any service was started:

- `--once` in throwaway directories for both variants: exit 0, `variant` and
  `rule` recorded, `state.json` mode 600, lock released, `health.status=ok`,
  equity 1000, no writes outside the temp dir, original C2 state unchanged;
- units installed (`ProtectSystem=full`, `ProtectHome=read-only`, `PrivateTmp`,
  `NoNewPrivileges`, `ReadWritePaths` only the book's directory), separate
  `C2_PAPER_DIR`s;
- both services enabled and started at **2026-12-15T03:47Z**; one restart test
  on the tailwind book preserved `processed`/`last_bar` and advanced cycles with
  no duplicate events; original `vizhi-c2-paper` and all staging services
  remained active.

**Pre-start timeline (UTC, from artifact mtimes / systemd / state files):**
parity JSON 03:40:13 → implementation audit finished 03:46:11 (ACCEPT) →
sandbox `--once` state directory written 03:46:55 (mode 700, state 600) →
book state files created 03:47:42/43 → service starts 03:47:38 and (after the
restart test) 03:48:11 → runtime-safety snapshot file written 03:48:40 to
capture post-start health/cycles as well. The sandbox and audit checks precede
the first service start; the snapshot itself is a post-start record.

Forward evidence is collected naturally by the running books; **no trade was
fabricated and the clock was not accelerated**. Status snapshot lives in
`FORWARD_PAPER_TRADING_STATUS.md`.

---

## 3. 730-day baseline completion — and the Adaptive downgrade

The pending V17 730-day window was completed on the fixed-funding harness:
10 pairs, 1 h Binance candles, 2,190 settled funding events per pair, complete
coverage, `validation_ok=true`. BTC spent the 730 days in all three regimes
(4 h bars: bull 1,158, range 1,682, bear 1,534).

| Strategy | n | Win % | Exp R | PF | Max DD | Bootstrap P(E≤0) | Span folds (exp R) | Positive months |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| Supply & Demand V1 | 604 | 32.5 | −0.179 | 0.76 | −112.9 R | 99.7 % | −0.132 / −0.104 / −0.257 / −0.228 | 6/25 |
| Supply & Demand V2 | 241 | 40.2 | −0.202 | 0.69 | −49.3 R | 98.9 % | −0.461 / +0.161 / −0.356 / −0.226 | 7/25 |
| Supply & Demand Unified | 238 | 42.0 | −0.139 | 0.78 | −32.7 R | 93.9 % | −0.225 / −0.096 / +0.010 / −0.294 | 8/25 |
| **Adaptive Pro** | 204 | 29.4 | **+0.094** | **1.12** | −61.8 R | **39.8 %** | **−0.533 / −0.460 / +0.256 / +1.047** | **6/22** |

**This changes Adaptive's classification.** The V17 365-day figure (+0.737 R,
PF 2.17) was the last of the four folds; over the full two years the same
frozen strategy earns +0.094 R per trade (PF 1.12) with bootstrap
P(E≤0) = 39.8 % and three of four folds negative, and only 6 of 22 months
positive. It fails the pre-registered gates (PF < 1.15, P(E≤0) > 0.10, fewer
than 60 % of folds positive). Adaptive is therefore **INSUFFICIENT_EVIDENCE**
over a two-year window; its existing staging paper book is preserved unchanged
and no new rule or book is proposed. Supply & Demand is confirmed REJECTED:
all three full-window expectancies are negative (PF 0.69–0.78, P(E≤0) 93.9–
99.7 %) and 10 of 12 span folds are negative (V1 4/4, V2 3/4, Unified 3/4).
Folds (all trades included, last fold bounded only above) and the bootstrap
are computed by `tools/v18_win730_summary.py` and stored in `win730_summary.json`.

---

## 4. Adaptive Pro — the one-month dependence

**Diagnosis.** 365 d: +71.52 R over 97 trades (monthly buckets by exit
month); **June 2026 alone is +54.20 R (75.8 %)**; 6 of 11 active months
positive; monthly HHI 0.657. June is 16 SHORT trades (68.8 % win) across 9
pairs; three gap-through-target shorts
entered 2026-06-04 04:00 (ETH +15.75 R, LINK +11.47 R, XRP +10.99 R) are
**70.5 % of June**. The structure is a crash-capture month, not a normal month.

**Two-year context.** The completed 730-day baseline (§3) shows the June-2026
windfall is what makes the 365-day window positive: over two years the same
strategy earns +0.094 R per trade, three of four folds are negative and
P(E≤0) is 39.8 %. The analysis below therefore treats the June dependence as a
symptom of period-dependence, not a fixable defect.

**What survives portfolio rules.** The V17 replay ran each pair independently;
the live book has slots and a same-side cap. With `portfolio_sim` MTM (1 h
marks), 0.5 % risk:

| Case | Trades | Return | Max DD | June return | June share of R (slot sim) |
|---|---:|---:|---:|---:|---:|
| unconstrained 0.5 % | 93 | +37.3 % | 6.6 % | +25.3 % | — |
| **live-like** 0.5 %, 3 slots, same-side 2 | 66 | +29.2 % | 4.4 % | +15.7 % | **57.3 %** |
| same-side 1 | 40 | +12.8 % | 4.5 % | +9.4 % | — |
| live-like at 2 % risk | 66 | +148.7 % | 16.8 % | +61.8 % | — |

The live constraints already cut June's share from 76 % to 57 % of R and the
drawdown from 6.6 % to 4.4 %; they do not remove the dependence.

**Pre-registered test: monthly profit lock.** Once month-to-date
realised R reaches +T, new risk is halved for the rest of the month (reset each
month). Same trades/entries/exits — a risk-layer rule:

| Variant | Total R | June R | June share | Max DD (R) | OOS (last 30 %) R |
|---|---:|---:|---:|---:|---:|
| no lock | 53.92 | 30.92 | 57.3 % | −8.65 | 25.65 |
| lock +5 R | 37.87 | 19.54 | 51.6 % | −7.60 | 22.88 |
| lock +10 R | 58.63 | 33.15 | 56.5 % | −7.60 | 26.54 |
| lock +15 R | 56.69 | 33.15 | 58.5 % | −8.65 | 25.65 |

**Result: NOT SUPPORTED.** No threshold meets the pre-registered gate (OOS
total not lower than baseline, June share falls materially, year positive).
`+5 R` cuts June's share to 51.6 % but loses 16.05 R of the year and 2.77 R
out of sample; `+10 R` preserves OOS (+0.89 R) and lowers drawdown to −7.60 R,
but June's share falls only from 57.3 % to 56.5 % (−0.8 pp, not material);
`+15 R` makes the share worse (58.5 %). An implementation check caught that the
first version credited a trade's eventual R at entry instead of at exit
(look-ahead); booking realised R only on exit removed the apparent gain.
Recommendation: no rule change; no lock enabled.

The earlier Adaptive variants remain rejected: pair/BTC trend-structure filters
add +0.09–0.15 R in-sample but only +0.02–0.04 R out of sample; funding-tailwind
rejected (n=13, holdout negative).

---

## 5. C2 Funding Tailwind — the negative quarter and regime robustness

**What the Jun–Sep 2026 quarter was.** It was negative for the whole family,
not for the filter alone: baseline −0.169 R (81 trades), funding tailwind
−0.401 R (24 trades), short-only −0.341 R (21 trades). The quarter is a
whipsaw: of the 24 tailwind trades, **16 stopped out, 8 timed out at a small
loss or gain and none reached target**; BTC was mostly "bear" by EMA structure
but price kept pausing and reversing.

**Regime robustness** (full history 2024-10 → 2026-12, causal BTC/regime
features from closed 4 h bars before entry):

| Cut | Baseline exp (n) | Funding tailwind exp (n) | Short-only exp (n) |
|---|---:|---:|---:|
| BTC bear | +0.005 (315) | +0.272 (162) | +0.280 (161) |
| BTC bull | +0.015 (288) | +0.300 (39) | +0.917 (18) |
| BTC range | +0.194 (247) | +0.244 (120) | +0.292 (111) |
| BTC vol high | +0.160 (314) | +0.421 (111) | +0.452 (105) |
| BTC vol low | −0.067 (240) | +0.121 (85) | +0.145 (70) |
| BTC vol mid | +0.067 (296) | +0.223 (125) | +0.316 (115) |
| LONG side | −0.023 (365) | **−0.290 (31)** | not taken |
| SHORT side | +0.129 (485) | +0.324 (290) | +0.324 (290) |

**Verdict of the pre-registered robustness rule** (variant better than baseline
in every cut with n ≥ 8): funding_tailwind 7/8 (only the LONG side fails);
**short-only 7/7 — better than baseline in every trend, volatility and side
cut**. The edge is not regime-specific; the negative quarter is a common
whipsaw period. The post-hoc short-only refinement is the cleaner book and is
the one whose forward evidence matters most.

The 365 d window also has a positive last 90 d (+0.715 R) and 730 d +0.284 R;
the caveats (negative Q3, post-hoc short-only, threshold chosen on the same
history) remain in the ledger.

---

## 6. New mechanism research

Pre-registered before running; 4 h resampled Binance perps, 20 pairs,
730 days, 0.07 %/side + settled funding, next-open entry, stop-first, gaps at
open. Development = 2024-12-15 → 2026-06-14; **reserved holdout** =
2026-06-14 → 2026-12-15 (not used for any threshold).

| Mechanism | n | Exp R | PF | Dev exp | Holdout exp (n) | Status |
|---|---:|---:|---:|---:|---:|---|
| MOM_BREAKOUT_4H (Donchian-20 + EMA50/200) | 1926 | +0.010 | 1.01 | +0.037 | −0.062 (528) | **REJECTED** |
| TREND_RETEST_4H (breakout + retest held) | 1714 | −0.027 | 0.96 | −0.069 | +0.091 (453) | **REJECTED** |
| **VOL_EXPANSION_4H** (ATR percentile crossing 70 + EMA200) | 1203 | **+0.197** | **1.36** | +0.248 | **+0.048 (303)** | **PROMISING_RESEARCH_CANDIDATE** (weakening) |
| MEANREV_RSI2_RANGE_4H (RSI2 extreme + ADX<20) | 777 | −0.073 | 0.70 | −0.061 | −0.104 (221) | **REJECTED** |
| FUNDING_DIVERGENCE_4H (3-day funding z ≥ 1.5 vs EMA50) | 31 | +0.060 | 1.10 | +0.124 | −0.546 (3) | **INSUFFICIENT** (holdout negative, too few) |

**VOL_EXPANSION_4H detail (complete-funding rerun).** Win 42.4 %; windows:
30 d −0.383, 90 d +0.058, 180 d +0.044, 365 d +0.176, 730 d +0.197; four span folds
all positive (+0.331 / +0.073 / +0.358 / +0.048); **all 20 pairs positive**
(+0.033 … +0.514); LONG +0.145 (324) and SHORT +0.217 (879); stationary
bootstrap P(E≤0) = **0.5 %**; doubled-fee stress (2× total cost) +0.156 R /
PF 1.27 (3× cost still +0.115 R / PF 1.19); 7 of 13 months positive.
**Independent-venue cross-check** on Gate perps (180 d funding window, 8
pairs): n=126, +0.134 R, PF 1.24, 7 of 8 pairs positive. The caveat is decay:
holdout expectancy is a fifth of development and the 30-day window is
negative; the DD p95 at 1 % risk is 59 % (would need ≤ 0.25–0.5 % risk). It is
a candidate for the next forward-research slot, not for a live change.

**Funding corrections applied to all mechanism-family studies.** (1) The
first V18 run of `v18_mechanisms.py`, `v18_vol_expansion_gate.py` and
`v18_oi_divergence.py` converted epoch milliseconds with a bare
`pd.Timestamp(int)`, which interprets them as nanoseconds (~1970), so **zero
funding was charged**. Fixed (`unit='ms'`), data end frozen for reproducible
730-day windows. (2) Continuation review found that 10 of the 20 Binance
funding caches contained only the last 365 days, so 324 early trades in
`mechanisms_4h.json` had no funding history and were silently treated as zero
funding on those pairs. The full 730-day public funding history was fetched for
all 20 pairs (2,196 events/pair, coverage from 2024-12-14 to 2026-12-15),
`v18_mechanisms.py` now **fails closed** on incomplete funding coverage, and
all mechanism studies, robustness, overlay and portfolio evidence were rerun.
Verdicts are unchanged; exact numbers in this report are the corrected ones.
A doubled-cost stress uses exactly 2× fees and a 3× stress is reported too;
`tools/v18_mechanisms_robustness.py` reproduces the robustness table.

**OI–price divergence pilot (Gate, 180 d, 8 pairs).** Gate publishes only
~180 days of open-interest history (Binance 30 days), so this is a pilot. The
pre-registered flow-reversal hypothesis (price move ≥ 3 % with OI *falling*
≥ 1 % → trade with the move) is **REJECTED**: n=272, −0.054 R, PF 0.91. The
diagnostic control (same price move with OI *rising*) was positive —
n=268, +0.160 R, PF 1.27 — but the recent 90 days are flat (+0.017 R), only
6 of 8 pairs are positive and it was not a pre-registered hypothesis; it is
recorded as an **unconfirmed lead** requiring a fresh rule and longer OI
history, not as a candidate.

---

## 7. Portfolio-level performance (365 days, MTM, 0.5 % risk, 5 slots)

`tools/v18_portfolio.py` runs the capital-constrained simulator with 4 h
mark-to-market equity on every book; each trade's R contains its own costs
and funding. Window 2025-12-15 → 2026-12-15.

| Book / combination | Trades | Return | Max DD | Positive months | Worst month |
|---|---:|---:|---:|---:|---:|
| Adaptive alone | 80 | +31.8 % | 5.4 % | 6/11 | −3.2 % |
| C2 baseline alone | 249 | +29.5 % | 12.3 % | 9/13 | −9.6 % |
| C2 funding tailwind alone | 128 | +22.6 % | 6.3 % | 8/13 | −3.5 % |
| C2 short-only alone | 110 | +25.2 % | 5.6 % | 8/12 | −3.0 % |
| Volatility Expansion alone | 313 | +22.4 % | 11.7 % | 8/13 | −7.5 % |
| Golden Oil (executable, funded) alone | 91 | +18.7 % | 4.4 % | 8/13 | −1.1 % |
| **Adaptive + C2 funding tailwind** | 184 | **+60.2 %** | **7.8 %** | 9/13 | −3.4 % |
| **Adaptive + C2 short-only** | 167 | **+62.8 %** | **6.6 %** | 9/13 | −2.9 % |
| Adaptive + C2 funding + Gold | 232 | +58.3 % | 7.5 % | 9/13 | −3.7 % |
| Adaptive + C2 funding + Vol Expansion | 404 | +50.6 % | 12.5 % | 8/13 | −5.7 % |
| All five books | 403 | +33.6 % | 13.0 % | 9/13 | −6.1 % |

Daily realised-R correlation (302 active days): Adaptive–C2-FT 0.089,
Adaptive–C2-short 0.100, C2-FT–C2-short 0.942 (same family), Adaptive–Vol
Expansion 0.292, C2-FT–Vol Expansion 0.113, Gold vs everything ≤ 0.09. The
funding filter roughly halves C2's drawdown at the same risk; the two-book
crypto portfolio (Adaptive + C2 short-only) earns ~2× either book (62.8 % vs
31.8 % and 25.2 %) at a drawdown of 6.6 %, slightly above either book alone
(5.4 %, 5.6 %) but well below C2 baseline (12.3 %). After the exit-timestamp
fix, Volatility Expansion holds its positions and is no longer a near-zero
correlation diversifier in the portfolio: adding it at full 0.5 % risk lowers
the combined return and raises drawdown (Adaptive + C2-FT 60.2 %/7.8 % vs
50.6 %/12.5 % with Vol Expansion; all five 33.6 %/13.0 % vs two-book
62.8 %/6.6 %). Gold in this table is the funding-adjusted executable stream
(`gold_executable_funded.json`; Gate XAU older trades charged the median
published rate).

---

## 8. Classification

| Strategy | 730 d / 365 d evidence | Class |
|---|---|---|
| C2 Funding Tailwind | 730 d +0.284 R (PF 1.49), 365 d +0.334 R (PF 1.61), holdout +0.715 (n=55), 3/4 in-window quarters, 4/4 full-history quarters, 7/8 regime cuts | **PROMISING_RESEARCH_CANDIDATE** — forward paper book running since 2026-12-15T03:47Z |
| C2 Short-only Funding Tailwind | 730 d +0.348 R (PF 1.63), 365 d +0.415 R (PF 1.81, P(E≤0) 0.9 %), 730 d P(E≤0) 0.3 %, 7/7 cuts better than baseline; post-hoc refinement disclosed | **PROMISING_RESEARCH_CANDIDATE** — forward paper book running since 2026-12-15T03:47Z |
| Adaptive Pro | 365 d +0.737 R, PF 2.17 — but **730 d +0.094 R, PF 1.12, P(E≤0) 39.8 %, 1/4 folds positive**; June = 75.8 % of the 365-day R | **INSUFFICIENT_EVIDENCE** (downgraded by the 730-day window) — existing paper book preserved unchanged; monthly profit lock tested and **not supported** |
| Volatility Expansion 4H | +0.197 R 730 d, PF 1.36, every pair/fold positive, doubled cost +0.156 (3× +0.115), holdout only +0.048 | **PROMISING_RESEARCH_CANDIDATE** (decaying; no forward book yet) |
| Golden Oil | executable +0.27–0.67 R per instrument (n=20–47), funded (median-rate fallback on 13 older Gate trades), doubled-cost +0.22 to +0.62 R (all 5 positive); Gate XAU sensitive to median-charged trades | **INSUFFICIENT_EVIDENCE** (paper only) |
| OI-build control (post-hoc) | +0.160 R 180 d pilot, recent 90 d flat, 6/8 pairs | **INSUFFICIENT_EVIDENCE** (unconfirmed lead) |
| Supply & Demand V1 / V2 / Unified | 730 d: −0.179 / −0.202 / −0.139 R, PF 0.76 / 0.69 / 0.78, P(E≤0) 99.7 / 98.9 / 93.9 % | **REJECTED** (retired) |
| Momentum breakout 4H / Trend retest 4H / RSI2 mean reversion / Funding divergence 4H / OI flow reversal | holdout ≤ 0 or negative full-window / too few | **REJECTED** (or INSUFFICIENT for the rare one) |
| **Vol Expansion + funding tailwind (V18-CONT-1)** | 328 trades, +0.479 R, PF 2.07, dev +0.496, holdout +0.412 (67), 20/20 pairs, 4/4 folds, doubled cost +0.440, MC P(E≤0) 0.0 %, DD95 19.3 % | **PROMISING_RESEARCH_CANDIDATE** (post-hoc overlay; no forward book) |

No strategy is `QUALIFIED_FOR_PAPER_TEST` in the sense of "cleared by forward
evidence": the two C2 candidates are **in** paper test, the 100-closed-trade
floor is untouched, and no promotion is proposed. The 80 % monthly win-rate
aspiration is not reached under either reading — monthly consistency (best:
C2 short-only 73 % of active months; portfolio-level 9/13 = 69 % positive
months) or overall trade win rate (best surviving candidate C2 short-only
48.2 % in 365 d) — and it was not forced.

---

## 9. Limitations

1. The C2 filter threshold and the short-only refinement were chosen on the
   same history that evaluates them; forward paper is the independent test now
   running. The threshold gradient and 7/7 cut robustness are mitigations, not
   proof.
2. The new-mechanism development/holdout split reserves Jun–Dec 2026 for these
   rules, but that period has already been observed in aggregate for other
   strategies; it is fresh for these rules only.
3. Gate OI history is limited to ~180 days and Binance OI to 30 days, so the
   OI study cannot be long-window replicated.
4. Golden Oil samples remain 20–47 executable trades per instrument; Gate's
   179-day funding-history floor leaves 9 (XAU) and 4 (CL) older trades on the
   median-rate fallback (13 of 141). The portfolio uses the funding-adjusted
   executable stream (`gold_executable_funded.json`), verified per instrument
   against `gold_qualification.json`.
5. Portfolio results use 4 h mark-to-market; funding on open positions is
   accrued at settlement (booked in R) not daily.
6. Forward books have just started: zero closed trades at the time of writing.
   No forward evidence exists to qualify them.
7. The pre-start sandbox `--once` run was not saved as a standalone artifact;
   its evidence is the throwaway state directory mtime (03:46:55) described in
   the timeline, the implementation audit's §D plan (finished 03:46:11) and
   the post-start runtime-safety snapshot. No claim beyond that is made.
8. An early version of the mechanism-family tools omitted funding because of
   a millisecond/nanosecond timestamp bug; it was fixed and all affected
   results in this report are from the corrected reruns. The portfolio Vol
   Expansion rows also changed materially when exit timestamps were fixed.

---

## 10. Reproducibility

```
# engine parity (edge-research-v4 @ 00b36f0)
cd /home/ubuntu/edge-research-v4
/home/ubuntu/edge/.venv/bin/python tools/research_v4/c2_variant_parity.py \
  --evidence /home/ubuntu/edge-research-v5/research/external_tech/evidence/strategy \
  --json /tmp/parity.json --signal-parity
# tests
cd /home/ubuntu/edge-research-v4 && PYTHONPATH=tests \
  /home/ubuntu/edge/.venv/bin/python -m pytest tests/test_c2_paper_engine.py \
  tests/test_c2_variant_engine.py tests/test_paper_upgrades.py tests/test_paper_funding.py \
  tests/test_paper_risk.py tests/test_paper_execution_rules.py -q
# research analyses (edge-v18; use the research interpreter)
PY=/home/ubuntu/edge-v14/.venv/bin/python
cd /home/ubuntu/edge-v18
$PY tools/v18_adaptive_concentration.py --json research/external_tech/evidence/v18/adaptive_concentration.json
$PY tools/v18_adaptive_lock.py --json research/external_tech/evidence/v18/adaptive_lock.json
$PY tools/v18_c2_regime.py --json research/external_tech/evidence/v18/c2_regime.json
$PY tools/v18_mechanisms.py --pairs 20 --json research/external_tech/evidence/v18/mechanisms_4h.json
$PY tools/v18_mechanisms_robustness.py
$PY tools/v18_vol_expansion_gate.py
$PY tools/v18_oi_divergence.py --pairs 8 --json research/external_tech/evidence/v18/oi_divergence_pilot.json
$PY tools/v18_gold_funded_trades.py
$PY tools/v18_portfolio.py --json research/external_tech/evidence/v18/portfolio.json
$PY tools/v18_win730_summary.py
$PY tools/v18_forward_status.py --json research/external_tech/evidence/v18/forward_status.json \
  --md research/external_tech/evidence/v18/forward_status.md
$PY tools/strategy_qualification.py --venue binance --bars 17520 \
  --pairs 10 --json research/external_tech/evidence/strategy/win730.json
```

Evidence: `research/external_tech/evidence/v18/` and
`research/external_tech/evidence/strategy/`. Audit register:
`INDEPENDENT_STRATEGY_AUDIT.md`; experiment register:
`STRATEGY_EXPERIMENT_LEDGER.md`.
