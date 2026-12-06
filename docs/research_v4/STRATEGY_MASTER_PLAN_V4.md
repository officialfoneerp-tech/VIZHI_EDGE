# VIZHI EDGE — STRATEGY MASTER PLAN V4

Branch `research/strategy-v4` · worktree `~/edge-research-v4` · base `1b82159`
Period: 2026-12-05 · Status: research only. **No strategy is promoted to live
trading by this document.**

Owner targets: positive net expectancy, profit factor ≥ 1.5, portfolio maximum
drawdown ≤ 10 %, robustness over time/venue/instrument, no forced profitability
and no overfitting. This plan reports what the data supports, including the
parts that fail.

---

## 1. Executive verdict (all figures net of real funding, fees, spread/impact)

| Strategy family | Evidence window | n | Expectancy | PF | Portfolio DD | Verdict |
|---|---|---:|---:|---:|---:|---|
| Adaptive (shipped defaults, corrected BTC leader) | full 4.2 y | 318 | **+0.06 R** | 1.077 | −44.7 R | **REJECT as shipped** |
| Adaptive | 2022-09→2024-12 (DEV) | 152 | −0.01 R | 0.993 | — | no edge |
| Adaptive | 2025-01→2025-10 (VAL) | 70 | −0.37 R | 0.565 | — | **loses** |
| Adaptive | 2025-11→2026-12 (HOLD) | 96 | +0.46 R | 1.758 | — | only positive window |
| S&D V1 / V2 / Unified | 12k-bar Binance + Gate | see §4 | negative | <1 | — | **REJECT** (unchanged) |
| Gold/oil Donchian (all-in costs) | perps 2026 + PAXG 5 y | 5–33 | +0.36…+0.93 R | 1.49–2.64 | — | **INSUFFICIENT EVIDENCE** |

The headline finding is uncomfortable and therefore stated first: **the
shipped Adaptive rule's profitability does not survive a 4.2-year history with
the leader join corrected and real costs applied.** Its entire net profit is
concentrated in the last ~13 months — the window on which the rule was
originally chosen. Answers to the ten questions follow the evidence, not the
hope.

---

## 2. Method (what makes these numbers trustworthy)

### 2.1 Data
- Binance USDT-M perpetual 1h, 8 core pairs × **36,792 bars** (2022-09-24 →
  2026-12-04), 0 gaps, 0 duplicates; settled funding complete for all 8
  (4,599–4,674 events, median interval 8 h, max gap 8 h).
- Gate.io 1h, 20 pairs × 9,000 bars (2025-11-25 → 2026-12-04). Gate's public
  funding endpoint refuses queries older than 180 days: coverage starts
  **2026-06-09**. Every Gate claim before that date is inspection-only for
  costs and is labelled as such.
- Gold/oil: Gate XAU/CL, Binance XAU/CL perps (4h) **plus 12,985 PAXG bars
  from 2021-01-01** — the committed gold artifact only had 3,704 bars because
  of a pagination defect; V4 re-fetches the full series.
- Integrity: `docs/research_v4/evidence/dataset_manifest_v4.json` records
  sha256, bar count, gaps, duplicates and funding coverage per series.

### 2.2 Engine
The real strategy code (`SupplyDemand.check_entry`, `SupplyDemandV2`,
`SupplyDemandUnified`, `AdaptiveStrategy.check_entry`) runs on the same
250-bar frame the live engine hands it. Evidence that V4 did not drift:
`tools/research_v4/verify_engine.py` reproduces the shipped
`strategy_matrix.replay_pair` **trade for trade at zero fees** (identical
entries, exits, reasons) before costs are added.

### 2.3 Execution costs
- Fees, public VIP-0: maker 0.02 %, taker 0.05 % per side (both venues).
- Half-spread by liquidity tier: 0.5 bp majors, 1.0 bp tier-2, 2.5 bp others.
- Market impact: `8 × sqrt(order_notional / signal_bar_quote_volume)` bps,
  capped at 12 bp. The signal bar is the last closed bar before entry; entry and
  exit bar volumes are future information and are not used. Order notional is sized the way the risk engine sizes it
  (risk$ / stop distance), so a $1,000 book pays almost no impact and the
  model does not manufacture an unrealistic penalty at small size.
- Funding: the venue's **actual settled events**, charged for every settlement
  in `(entry_available, exit_available]`. A trade whose holding period is not
  covered by a settlement series is flagged `funding_complete=False` and
  excluded from validated metrics rather than assumed free.
- Entry/exit maker-taker split: Adaptive rests a limit at its level (maker in,
  maker on target, taker on stop); S&D's close-through fill is charged as
  taker; stops always pay taker + spread + impact; gap-throughs fill at the
  opening print.

### 2.4 Causality
- A 1h candle stamped T is usable at T+1h. Entries are labelled at that time.
- The Adaptive leader window is built with `searchsorted` on **close times**,
  never by row position; `assert_leader_causality` raises if any decision saw
  a leader bar that closed after it. Every Adaptive run in this plan passed
  that assertion (37k+ decisions per pair).

### 2.5 Engine correctness (audit fixes, 2026-12-05)

Five defects were found before any new hypothesis was judged:

1. **Incomplete 4h buckets** were kept when the feed's last bucket had 1–3
   hourly bars. `resample_4h` now drops every bucket with fewer than four 1h
   bars; zero were dropped in the archived series, but a live partial bar can
   no longer create or veto a signal.
2. **ATR was read from the entry bar** in H10/H11. It now uses ATR(14) from the
   closed signal bar.
3. **Funding coverage** is checked per trade. A trade that enters before the
   first settlement or exits after the last one is excluded, not assumed free.
   Six Binance trades were excluded by this rule; Gate now uses only 158 funded
   trades instead of 318.
4. **Impact volume** used the entry or exit bar's volume. It now uses the
   signal bar's quote volume, the only volume known at decision time.
5. **Diagnostic read failures** in the entry-block and Adaptive-stage counters
   now force `UNVERIFIED`; they can no longer look like signal starvation.

Every H8 number in this plan was regenerated after these fixes
(`crypto_trend_v4_fixed.json`, `crypto_trend_gate_v4_fixed.json`).

### 2.6 Windows and gates
Frozen before results: DEVELOPMENT 2022-09-24→2024-12-31, VALIDATION
2025-01-01→2025-10-31, HOLDOUT 2025-11-01→2026-12-04. Acceptance gates:
expectancy > 0, PF ≥ 1.5, portfolio DD ≤ 10 %, both validation halves
positive, survives 2× cost stress, not dependent on the two best pairs,
n ≥ 30, holdout same sign. See `PREREGISTRATION_V4.md` (digest
`67cd1ec3…60dba6`).

---

## 3. Task 1 — Adaptive replay with the corrected, timestamp-aligned BTC leader

All eight pairs, 4.2 years, real funding, maker entry / taker stop:

| Pair | n | Total R | Expectancy | PF |
|---|---:|---:|---:|---:|
| ETH | 34 | **+25.94** | +0.763 | — |
| BNB | 44 | **+14.87** | +0.338 | — |
| SOL | 33 | +1.98 | +0.060 | — |
| BTC | 37 | +0.36 | +0.010 | — |
| ADA | 45 | −3.33 | −0.074 | — |
| DOGE | 40 | −5.45 | −0.136 | — |
| XRP | 48 | −6.66 | −0.139 | — |
| LTC | 37 | −9.80 | −0.265 | — |
| **Total** | **318** | **+17.92** | **+0.056** | **1.077** |

- Removing the two best pairs (ETH, BNB) leaves **−22.9 R over 240 trades**.
- By frozen window: DEV −0.82 R (PF 0.993), VAL −25.76 R (PF 0.565),
  HOLD +44.49 R (PF 1.758).
- The same 4.2-year run sliced to the last 12,000 bars reproduces the
  committed sample size exactly — 126 trades, +0.248 R expectancy, PF 1.369 —
  so the corrected join did not materially change *that* window's result; what
  changes the verdict is evaluating the rule on the 3.2 years it was never
  fitted to.
- **Conclusion:** the previously cited Adaptive profitability is a
  last-13-months phenomenon produced by two pairs. The corrected leader join
  removes the leakage concern but does not rescue the edge. Adaptive is
  **not recommendable as-is**, and the 2026 paper record will not by itself
  prove otherwise.

---

## 4. Task 3 — Rebuilt baseline (corrected engine, all-in costs)

### 4.1 Binance, last 12,000 bars (2025-07-22 → 2026-12-04), 8 pairs

| Strategy | n | Expectancy | PF | Total R | Max DD (R) | Pairs positive |
|---|---:|---:|---:|---:|---:|---:|
| Supply & Demand V1 | 329 | −0.195 | 0.746 | **−64.0** | −72.7 | 2 / 8 |
| Supply & Demand V2 | 143 | −0.105 | 0.838 | **−15.0** | −22.0 | 4 / 8 |
| Supply & Demand Unified | 144 | −0.067 | 0.891 | **−9.7** | −14.1 | 3 / 8 |
| Adaptive | 126 | +0.248 | 1.369 | +31.3 | −22.1 | 5 / 8 |

The S&D family is **rejected again** under the corrected engine and real funding —
no variant reaches PF 1.0, let alone 1.5. This reproduces the earlier rejection
with better costs, not a new conclusion.

### 4.2 Gate.io, funding-covered window (2026-06-09 → 2026-12-04), 8 pairs

| Strategy | n | Expectancy | PF | Total R |
|---|---:|---:|---:|---:|
| Supply & Demand V1 | 140 | −0.247 | 0.684 | −34.6 |
| Supply & Demand V2 | 42 | +0.045 | 1.071 | +1.9 |
| Supply & Demand Unified | 39 | +0.038 | 1.060 | +1.5 |
| Adaptive | 35 | **+0.611** | **2.080** | +21.4 |

Adaptive's Gate result in this 6-month window is strong, and Binance's same
window gives +0.330 R at PF 1.508 on 42 trades — two venues agreeing. But
removing the two best pairs leaves **−1.35 R** on Binance, and the 2025
validation window is still deeply negative. Venue agreement does not repair a
regime- and pair-dependent edge.

Gate's pre-2026-06 trades are unfunded by the venue's own limit; those rows
exist in the evidence JSON but are excluded from every number above.

---

## 5. Task 2 — Gold and oil validation under all-in costs

Rule (frozen): Donchian-20 breakout with EMA50/EMA200 direction, next-bar open
entry, stop 3 %, target 10 %, stop wins ambiguous bars, gap fills at the open.

| Instrument | Window | n | Exp R | PF | Total R | Funding/trade |
|---|---|---:|---:|---:|---:|---:|
| Binance PAXG (spot, **long-only**) | 2021-01 → 2026-12 | 33 | +0.933 | 2.642 | +30.8 | n/a |
| Binance XAU perp | 2025-12 → 2026-12 | 15 | +0.363 | 1.489 | +5.4 | +0.045 |
| Binance CL perp | 2026-04 → 2026-12 | 19 | +0.407 | 1.619 | +7.7 | −0.037 |
| Gate XAU perp, funding-covered | 2026-06 → 2026-12 | 5 | +0.829 | 2.391 | +4.1 | −0.131 |
| Gate CL perp, funding-covered | 2026-06 → 2026-12 | 15 | +0.805 | 2.459 | +12.1 | −0.056 |

**PAXG non-executable shorts removed.** The earlier artifact simulated 21
short trades on a spot token that cannot be sold short. Long-only by window:
DEV +7.13 R (PF 1.760, n=14), VAL +15.66 R (PF 4.756, n=10), HOLD +8.01 R
(PF 2.538, n=9). Cost stress 2×/3× shifts PF by < 0.04 — against a 3 % stop the
spread is noise; **funding is the larger new cost on the perps**.

Verdict `INSUFFICIENT_EVIDENCE`: tradable perp samples are n = 5–19, Binance
XAU misses the PF 1.5 gate at 1.489, and Gate's funding-covered samples are far
below n≥30. The five-year PAXG record is long-only and executable as spot, but
it is a token proxy, not a perpetual, and has no funding cost. No gold/oil
instrument reaches a validated PF ≥ 1.5 on adequate independent history.

---

## 6. Tasks 5–9 — Improvements, validation, rejection

Every hypothesis below was frozen in `PREREGISTRATION_V4.md` before its run.
Development numbers are shown to make the overfitting risk visible; the verdict
is decided on VALIDATION only.

### 6.1 H3 / H4 — trailing and hybrid exits on Adaptive (same entries)

| Variant | DEV total R | DEV PF | VAL total R | VAL PF | Verdict |
|---|---:|---:|---:|---:|---|
| Shipped fixed 2.6R target | −0.8 | 0.993 | −25.8 | 0.565 | baseline |
| H3 trail 2×ATR, no target | **+19.9** | 1.289 | **−20.6** | 0.453 | **REJECT** |
| H3-diagnostic trail 1.5×ATR | +12.1 | 1.214 | −15.2 | 0.521 | reject (diagnostic) |
| H3-diagnostic trail 3.0×ATR | +10.5 | 1.119 | −25.4 | 0.426 | reject (diagnostic) |
| H4 hybrid (target + trail) | +17.3 | 1.249 | −20.3 | 0.487 | **REJECT** |

The trail converts a flat development period into +19.9 R and then loses in
validation exactly like the base rule. This is the clearest demonstration in the
whole study of why the two-window protocol exists: the improvement was real on
the data that suggested it and absent on data that did not.

### 6.2 H6 / H7 — entry-quality and funding filters

- **H6 (skip entries extended > 1 ATR beyond the 20-bar high): INAPPLICABLE.**
  Adaptive entries are *retest* fills, not breakout chases: measured extension
  at entry has median −1.46 ATR and maximum −0.26 ATR, i.e. no entry is ever
  above the range. The filter removes nothing. Recorded as a wrong premise, not
  as a failed strategy.
- **H7 (skip when trailing funding > 0.03 %/8h against the side): REJECT.**
  Development −4.0 R (worse than base −0.8 R); validation a no-op. Funding is
  too small relative to a 2–5 % stop for this filter to matter.

### 6.3 H8 — time-series trend following on crypto (corrected engine)

| Window | n | Expectancy | PF | Total R |
|---|---:|---:|---:|---:|
| Development | 705 | +0.086 | 1.111 | +60.4 |
| Validation | 304 | +0.129 | 1.170 | +39.3 |
| Holdout (single read) | 375 | +0.050 | **1.065** | +18.9 |
| **Full 4.2 y** | **1,384** | **+0.086** | **1.111** | **+118.6** |

These are the post-audit numbers. The earlier 1.130/+138.5 figure used six
trades without complete funding coverage and future volume for impact; the
correction lowers the holdout PF from 1.133 to 1.065.

- All eight pairs are still positive over the full history, but the holdout is
  now marginal. The rule is not a two-pair artefact; it is a weak-edge artefact.
- Same-date cross-venue check (2026-06-09 → 2026-12-04, fully funded): Binance
  PF 1.238 (+27.9 R, n=157) vs Gate PF 1.228 (+27.1 R, n=158). Both venues
  agree, and both are below 1.5.
- **Gate result: FAIL** on PF in every window. Six unfunded early Gate trades
  are excluded; the earlier 318-trade Gate sample was not fully funded.
- Cost stress: 2×/3× spread+impact moves PF by ~0.01. The gap is payoff, not
  cost.

### 6.4 H10 / H11 — exits on the trend rule

| Variant | Full PF | Holdout total R | Verdict |
|---|---:|---:|---|
| H8 base (fixed 10 % target) | 1.111 | +18.9 | reference |
| H10 trail 2×ATR, no target | 1.091 | **−14.1** | **REJECT** |
| H11 hybrid | 1.037 | **−12.0** | **REJECT** |
| Diagnostic trail 1.5 / 3.0 ATR | 1.008 / 1.108 | −9.8 / −19.0 | reject |

Trailing exits reduce profit here. The fixed target is not the problem; forced
re-entry after a trail-out pays the spread more often than the extra tail pays
for it.

### 6.5 H12 — drawdown ladder instead of a binary halt

| Book (risk sized to ~10 % DD) | Binary halt at 10 % | Risk ladder |
|---|---:|---:|
| Crypto trend | −2.4 % return, 10.5 % DD (1,130 rejected, book dead) | +21.8 % return, 8.5 % DD |
| Crypto + gold combined | +39.6 % return, 10.8 % DD | **+19.6 % return, 8.9 % DD** |

The ladder prevents the permanent halt and holds drawdown inside budget, but on
the crypto-only book it earns less per unit of drawdown than a correlation guard
alone (+37.6 % at 10.1 % DD). **Verdict: adopt as a supervisory safety rule, not
as an alpha source.** It fails the PF gate in every configuration.

#### H12 validation — recovery vs the hard limit

The frozen fresh-era artifact was re-audited, including a deliberately
aggressive 0.75 %-risk scenario that actually triggers the brake. Evidence:
`evidence/h12_validation_v4.json`.

| Scenario | Policy | Return | Max DD | Halt/resume | Limit |
|---|---|---:|---:|---:|---|
| Base (0.367 %) | latch | +50.05 % | 10.10 % | 0 / 0 | at limit |
| Base | ladder | +28.85 % | **8.40 %** | 0 / 0 | within |
| Base | cooldown_resume | +50.05 % | 10.10 % | 0 / 0 | at limit |
| Stress (0.75 %) | latch | +7.74 % | 12.20 % | — | breached by open positions |
| Stress | ladder | +10.79 % | **11.19 %** | 0 / 0 | **breached** |
| Stress | cooldown_resume | +50.18 % | **14.93 %** | **5 / 5** | **breached** |

The recovery policy does resume after the halt (5 halts, 5 resumes) and earns
more, but it ends at **14.93 % drawdown**. That is exactly the failure mode the
owner prohibited: recovery bought return by weakening the hard safety limit.
The ladder is safe in the base scenario and breaches in the stress scenario,
so it cannot be promoted as a guarantee either. Even the plain latch cannot
bound mark-to-market drawdown when gaps move open positions after entries stop.

**H12 result: NO_RECOVERY_POLICY_QUALIFIED.** Keep the existing hard entry
limit; do not replace it with a cooldown/resume rule. The ladder may be used
only as a throttle that never removes the hard limit, and must be labelled a
capital-protection control, not an alpha source.

### 6.6 H13 — daily trend alignment on H8

| Variant | DEV | VAL | HOLD | Full PF |
|---|---:|---:|---:|---:|
| H8 base | PF 1.111, +60.4 R | PF 1.170, +39.3 R | PF 1.065, +18.9 R | 1.111 |
| H13 + daily 200-EMA filter | PF 1.010, +3.9 R | PF 1.030, +5.7 R | PF 1.156, +35.2 R | 1.057 |

**REJECT.** Enhancing trend alignment removes the counter-trend 4h trades that
were carrying the development and validation windows. On the full history the
filter is worse than plain H8 in two of three windows.

### 6.7 Universe breadth test (not a hypothesis — a robustness check)

Same rule, same 9,000-bar window (2025-11-25 → 2026-12-04):

| Universe | n | Expectancy | PF | Total R |
|---|---:|---:|---:|---:|
| 8 majors (the project universe) | 375 | +0.050 | **1.065** | +18.9 |
| 20 pairs (adds AVAX, LINK, DOT, BCH, TRX, NEAR, APT, ARB, OP, SUI, INJ, ATOM) | 874 | +0.004 | **1.005** | +3.5 |

Eight of the twelve added pairs are negative (AVAX PF 0.66, APT 0.74, DOGE 0.77,
DOT 0.81, INJ 0.82, BCH 0.85, NEAR 0.94). The edge is a **liquidity-majors**
effect: it does not generalise across the liquid universe without shrinking
below the gate. This is exactly the kind of fragility the owner asked to find,
and it is a reason not to promote the family even at its best PF.

### 6.8 What the research rejects

| Family | Reason | Status |
|---|---|---|
| Supply & Demand V1 | PF 0.75 over 329 trades, 2/8 pairs positive | REJECTED (unchanged) |
| Supply & Demand V2 | PF 0.84 over 143 trades | REJECTED (unchanged) |
| Supply & Demand Unified | PF 0.89 over 144 trades | REJECTED (unchanged) |
| Adaptive as shipped | validation −25.8 R, PF 0.57, top-2 dependent | REJECTED |
| Adaptive + trailing exits | validation still negative | REJECTED |
| Crypto trend (H8) | corrected PF 1.111; holdout 1.065 | FAIL ON GATE — do not promote |
| Gold / oil trend | 5-year PAXG positive (spot long-only), perp n = 5–19 | INSUFFICIENT EVIDENCE |
| Funding filter (H7) | no effect at realistic funding levels | REJECTED |
| Extension filter (H6) | premise false for retest entries | INAPPLICABLE |
| Volatility-target sizing (H1) | no PF gain; DD still 11.1–11.7 % at the 10 % target | REJECT |
| Break-even removal (H5) | already off in `config.yaml`; BE-on counterfactual still −23.0 R validation | INAPPLICABLE / no change |

### 6.9 H1 — volatility-targeted sizing (closed)

This overlay changes only position size; entries, stops and targets are
untouched. Two books were measured with the same virtual equity, slots and
drawdown brake. `target_vol` is the median trailing 20-day realised volatility,
with the multiplier clamped to 0.5–1.5 (a frozen rule, not a tuned grid).

| Book | Variant | Return | Max DD | PF |
|---|---|---:|---:|---:|
| Adaptive (318) | fixed 1 % risk | +4.25 % | 10.62 % | 1.076 |
| Adaptive (318) | volatility target @1 % | +14.09 % | 38.14 % | 1.065 |
| Adaptive (318) | volatility target scaled to 10 % DD | +5.27 % | **11.08 %** | 1.086 |
| H8 crypto trend (1,384) | fixed 1 % risk | +27.51 % | 8.35 % | 1.156 |
| H8 crypto trend (1,384) | volatility target @1 % | +239.2 % | 44.87 % | 1.148 |
| H8 crypto trend (1,384) | volatility target scaled to 10 % DD | +46.02 % | **11.69 %** | 1.189 |

**H1: REJECT.** Volatility targeting raises return but not profit factor, and
the variant that uses the same risk budget still breaches the 10 % drawdown
ceiling on both books. Against a fixed-size book at the same drawdown it is
not superior (Adaptive PF 1.086 vs 1.076; H8 PF 1.189 vs 1.156), so the added
complexity has no risk-adjusted justification. Evidence:
`evidence/h1_vol_target_adaptive_v4.json`, `evidence/h1_vol_target_crypto_v4.json`.

### 6.10 H5 — break-even removal (closed)

The same Adaptive entries were replayed with break-even at 1R and with it
removed. **Factual correction:** this branch's `config.yaml` already ships
`breakeven_at_r: 0`, so "removal" is the current state; the 1R arm is a
counterfactual, not the shipped rule. The pre-registration said "shipped
break-even at 1R", which was wrong for this branch. The A/B is still useful
because it measures what enabling 1R would do.

| Variant | DEV n / R / PF | VAL n / R / PF | HOLD n / R / PF |
|---|---|---|---|
| Break-even at 1R | 152 / +12.21 / 1.152 | 72 / −22.96 / 0.473 | 97 / +39.56 / 1.921 |
| Break-even removed | 152 / −0.82 / 0.993 | 70 / −25.76 / 0.565 | 96 / +44.49 / 1.758 |

**H5 result: INAPPLICABLE as a change / no promotion.** Break-even is already
off. Enabling it at 1R would improve development (+12.21 R vs −0.82 R) and
validation (−22.96 R vs −25.76 R) but worsen holdout (+39.56 R vs +44.49 R).
Validation remains deeply negative either way, so the counterfactual is not an
edge and is not promoted. Evidence: `evidence/h5_break_even_v4.json`.

### 6.11 Independent validation of H8 (no promotion)

| Sample | n | Expectancy | PF | Total R | Result |
|---|---:|---:|---:|---:|---|
| Binance 2022-09 → 2026-12 (funded only) | 1,384 | +0.086 | 1.111 | +118.6 | FAIL on PF |
| Binance **2019-09 → 2022-09** (funded) | 1,138 | +0.159 | **1.208** | +180.4 | FAIL on PF |
| Gate 2026-06 → 2026-12 (fully funded) | 158 | +0.171 | **1.228** | +27.1 | FAIL on PF |
| Binance same Gate dates | 157 | +0.178 | **1.238** | +27.9 | FAIL on PF |
| Binance 8 pairs, 2025-11 → 2026-12 | 375 | +0.050 | 1.065 | +18.9 | FAIL on PF |
| Binance 20 pairs, same window | 874 | +0.004 | **1.005** | +3.5 | FAIL — breadth |

The edge is real across the old era and two venues (PF ≈ 1.21–1.24), but it is
smaller after the audit and below the 1.5 gate everywhere. The 20-pair breadth
test is effectively flat. **H8 remains RESEARCH-ONLY / paper candidate.**

All tested improvements made it worse: trailing 2×ATR (H10) 1.091 with a
negative holdout, hybrid (H11) 1.037, daily 200-EMA (H13) 1.057, volatility
targeting (H1) 1.189 but 11.69 % DD.

### 6.12 H8 failure anatomy and 1h path audit

All 1,390 H8 trades (including the six excluded from funded performance) were
checked on the **1h** series in chronological order. The walk stops at the first protective trigger, so a favourable spike
after a stop is never counted. Evidence: `evidence/h8_path_audit_v4.json`.

- **The 396-loss observation is real but slightly overstated.** The old 4h-bar
  method said 396 losing trades reached +1R. The chronological 1h method finds
  **371**; 25 were an artefact of using a 4h bar's high after its low had already
  triggered the stop. 371 of 1,024 losses (36 %) still reached +1R first, so the
  give-back is genuine, not a data bug.
- 405 losses never reached +0.5R; these are immediate failed breakouts.
- Win rate 26.0 %, average win +3.33 R, average loss −1.00 R; PF 1.5 needs a
  **31.0 %** win rate. The gap is still the payoff/win-rate, not costs.
- Signal-bar volume 0.8–1.2× average → PF 0.82; entries <1 ATR from EMA50 →
  PF 0.86. But filters built on these observations did not survive independent
  data (below).

**H14/H15 (corrected engine, still rejected).**

| Hypothesis | 2022–26 n / PF | HOLD PF | 2019–22 n / PF | Verdict |
|---|---|---|---:|---:|---|
| H14 decisive close + volume + separation | 191 / **1.672** | 1.089 | 197 / **1.081** | **REJECT** |
| H15 volume + separation | 680 / 1.225 | 1.163 | 556 / **1.078** | **REJECT** |

**H16–H18 (AMENDMENT 8, seven unseen instruments in 2019–2022).** These are the
first tests on LINK, AVAX, DOT, BCH, TRX, ATOM and NEAR, which were never part
of H8's eight-pair book.

| Variant | 2022–26 core PF / total R | Unseen 7 PF / total R | Verdict |
|---|---:|---:|---|
| H8 base | 1.111 / +118.6 | 0.944 / −46.9 | reference |
| H16 stop = 1.5 × ATR(14) | 1.193 / +202.5 | **1.026 / +14.3** | **REJECT** |
| H17 breakout-failure exit (2 bars) | 1.112 / +111.1 | **0.909 / −72.7** | **REJECT** |
| H18 50 % at +1R + BE | 1.063 / +51.3 | **0.941 / −35.3** | **REJECT** |

H16 is the only variant that improves the development book, and it still fails
PF 1.5 on both the core and unseen books. H17 and H18 are worse than base on the
unseen instruments. The unseen base itself is negative (PF 0.944), which is the
strongest evidence yet that H8's edge is regime- and universe-dependent.

**Conclusion:** H8's insufficient PF is structural. The +1R give-back is
genuine, but neither volatility stops, failure exits nor partial protection
turns it into a 1.5 PF edge. No variant is promoted.

### 6.13 Regime-aware candidates (C1/C2/C3, corrected)

Three candidates were declared before the unseen read: range mean reversion
(C1), trend-pullback continuation (C2) and a regime router (C3). Development
is frozen to 2022-09→2024-12. Unseen is nine instruments never used before
(ETC, XLM, FIL, UNI, THETA, VET, SAND, MANA, RUNE, 2020–2022). Monthly returns
are portfolio equity returns and include flat months; the router owns at most
one position per instrument.

| Candidate | Dev n / PF | Unseen n / PF | Monthly win | Max DD | Verdict |
|---|---:|---:|---:|---:|---|
| C2 trend_pullback | 835 / 1.099 | 908 / **1.245** | **81.25 %** | **13.05 %** | NOT QUALIFIED |
| C3 regime_router | 896 / 1.101 | 964 / 1.207 | 68.75 % | 15.39 % | NOT QUALIFIED |
| C1 range_meanrev | 77 / 1.138 | 71 / 0.653 | 37.50 % | 8.40 % | REJECT |

C2 reaches the 80 % profitable-month aspiration on unseen data but fails
**PF ≥ 1.5** and **DD ≤ 10 %**. Trade win rate is 39.1 %, not 80 %. The router
is worse than standalone C2. C2-A (ADX≤35) and C2-B (BE at +1R) were rejected;
C2-A degrades development and C2-B degrades development sharply. Full report:
`REGIME_FRAMEWORK_V4.md`; prospective book:
`paper/c2_paper_observations.jsonl` (started, no trades yet).

---

## 7. Task 7 — Portfolio, correlation, entry/exit quality, small accounts

### 7.1 The drawdown brake is a latch, not a brake

Measured on the same trade streams: once peak-to-trough loss reaches
`max_drawdown_percent`, every new entry is rejected, and because a halted book
cannot set a new equity high it **never resumes**. Corrected crypto trend at
0.28 % risk is worth +35.5 % with the brake off and +1.0 % with the 10 % brake
on; 1,149 of 1,318 intended entries are rejected by `drawdown`. This is a production safety
issue, not a research curiosity: a 10 % drawdown in the first month permanently
retires the strategy. The pre-registered ladder (§6.5) is the tested remedy.

### 7.2 Risk budget (natural drawdown, brake off)

| Book | Risk/trade | Return (4.2 y) | Max DD | PF | Trades |
|---|---:|---:|---:|---:|---:|
| Crypto trend | 1.00 % | +141.5 % | 33.9 % | 1.116 | 905 |
| Crypto trend | 0.28 % | +35.5 % | 11.0 % | 1.153 | 905 |
| Adaptive | 1.00 % | +12.5 % | 35.7 % | 1.061 | 294 |
| Adaptive | 0.28 % | +4.6 % | 11.4 % | 1.076 | 294 |

To respect the owner's 10 % drawdown ceiling, per-trade risk must be about
**0.28 %**, not the shipped 3 % (which produces a 66 % drawdown in replay).
At that size the trend book returns ~8.3 % a year — real but modest, and still
below the PF gate.

### 7.3 Correlation control

A correlation guard at 0.8 (the engine's own implementation) on the corrected
crypto trend book: DD 10.95 % → **9.54 %**, PF 1.153 → **1.185**, return
+35.5 % → +35.0 %. It costs ~1 % of return and removes ~13 % of the drawdown,
and it keeps the book from tripping the 10 % latch. **Recommendation: enable it
as a guard, not as an alpha source.**

### 7.4 Entry and exit quality (Adaptive, 318 trades)

- Mean MFE +1.15 R, mean MAE −0.62 R, 49.7 % of trades reach +1 R; the 30 % that
  reach the 2.6 R target produce +249.5 R while the 69 % stopped produce
  −231.6 R. The strategy is a payoff-ratio bet, not a win-rate bet.
- Cost drag 0.037 R/trade and funding 0.005 R/trade remove 43 % of the gross
  +0.098 R edge. Any further cost increase (fee tier change, higher slippage)
  turns the shipped edge negative — a structural fragility, not a tuning issue.

### 7.5 Small-account execution

At the risk that fits a 10 % drawdown budget (0.28 %), the $5 venue minimum and
10× leverage never bind: $100, $250, $1,000 and $5,000 books produce **identical**
percentage returns and drawdowns (no `margin` or `min_notional` rejections). At
the shipped 3 % risk the margin cap and stop-risk cap bind instead (earlier
report: `slot`/`margin` rejections). The constraint on a small account is the
risk budget, not the venue minimum.

### 7.6 Diversified trend book (H9)

Crypto trend and gold/oil trend have a daily return correlation of **+0.04**
(monthly −0.04) — genuinely diversifying. Combining the executable books at
equal risk: +39.6 % over the sample with 10.8 % natural DD (PF 1.180), versus
crypto alone +35.5 % at 10.9 % (PF 1.152) and gold/oil alone +14.8 % at 4.5 %
(**PF 1.968**, n=79 closed / 93 signals, mostly 5-year PAXG long-only plus
short perp history). Gold/oil is the higher-quality stream but cannot be
validated on enough fully-funded perp history to promote.

### 7.7 H2 / H9 — diversified portfolio qualification

The crypto trend book and the gold/oil book were combined with the engine's
portfolio simulator (mark-to-market, slot and same-side limits, 0.282 % risk
per trade so the unbraked book sits near the 10 % budget).

| Book | Return | Max DD | PF | Closed |
|---|---:|---:|---:|---:|
| Crypto only, no brake | +35.46 % | 10.94 % | 1.152 | 905 |
| Gold/oil only, no brake | +14.77 % | 4.45 % | **1.968** | 79 |
| Combined, no brake | +39.57 % | 10.80 % | 1.180 | 875 |
| Combined, risk ladder | +19.64 % | **8.87 %** | 1.146 | 769 |
| Combined, correlation guard 0.8 | −6.04 % | 10.19 % | 0.831 | 153 |

Daily correlation +0.04 / monthly −0.04 confirms genuine diversification, and
the ladder does bring combined drawdown inside 10 %. But **H9 fails the PF gate
in every configuration**, and the correlation guard turns the combined book
negative because it rejects too many entries after the drawdown state has
already tightened. Gold/oil alone is the only PF ≥ 1.5 stream (n=79 closed),
and most of that record is spot PAXG, not a funded perpetual.

**H2/H9: REJECT for promotion.** Diversification improves drawdown, not
profit factor, and the only high-PF component lacks history.

### 7.8 Adaptive signal starvation — diagnosed, not a defect

Production's per-stage counters showed `no_setup` rather than a risk or
execution gate. The research trade stream confirms the strategy is simply very
sparse: 318 filled trades over 50 months across 8 pairs (0.16 trades per
pair-month), **47.2 % of pair-months have no trade at all**, and individual
pairs go 121–191 days between trades. Across the whole book the expected number
of trades in any 5-day window is 1.06, so the probability of a 5-day window with
no trade is **0.346** — a five-day quiet period is an ordinary outcome, not
evidence that a gate is broken.

Investigation result: **no defect found, no threshold changed, no trade
forced.** Forcing frequency would require lowering `min_trade_score` or the
market filter, which the evidence does not support (validation is already
negative at the current selectivity). Evidence:
`evidence/adaptive_frequency_v4.json`.

### 7.9 Adaptive validation loss, concentration and frequency (audit)

The full trade stream was re-read without changing the rule. Evidence:
`evidence/adaptive_failure_v4.json`.

| Window | n | Total R | PF | Win % | MFE median | Hit 1R % | Mean R after +1R |
|---|---:|---:|---:|---:|---:|---:|---:|
| Development | 152 | −0.82 | 0.993 | 28.95 | 1.026 | 50.0 | +0.940 |
| **Validation** | **70** | **−25.76** | **0.565** | **18.57** | **0.840** | **42.86** | **+0.405** |
| Holdout | 96 | +44.49 | 1.758 | 41.67 | 1.256 | 54.17 | +1.464 |

- **Validation is one regime, one side.** 42 `down/SHORT` trades lost
  **−25.20 R** of the −25.76 R total. The same bucket made **+31.00 R** in the
  holdout, so deleting it would be a textbook overfit: it repairs the failed
  window by deleting the rule that later paid.
- **The give-back is visible in the path.** Validation trades that reached
  +1 R still averaged only +0.405 R, against +0.940 R in development and
  +1.464 R in holdout. The 2025 market reversed after the first R; the fixed
  2.6 R target then converted would-be winners into stops.
- **Concentration is extreme.** Full-sample +17.92 R = ETH +25.94 and BNB
  +14.87; **the top two are 227.8 % of net profit**, and six pairs are negative.
  Removing ETH+BNB leaves −22.90 R.
- **Frequency is genuinely low.** 0.81 trades per pair-month, 1.06 expected
  trades per 5 days across eight pairs, P(no trade in 5 days) = 0.346. This is
  a sparse strategy, not a disabled one.
- **Exit repair was tested and rejected.** A 2.0 R target changes validation
  to −22.51 R (PF 0.599); 1.5 R gives −21.99 R (PF 0.585). Neither is close,
  and both are post-hoc parameter changes, so neither is promoted.

**Diagnostic defect fixed.** `_signals()`/`_entries()` used to return zero on a
database exception, and `classify()` then called that `SIGNAL_STARVATION`. Both
reads now return an explicit error; any failed read forces verdict `UNVERIFIED`
with `data_complete=False`. Three regression tests cover a broken DB, a genuine
empty DB and the classifier. A database fault can no longer masquerade as
"the market offered no setup".

---

## 8. Reproducibility

```
python -m tools.research_v4.dataset --binance-long --finance   # data + funding
python -m tools.research_v4.verify_engine --pairs 3 --bars 3000
python -m tools.research_v4.runner --venue binance --strategies adaptive --pairs 8 \
    --out docs/research_v4/evidence/binance_adaptive_long.json
python -m tools.research_v4.report --evidence ... --strategy adaptive --out ...
python -m tools.research_v4.gold_oil --json docs/research_v4/evidence/gold_oil_v4.json
python -m tools.research_v4.capture --venue binance --pairs 8 --out /tmp/ve-v4/signals_adaptive_binance.json
python -m tools.research_v4.run_exits --signals ... --window development
PYTHONPATH=.:tests python -m pytest tests/test_research_v4.py -q      # 10 passed
```

---

## 9. Answers to the ten questions, in order

1. **Adaptive replay with corrected, timestamp-aligned BTC leader:** done, 8
   pairs × 36,792 1h bars, every decision's leader window clipped by close time
   (asserted). Result: +17.9 R over 318 trades, PF 1.077 — the prior headline is
   a 2026 phenomenon, not a durable edge (§3). Corrected H8: +118.6 R, PF 1.111.
2. **Gold/oil with actual funding, realistic slippage and costs:** done. The
   spot PAXG leg is now long-only (shorts are not executable); perp samples are
   5–19 funded trades, Gate only from 2026-06-09, and Binance XAU misses PF 1.5
   at 1.489. Nothing reaches n≥30 on a fully-funded perpetual (§5).
3. **Rebuilt baseline:** done. S&D V1/V2/Unified are negative under the
   corrected engine; Adaptive is barely positive over 4.2 years (§4).
4. **Genuine weaknesses:** pair concentration, regime dependence in 2025, 43 %
   gross-to-cost leakage, a drawdown brake that permanently halts the book, and
   a 3 % risk default that implies a 66 % drawdown (§3, §7).
5. **Economically justified improvements:** fourteen pre-registered
   hypotheses tested (H1–H18 excluding inapplicable ones); all failed the gates. The one positive structural finding — 4h
   time-series trend on crypto (H8) — is durable across eras and venues but does
   not reach PF 1.5, and every tested improvement reduced it (§6, §6.11).
6. **Multi-regime / independent windows / both exchanges:** every family is
   reported by the three frozen windows and, where funding permits, on Binance
   and Gate on identical dates (§3–§6).
7. **Portfolio, correlation, entry/exit quality, small accounts:** §7. H2/H9
   diversification improves drawdown but not PF; Adaptive's quiet periods are
   genuine low frequency, not a broken gate (§7.7–§7.8).
8. **Pre-registration and untouched validation data:** `PREREGISTRATION_V4.md`
   with a digest, three amendments written before their runs, and no window or
   gate changed after results.
9. **Rejections:** §6.8 — five strategy families and eight improvement
   hypotheses rejected.
10. **This plan and the ledger:** this file plus `RESEARCH_LEDGER_V4.md`.

## 10. What would move this forward (dependency-ordered, not yet done)

1. **Fix the drawdown latch in production** (ladder + resume rule, §6.5, §7.1).
   This is a capital-protection change and does not need a new edge.
2. **Paper-test the H8 trend rule** (PAPER_TEST only) with the 0.8 correlation
   guard and a 0.25–0.30 % risk budget, on both venues, recorded by the existing
   forward runner. The paper record — not another replay — is what can raise
   confidence in a PF-1.2 style edge.
3. **Extend gold/oil history** only if a venue serves it; do not merge proxies
   into one instrument to create a sample.
4. **Do not re-tune Adaptive on 2025–2026 data.** If it is revisited, the only
   defensible form is a mechanically specified filter tested on new bars.
5. **If PF ≥ 1.5 is a hard requirement**, the honest statement today is that
   nothing in this repository's research meets it out of sample. The strongest
   candidate is a diversified trend book at low risk with a PF around 1.16–1.20;
   raising PF requires either more instruments (breadth) or a lower cost base,
   not another parameter.
