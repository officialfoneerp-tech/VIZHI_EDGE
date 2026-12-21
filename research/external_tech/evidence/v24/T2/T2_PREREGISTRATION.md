# V24-T2 — Pre-registration: C2/VOL funding-gate selection rework (pair-centred funding gate)

**Stage:** draft pre-registration written **before any fresh-data fetch, panel
build or analysis**. No result exists yet; the *Results and decision* section
is intentionally empty and may only be completed after the pre-registered run.
**Research-only:** this document authorises no strategy, `config.yaml`, risk,
paper-state, service or production change; no real-money order; no paid
API/model/credit. Any candidate promotion or deployment requires a separate
explicit owner approval.

## Required header

| Field | Value |
|---|---|
| Trial ID | `V24-T2` |
| Date (UTC) | 2026-12-21 (draft written before fresh-data fetch/analysis) |
| Owner approval | Owner authorization **2026-12-21** — autonomous V23/V24 independent investigation of T1–T4 (research-only; no strategy/config/risk/paper-state/service/production change; no promotion; any candidate promotion or deployment requires separate explicit owner approval). This is a research authorization only; no promotion is approved or claimed. |
| Pre-registration commit | `PENDING — to be filled by the runner immediately after the commit of this exact file; canonical machine-readable record: research/external_tech/evidence/v24/T2/PREREGISTRATION_COMMIT.json` (fields `pre_registration_commit`, `pre_registration_sha256`, `recorded_utc`). The runner commits this file **before** any fresh-data fetch/analysis and records the commit hash + file SHA-256 there; this header references that record and must not carry any other unresolved placeholder in the final revision. |
| Status | `APPROVED_TO_RUN` (research-only, no promotion) |
| Parent/family | C2/VOL funding-tailwind family (V17-C2F, V17-C2T, V18-BOOKS, V18-C2-REGIME, V19-CORR1, V19-E1, V19-E2, V19-IMP-1, V19-IMP-2, V19-IMP-3, V19-VOL-IMPL, V20-C2-E2, V20-C2-E3, V20-C2-E4) |
| Cumulative trial count | 1 new confirmatory trial this cycle (**V24-T2**); ledger rows after this trial = 105 (103 rows in the V22 audit snapshot + V24-T1 + V24-T2); funding-gate family count after this trial = 15 |
| Fresh data spec | `research/external_tech/evidence/v24/FRESH_DATA_SPEC.json` (task block `T2`) |
| Validated manifest (to be committed after fetch) | `research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json` |
| Frozen research code (read-only) | `/home/ubuntu/edge-research-v4/tools` + repository `tools/` (`c2_variants.py`, `v18_mechanisms.py`, `v19_vol_funding.py`, `p23_common.py`, `mc_robustness.py`, `portfolio_bootstrap.py`, `portfolio_mtm.py`, `statistical_validation.py`) |
| Python | `/home/ubuntu/edge/.venv/bin/python` (bound read-only) |

**Scope statement (binding):** this trial tests **one** fixed new mechanism,
pre-registered in this file, on fresh unseen public data, against the frozen
baseline on the identical data. No parameter search, no threshold sweep, no
post-result gate change. It re-runs no binding rejection (V21-T1, V21-T2,
V21-T3, V21-T4, V19-IMP-1, V19-IMP-2, V19-IMP-3, V20-C2-E4, DERISK, CORR-0.8,
XASSET, M1, M2, M3, H4, H5, H6, CARRY-8H, CARRY-7D, SD-V1, SD-V2, SD-U, SD-RJ)
and does not modify any frozen strategy (`core/supply_demand*.py`,
`core/adaptive_strategy.py`), `config.yaml`, risk limit, qualification
threshold, paper book, service or deployment.

---

## 1. Hypothesis and mechanism

### 1.1 Hypothesis (one falsifiable sentence)

Replacing the frozen constant-anchored funding-tailwind gate
(`admit iff carry = -side * last_settled_rate >= +0.00005`, which passes
88.1 % SHORT for C2 and 92.8 % SHORT for VOL in P23) with a causal,
direction-neutral, **pair-centred funding gate** (admit only when the last
settled rate deviates from that pair's own trailing 90-settlement median in
the direction that pays the trade's side) increases net expectancy and profit
factor, and does not worsen maximum drawdown R, versus the frozen gate-first
baseline on the same 8 fresh unseen Binance USD-M pairs, while reducing the
accepted-stream SHORT share (separating carry from unintended directional
concentration).

### 1.2 Economic/statistical mechanism

- Perpetual funding is the price of leveraged directional crowding. The
  settled rate at any moment is the sum of (i) a **pair-specific structural
  baseline** (the exchange's interest-rate anchor; in USD-M perps this makes
  the unconditional mean rate positive, so the receiving side is structurally
  SHORT) and (ii) a **time-varying crowding premium** paid by the crowded
  side.
- The frozen gate compares the *level* of the rate to a constant (+0.5 bp).
  Because (i) is positive most of the time, the predicate `-side*rate >=
  +0.00005` is satisfied mechanically by SHORT almost whenever a SHORT signal
  occurs (P23 measured: C2 gate-pass 8,444 SHORT / 1,138 LONG = 88.1 % SHORT;
  VOL gate-pass 92.8 % SHORT; accepted `c2_funding_tailwind` 84.1 % SHORT and
  `vol_funding_tailwind` 92.1 % SHORT, versus only 57.8 % SHORT in raw C2
  signals). The gate therefore imports a directional concentration the trend
  rule did not intend, and in P23 the resulting books lost in `bull` /
  `reversal_up` / high-vol shorts regimes (C2 funding bull −0.052 R,
  reversal_up −0.172 R; VOL bull −0.016 R; forward book 37/37 SHORT,
  −0.541 R).
- The candidate removes the pair's own baseline from the signal: it keeps
  only the **deviation of the current settled rate from that pair's trailing
  median** (`dev = rate_cur - median(previous 90 settlements)`), and admits a
  signal only when that deviation pays the signal's side (`SHORT: dev > 0`,
  `LONG: dev < 0`). Economically this is "the trade is being paid above this
  pair's own recent norm" — the crowding premium — rather than "the trade is
  on the structurally receiving side". The median reference is
  direction-neutral and computed from the same pair's own causal history, so
  the gate no longer tilts to SHORT merely because funding levels are
  usually positive.
- **Who is on the other side:** the crowded, funding-paying side of the perp
  (leveraged directional longs when `dev > 0`; leveraged shorts when
  `dev < 0`), who pay an above-norm premium for leverage; the residual risk
  is that the level component, not the deviation, was the real edge, and that
  relative-carry admission increases turnover with no economic premium. Both
  failure modes are measured, not assumed away.
- **Falsifiable mechanism prediction (M1):** if the mechanism is the
  directional de-coupling described above, the candidate accepted-stream
  SHORT share must be strictly lower than the baseline's accepted-stream
  SHORT share in **both** arms and by at least **5 percentage points** in the
  pooled accepted book. If all performance gates pass but M1 fails, the
  mechanism is **not confirmed** and the trial is not a PASS (see §4.5).

### 1.3 What is new versus the binding rejections (explicit differences)

The single changed element versus the frozen baseline is the **gate
predicate** (a pair-local, self-referenced, direction-neutral relative-carry
test). Nothing else in either arm changes. Differences to every relevant
closed family:

- **V19-IMP-1 (`carry_1bp`)** raised the fixed constant threshold from
  +0.00005 to +0.00010. V24-T2 uses **no absolute constant at all**: the
  reference is the pair's own trailing median settlement and the admitted set
  is scale-free (`dev > 0` / `dev < 0`); no absolute level is compared to a
  threshold, so the structural positive-mean bias that produced the short
  tilt is subtracted out rather than re-thresholded.
- **V19-IMP-2 (`short_only`)** restricted to SHORT signals. V24-T2 imposes no
  side restriction; admission stays symmetric by construction and the expected
  change is the opposite direction (fewer SHORT, more LONG).
- **V19-IMP-3 (`atr_cross_80`)** changed the VOL expansion rank-cross
  threshold 0.70→0.80. V24-T2 leaves signal generation, ATR/EMA/RSI/ADX
  features, the 0.70 rank cross, the 1.5 ATR stop, the 3R target and the
  30/20-bar caps untouched in both arms.
- **V20-C2-E4** conditioned entries on causal BTC `range` regime. V24-T2 uses
  no BTC regime, trend, reversal, volatility or breadth condition anywhere in
  the rule; BTC 4h candles are used only as a context-only reporting variable
  (and are never traded).
- **V21-T1 / V21-T2 (breadth)** used cross-sectional core-8 EMA50 breadth
  alignment and eligible-count conditions. V24-T2 uses only the traded pair's
  own settled funding history; there is no cross-sectional statistic and no
  eligible-pair count.
- **V21-T3 / V21-T4 (portfolio correlation / same-side cap)** were portfolio
  overlays refusing entries based on open positions or return correlation.
  V24-T2 is a per-signal, pair-local gate; there is no portfolio cap,
  correlation guard, concurrency limit or risk-budget change, and any change
  in SHORT share arises from the gate predicate alone.
- **H6 / CARRY-8H / CARRY-7D** were direction = −sign(funding) carry trades
  with fixed 8 h / 7 d holds and no trend signal. V24-T2 keeps the frozen
  signal, side, stop, target and hold cap; funding is used only as an
  admission condition, never as a trade direction or a separate strategy.
- **M1–M3, H4, H5, DERISK, CORR-0.8, XASSET, SD-V1/V2/U/RJ** are different
  families (momentum, mean reversion, de-risking, correlation guard, cross-
  asset budget, Supply & Demand). Nothing from them is combined, revived or
  re-tuned.
- **V24-T1 (C2/VOL causal regime/side guard, rejected 2026-12-21)** added a
  causal BTC-regime/side guard. V24-T2 is a different mechanism (funding
  reference rework, no regime/side guard) and does not re-run or rescue it.
- Versus the **frozen baseline gate** itself: only the gate predicate differs
  (constant-anchored absolute carry level → pair-centred relative carry
  deviation). Signal, exits, costs, funding accounting, entry timing and
  fail-closed rules are identical.

No rejected parameter, threshold, bucket, pair, period or gate is re-used or
re-tuned, and no post-hoc overlay is added.

---

## 2. Data and manifest (exact fresh data spec, splits, causality, fail-closed)

### 2.1 Fresh unseen data (the only evaluation data)

- **Spec:** `research/external_tech/evidence/v24/FRESH_DATA_SPEC.json`,
  task block `T2` (`spec_version` 1, `created_utc` 2026-12-21T15:00:00+00:00).
- **Venue/feed:** Binance USD-M (mainnet public, keyless):
  `https://fapi.binance.com/fapi/v1/klines` and
  `https://fapi.binance.com/fapi/v1/fundingRate`. No paid feed, no credential,
  no testnet/staging data, no fallback venue, no Gate data.
- **Pairs (8, fixed, disjoint from P23, V4/V18/V21 universes and all binding
  rejection pair sets):**
  `AXS/USDT:USDT`, `CHZ/USDT:USDT`, `ENJ/USDT:USDT`, `1INCH/USDT:USDT`,
  `ANKR/USDT:USDT`, `ICP/USDT:USDT`, `APE/USDT:USDT`, `WOO/USDT:USDT`.
  Pairs are never replaced, dropped or added after results; a pair may only
  be excluded by a documented, fail-closed data-quality failure (which aborts
  the whole trial, see §2.6).
- **Cutoff / evaluation window:** `cutoff_utc = 2026-12-15T00:00:00Z`;
  `evaluation_window = {start_utc: "listing", end_utc: "2026-12-15T00:00:00Z"}`
  — per-pair full Binance USD-M listing history from the pair's first
  available bar up to (strictly before) the cutoff. Per-pair start is fixed by
  the fetched data; no listing date is assumed.
- **Raw cache (read-only mount, never committed):** `/tmp/data/fresh`,
  written by `tools/v24_fetch_fresh_data.py --task T2` in the fetch stage and
  mounted read-only for implementation/review. Expected files (TAG = pair with
  `/`→`_` and `:`→`-`, e.g. `AXS_USDT-USDT_1h.csv.gz`):
  `TAG_1h.csv.gz` (columns `ts,open,high,low,close,volume`, bar-open ms UTC),
  `TAG_4h.csv.gz` (4 h bars resampled from the 1 h bars),
  `TAG_funding.csv` (`ts,rate`, settled funding events), and the context-only
  file `CONTEXT_BTC_USDT-USDT_4h.csv.gz`. The raw host cache outside the
  sandbox is never committed; only hashes/manifest/evidence are committed.
- **Context-only data (authorized, fail-closed):** `BTC/USDT:USDT` 4 h
  candles from the same public keyless endpoint, used **only** for causal
  regime reporting (`btc_trend`, `btc_vol`, `btc_reversal`) and never traded,
  never a gate input for entry, no funding requirement. It is included in the
  data-quality gate and the manifest; its failure aborts the task data.
- **Validated manifest:** `research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json`
  (to be committed on the task branch by the fetch stage; not written in this
  draft stage). It must contain per pair: symbol, request URLs, response/file
  SHA-256, row counts, first/last timestamps (ISO + ms), 1h/4h validation
  results, funding validation results (rows, first/last, misaligned,
  missing_8h_grid, nonfinite, duplicates, ok), context-only BTC record and
  the manifest's own SHA-256. The analysis stage re-verifies every file's
  SHA-256 and row count against this manifest before use.
- **Splits:** there is no dev/holdout partition. Because the rule and every
  gate are fixed in this document before any data access and no parameter is
  selected from any part of the panel, the **entire fresh panel is the single
  unseen evaluation window and is evaluated exactly once**. Stability is
  assessed by the pre-registered chronological halves, calendar-year buckets
  and causal BTC regime buckets (§4), not by a separate selection split. No
  part of the fresh window may be used to alter, select or rescue the rule.

### 2.2 Data-quality gate (fail-closed, command and thresholds fixed)

Run at analysis time before any replay (and re-verifying the committed
manifest hashes):

```
VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python \
  tools/v24_t2_funding_gate.py --data /tmp/data/fresh \
  --manifest research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json \
  --out research/external_tech/evidence/v24/T2 --quality-only
```

Required result (same gate as P23; 0 tolerance):

- **8/8 pairs** present and `ok`; **1/1** context-only BTC 4h series present
  and `ok`; every file's SHA-256 equals the manifest value.
- **1h and 4h bars:** 0 missing bars, 0 duplicate timestamps, 0 misaligned
  timestamps (not on the 4h/1h grid), 0 OHLC violations (high ≥ max(open,
  close), low ≤ min(open, close), high ≥ low), 0 NaN/non-finite values, 0
  non-positive prices, contiguous bars from first to last listing bar.
- **Funding:** 0 misaligned timestamps (> 60 s off the hour grid), 0 missing
  expected 8h grid boundaries between the first and last candle, 0
  non-finite rates, 0 duplicate timestamps; **dynamic 1h/4h/8h funding
  intervals are allowed** and counted (interval histogram reported); funding
  history must start no later than 8 days after the first candle.
- **Per-trade hold coverage:** every trade's holding window
  `(entry_ms, exit_ms]` must contain every expected settled funding event
  (`_holding_has_all_settlements`, 8h grid). Any missing settlement inside a
  hold is **fail-closed**: the replay raises and the trial is BLOCKED (never a
  zero-funding fallback, never a skipped trade).
- **Per-decision funding availability:** a signal whose decision time has no
  settled funding rate at/before it (or, for the candidate, fewer than 90
  prior settlements) is **rejected** (no entry), counted in
  `data_quality.missing_funding_decisions` /
  `data_quality.warmup_insufficient_funding_history`, and never filled.

### 2.3 Causality (no look-ahead by construction)

- Candle timestamps are bar **open** times; a 4 h bar at `ts` is closed and
  usable at `ts + 4h`. All signals/indicators (frozen `rf.classify`,
  `rf._signal('trend_pullback', …)`, `vm.signals_vol_expansion`,
  `v19.replay_pair_gate_first`) use closed bars only, through bar `i`.
- **Decision time** `D_i = ts_i + 4h` (signal bar close = next 4 h open).
  Entry is the open of bar `i+1` at `D_i` (frozen convention). No entry,
  exit, feature or gate input uses any bar with open time ≥ `D_i` except the
  entry bar's open price at exactly `D_i`.
- **Gate inputs (both baseline and candidate):** the last settled funding
  event with `ts <= D_i` (same convention as the frozen gate); for the
  candidate additionally the 90 settled events with **strictly earlier**
  timestamps than that event (`k*-90 … k*-1`). No future settlement, no
  full-sample quantile, no centred smoothing, no ex-post statistic.
- **Context (reporting only):** causal BTC labels use closed 4 h bars only,
  `ctx_bar_ts + 4h <= entry_ms` (the P23-corrected convention, **not** the
  defective V22 `ts <= entry_ms` alignment). BTC labels never enter the rule.
- **Truncation look-ahead parity (gate `baseline_parity`):** for a fixed
  truncation timestamp **T\* = 2025-12-15T00:00:00Z** (fixed now, before any
  data), rerun both arms, baseline and candidate, on data with bar open
  times strictly `< T*`. Every trade with `exit_ms <= T*` must be identical
  (pair, side, entry_ms, exit_ms, reason, entry, exit, risk0, bars, r within
  1e-8) to the full-run trade with the same key; trades whose hold crosses
  `T*` are excluded from the comparison and counted. Any difference aborts.
- **Causality unit tests** (`tests/test_v24_t2.py`, must pass before results
  are reported): (i) perturbing all bars with open time `> D_i` leaves the
  decision (signal, side, gate decision) at bar `i` bit-identical; (ii)
  perturbing all settlements with `ts > D_i` leaves the gate decision at `D_i`
  bit-identical; (iii) the candidate median reference excludes the current
  settlement (built with `searchsorted(..., side='left')`); (iv) synthetic
  funding sequences give the pre-specified decisions: constant rates →
  `dev = 0` → reject both sides (fail-closed tie); `[…, 1, 1, 2]` (bp units)
  → SHORT admitted, LONG rejected; mirror sequence → LONG admitted, SHORT
  rejected; `k* < 90` → both rejected; (v) a synthetic contemporaneous-signal
  check shows future-return IC ≈ 0 for the decision variable (no
  future-return leakage into gate decisions); (vi) next-open entry timestamp
  equals `ts_i + 4h` for every trade.

### 2.4 No fallback

No silent pair/venue fallback, no interpolation, no synthetic bars, no
fabricated marks, no zero-fill funding, no use of P23/old data for evaluation,
no paper-forward or staging data in any statistic.

---

## 3. Costs and funding

- **Fees (primary, identical for baseline and candidate, both arms):**
  **7.0 bps per side** (`fee_r = (entry + exit_px) * 0.0007 / risk0`), matching
  `FRESH_DATA_SPEC.json` `costs.fee_per_side_bps = 7.0`. This is identical to
  the frozen VOL loop convention (`FEE = 0.0007`) and at least as strict as
  the frozen C2 convention (taker 5 bps/side + frozen tiered half-spread +
  small-account impact at 1,000 USD equity / 0.5 % risk, which is ≤ 7 bps/side
  for these pairs). Because both arms' baseline and candidate are costed by
  the same pre-registered formula, every comparison is cost-consistent. For
  parity checking against the frozen reference loops, trades are compared on
  selection/price fields (`pair, side, entry_ms, exit_ms, reason, entry,
  exit, risk0, bars`) and on recomputed `r = r_gross - fee_7bps - funding_r`
  from each loop's reported `r_gross` and `funding_r`; the frozen loops' own
  fee fields are reported for transparency only.
- **Cost stress (gate `cost_stress`):** fee component × 2 (**14.0 bps/side**)
  and × 3 (**21.0 bps/side**) on the identical trade lists (entries, exits
  and funding unchanged); spread/impact and slippage stay at the primary
  convention (none beyond the 7 bps/side fee; the frozen replays fill at the
  next 4 h open and at stop/target prices with gap-through at open).
  Funding is **not** scaled in the stress (settled funding is a realised cash
  flow).
- **Funding (settled, realised, fail-closed):** funding cost in R =
  `sign(side) * entry * sum(rate for settlements with entry_ms < ts <= exit_ms) / risk0`
  (frozen `rf.funding_cost_r` / `vm._funding_cost_r`). All settled settlements
  strictly after entry through exit are charged, whatever their interval
  (1h/4h/8h). A positive cost for the trade's side is a cost; a credit is a
  credit. **Fail-closed:** if any expected settlement in a hold is missing
  the replay raises (no zero fallback, no skipping). No estimated funding, no
  venue switching.
- **Execution/slippage model (frozen, stated explicitly):** next 4 h open
  entry at the bar open price; stop and target are intrabar levels on 4 h
  bars with **stop checked before target** (conservative bound for ambiguous
  intrabar ordering); gap-through fills at the bar open (worse than the
  stop/target); time exits at the bar close; trades still open at the end of
  data exit at the last bar close with reason `End of Data` exactly as the
  frozen loops do (their count is reported; a sensitivity excluding
  `End of Data` trades is reported as a diagnostic, not a gate). MFE/MAE from
  1 h bars is used only for descriptive trade quality and never claims
  intrabar ordering.
- **Risk/sizing convention for the portfolio claims:** fixed 0.5 % equity risk
  per trade (the frozen research convention), no concurrency cap, all 8 pairs
  trading simultaneously (book = union of the 8 pairs' trades). Trade-level
  drawdowns are in R; portfolio drawdowns are in equity % at that risk (§4.4).

---

## 4. Fixed trials and gates (nothing added, removed or weakened after results)

### 4.1 Exact frozen baseline (identical fresh data, identical costs)

Two arms, each replayed with the **frozen** rule untouched:

| Arm | Frozen signal/exit engine | Frozen baseline gate |
|---|---|---|
| **A — C2** | `tools/c2_variants.py::simulate_pair_variant(pair, variant='funding_tailwind', threshold=0.00005)` → frozen `rf.classify` + `rf._signal('trend_pullback', …)`; 1.5 ATR stop; 3R target; 30-bar cap; next 4 h open; stop-first / gap-at-open | gate-first `carry = -side * rate_last_settled(<= entry_ms) >= +0.00005` (inclusive); rejected signal consumes only its own bar |
| **B — VOL** | `tools/v19_vol_funding.py::replay_pair_gate_first(pair, d, funding, threshold=0.00005)` → frozen `vm.signals_vol_expansion` (ATR% rank cross 0.70, close vs EMA200, bar direction); 1.5 ATR stop; 3R target; 20-bar cap; next 4 h open; stop-first / gap-at-open | gate-first `carry >= +0.00005` (inclusive); rejected signal consumes only its own bar |

Baseline streams are named `t2_c2_baseline`, `t2_vol_baseline`; the pooled
baseline book is the union of both. The unfiltered streams (`c2_baseline`
without gate, `vol_unfiltered`) are replayed for **descriptive context only**
and are not gates or candidates.

### 4.2 Exact single candidate rule (`COFG` — pair-centred funding gate)

Applied identically to both arms, in the identical loops, replacing only the
gate predicate (gate-first placement; a rejected signal consumes only its own
bar; everything else frozen):

For pair `p`, signal bar `i`, decision time `D_i = ts_i + 4h`:

1. `F_p` = ascending settled funding events `(ts_k, rate_k)` of pair `p` from
   the fresh funding file.
2. `k* = max{k : ts_k <= D_i}` (same "last settled at/before decision" rule
   as the frozen gate). If no such event → **reject** the signal
   (fail-closed; counted).
3. `rate_cur = rate_{k*}`.
4. Reference window **K = 90** (fixed): `R_ref = {rate_{k*-90}, …, rate_{k*-1}}`
   (the 90 settlements immediately preceding the current one, strictly earlier
   timestamps). If `k* < 90` → **reject** the signal (fail-closed warm-up;
   counted). There is no alternative K, no mean/EMA/quantile alternative, no
   use of cross-pair funding, and no sweep.
5. `m = median(R_ref)` = `numpy.median` of the 90 values (mean of the 45th
   and 46th order statistics — fixed), computed causally from past settlements
   only.
6. `dev = rate_cur - m`.
7. **Admit iff** `(side == SHORT and dev > 0)` or `(side == LONG and dev < 0)`,
   i.e. `-side * dev > 0` with **strict** inequality. `dev == 0` → reject
   (fail-closed tie handling).
8. On admission the trade is simulated by the frozen arm loop unchanged
   (entry, stop, target, cap, funding, costs as in §3 and §4.1).

No other rule, threshold, pair, window, cap, exit, session or portfolio
condition is varied. If the candidate fails any gate the trial ends as
REJECTED_AT_DEV with the measured numbers recorded; it is **not** re-run with
a different K, reference statistic, tie rule, gate placement or pair set.

### 4.3 Fixed gate list (all must be `true` for a PASS; values recorded)

Ordering convention used everywhere: trades sorted by `exit_ms` ascending
(ties: pair ASC, entry_ms ASC); running sum of R; `max_drawdown_R = min(run -
running_max)` (≤ 0, reported as a negative number or 0). Profit factor `PF =
sum(positive r) / |sum(negative r)|`. Net expectancy = mean `r` (net of fees
and settled funding). All metrics are **net** (fees + settled funding).
Wherever max drawdown R is compared between candidate and baseline below, the
comparison is on the signed convention and "no worse" means **signed candidate
maxDD ≥ signed baseline maxDD**, equivalently **|candidate maxDD| ≤ |baseline
maxDD|** (a shallower or equal drawdown passes; a deeper drawdown fails).

| Gate | Requirement (exact, fixed before results) |
|---|---|
| `data_quality` | §2.2 gate passes: 8/8 pairs + BTC 4h context `ok`; 0 missing/duplicate/misaligned/OHLC/NaN/non-positive; funding 0 misaligned/non-finite/duplicate and 0 missing 8h grid boundaries; all SHA-256 match `DATA_MANIFEST_T2.json`; per-hold funding coverage complete. Any failure → abort (BLOCKED), no result reported as PASS. |
| `baseline_parity` | Candidate engine with the frozen gate reproduces the frozen reference loops' trade lists on all 8 pairs × 2 arms with **0** mismatches on `(pair, side, entry_ms, exit_ms, reason, entry, exit, risk0, bars)`; truncation parity at T\* = 2025-12-15T00:00:00Z passes for baseline and candidate in both arms (0 diffs, `r` within 1e-8); all causality unit tests (§2.3) pass. Any failure → abort. |
| `adequacy` | Pooled candidate **n ≥ 40**, Arm A candidate **n ≥ 40**, Arm B candidate **n ≥ 40** (no adequacy exception invoked). Otherwise INSUFFICIENT → REJECTED_AT_DEV. |
| `arm_c2_return` | Arm A candidate: net expectancy > 0; **profit factor ≥ 1.10**; net expectancy > Arm A baseline expectancy; PF > Arm A baseline PF (strict); signed max drawdown R ≥ Arm A baseline signed max drawdown R (equivalently \|candidate maxDD\| ≤ \|baseline maxDD\|; no worse). |
| `arm_vol_return` | Arm B candidate: net expectancy > 0; **profit factor ≥ 1.10**; net expectancy > Arm B baseline expectancy; PF > Arm B baseline PF (strict); signed max drawdown R ≥ Arm B baseline signed max drawdown R (equivalently \|candidate maxDD\| ≤ \|baseline maxDD\|; no worse). |
| `pooled_return` | Pooled candidate: net expectancy > 0; profit factor ≥ 1.10; pooled candidate expectancy > pooled baseline expectancy; pooled PF > pooled baseline PF (strict); pooled signed max drawdown R ≥ pooled baseline signed max drawdown R (equivalently \|candidate maxDD\| ≤ \|baseline maxDD\|; no worse). |
| `year_stability` | Pooled candidate by calendar year (UTC entry year): when ≥ 2 buckets have n ≥ 5, at least **60 %** of those buckets have positive expectancy (total R > 0); if < 2 buckets have n ≥ 5 the gate is recorded `not_applicable` → treated as passed with a note. Per-arm year tables reported. |
| `chronological_halves` | Split at the median entry_ms of each stream's own trades (baseline and candidate each on their own median, and additionally on a common pooled median reported): candidate pooled and each arm net expectancy > 0 in both halves, and candidate net expectancy ≥ baseline net expectancy in both halves (pooled book). Per-arm halves reported. |
| `regime_context` | Causal BTC context (§2.3; `btc_trend` = bull/bear/range per P23 §3, `btc_vol` = ATR14/close trailing-200 rank ≥0.70 high / ≤0.30 low else mid, `btc_reversal` per P23) for the pooled candidate: (a) every `btc_trend` bucket with candidate n ≥ 20 has expectancy > 0; (b) no `btc_trend` bucket with candidate n ≥ 20 is worse than the baseline's same bucket by more than 0.05 R. Full `btc_trend`/`btc_vol`/`btc_reversal` tables reported for baseline and candidate, both arms and pooled. |
| `side_metrics` | Pooled candidate: every side (LONG, SHORT) with n ≥ 20 has expectancy > 0. Separate LONG/SHORT metrics (n, win %, expectancy, profit factor, total R, max drawdown R) reported for baseline and candidate in each arm and pooled; gross-profit/loss side shares reported. |
| `mechanism_short_share_reduced` | **M1:** candidate accepted-stream SHORT share < baseline accepted-stream SHORT share in **both** arms, and lower by ≥ 5.0 percentage points in the pooled accepted book. |
| `cost_stress` | On the identical trade lists with fees ×2 (14 bps/side) and ×3 (21 bps/side): pooled candidate and each arm's candidate have net expectancy > 0 and profit factor > 1.0 at **both** 2× and 3×. Candidate-vs-baseline deltas at 1×/2×/3× reported (baseline re-costed identically at each scale). |
| `ci_positive` | Stationary bootstrap (2,000 resamples, block length from `tools/mc_robustness.optimal_block_length`, seed **20261221**): 95 % CI lower bound of candidate net expectancy > 0 for the pooled book and each arm; and the paired UTC-calendar-day R-sum difference (candidate − baseline, pooled, days with neither stream = 0) 95 % stationary-bootstrap CI lower bound > 0. |
| `multiple_testing` | (i) BH-FDR at **q = 0.10** across the pre-registered 3-test family (one-sided permutation tests, 10,000 label permutations, seed **20261221**: Arm A cand>base, Arm B cand>base, pooled cand>base): pooled BH-adjusted p ≤ 0.10 (arm adjusted p reported). (ii) Deflated Sharpe Ratio on the pooled candidate R sequence with **N = 105** ledger trials and `trial_sharpes` = per-trade Sharpe of the four pre-registered T2 streams (base A, base B, cand A, cand B): **DSR > 0.50**; the conservative default `trial_sr_variance = 1.0` DSR is reported as an acknowledged uninformative bound (R-multiple units, per P23) and is not a gate. |
| `pbo_diagnostic` | CSCV PBO (`tools/statistical_validation.py::probability_of_backtest_overfitting`) on the calendar-month × 4-stream matrix of monthly R totals (base A, base B, cand A, cand B; union of months, missing = 0): **PBO ≤ 0.50** (pre-registered diagnostic cap; the 4-column estimate is weak and reported with that caveat). |
| `portfolio_risk` | Calendar-bucket (24 h) portfolio bootstrap of the pooled books, 5,000 resamples, seed **20261221**, block length by Politis–White `optimal_block_length` on the daily R series, fixed 0.5 % equity risk per trade: **P(DD ≥ 15 %) candidate ≤ P(DD ≥ 15 %) baseline** (headline risk number); P(DD ≥ 10 %) reported; risk grid {0.25 %, 0.5 %, 1.0 %} reported. **MTM cross-check** (`tools/portfolio_mtm.py` conventions unchanged: 1 h candles from the fresh 1 h files, 0.5 % risk, leverage 3, equity sizing, concurrency, margin, funding, gaps at open): candidate MTM max DD % ≤ baseline MTM max DD %, MTM/realised ratio and the count of exits worse than −1 R reported. Trade-level max drawdown R is covered by `arm_*_return`/`pooled_return`; the headline risk statement is the calendar-bucket bootstrap `P(DD ≥ limit)`, with trade-level and MTM drawdowns stated alongside it. |
| `independent_reproduction` | The reviewer's independent rerun (§7) reproduces every headline metric from the committed per-trade CSV/JSON and the frozen tools within **1e-8** and confirms the pre-registration SHA-256 is unchanged. Otherwise no PASS is recorded. |

### 4.4 Statistical conventions (fixed)

- Deterministic seeds: **20261221** for every bootstrap and permutation
  (trade-level stationary bootstrap 2,000 resamples; portfolio calendar-bucket
  bootstrap 5,000 resamples; paired daily-difference bootstrap 2,000;
  permutation 10,000). Block-length estimator stated explicitly: Politis–White
  via `tools/mc_robustness.optimal_block_length` (`stationary` output) on the
  relevant R series, computed once and recorded in the evidence JSON.
- Non-overlapping targets: per-pair trades are non-overlapping sequentially by
  construction (loop advances `i = exit_i + 1`). Overlap exists only across
  pairs within a book, so drawdown claims use the calendar-bucket portfolio
  bootstrap (AGENTS.md §2b.1) and the paired daily-R difference bootstrap;
  trade-level resampling is reported only alongside them.
- Regime Monte Carlo (`tools/regime_mc.py`) is a diagnostic only and is never
  used to lower a risk number or justify sizing (AGENTS.md §2b.6).
- No claim is a decay claim; any monitoring/sequential claim would need a
  stated false-alarm rate (`tools/edge_monitor.py`) and none is made here.
- DSR/PBO/BH-FDR accounting against the ledger trial count **N = 105** (103 V22
  snapshot rows + V24-T1 + V24-T2) and the family count 15 (§header).

### 4.5 Decision rule (fixed before results)

1. If `data_quality` or `baseline_parity` fails → **BLOCKED**, no PASS, report
   the failure and stop (no re-fetch with changed settings inside this trial).
2. If any gate in §4.3 is `false` → **REJECTED_AT_DEV** with every gate value
   and measured number recorded (no rescue, no re-tune, no re-run).
3. **PASSED_DEV / PAPER_ONLY** only if **all** gates in §4.3 are `true`
   (including `mechanism_short_share_reduced`, `multiple_testing`,
   `cost_stress`, `portfolio_risk` and `independent_reproduction`). A pass is a
   research candidate requiring separate explicit owner approval before any
   further work; it does not change any strategy, config, risk limit, paper
   book or service and does not qualify any paper book (the 100-closed-trade
   forward floor is untouched and separate).

### 4.6 Kill criteria

Stop immediately and record (no result as PASS) on: any data-quality or
manifest-hash failure; any funding settlement missing inside a hold; any
baseline parity, truncation-parity or causality-test failure; any pair
excluded; any need to change the rule, K, pairs, window, costs or gates to
proceed; any instruction conflict with the research-only/no-strategy-change
scope.

---

## 5. Multiple-testing and statistical validation (summary of fixed choices)

- **New trials this cycle:** 1 (V24-T2). **Ledger rows after this trial:** 105
  (103 V22 audit-register rows + V24-T1 + V24-T2). **Family:** C2/VOL
  funding-gate family, 15 trials after this one.
- **Primary family (BH-FDR q = 0.10, 3 tests):** one-sided permutation tests
  of candidate > baseline net expectancy (Arm A, Arm B, pooled), 10,000 label
  permutations, seed 20261221; BH via
  `tools/statistical_validation.py::benjamini_hochberg`. All primary test
  results, raw and adjusted p-values, and effect sizes are reported.
- **Secondary/diagnostic (not gates unless named in §4.3):** Eq. (a)
  descriptive regime/bucket tables (no bucket is selected as a filter and none
  may be used to alter the rule); (b) unfiltered C2/VOL context streams; (c)
  sensitivity excluding `End of Data` trades; (d) interval histograms of
  dynamic funding; (e) monthly tables; (f) trade-quality MFE/MAE giveback
  (descriptive, from 1 h bars, no intrabar ordering claim).
- **DSR / PBO / BH-FDR accounting:** exactly as defined in §4.3
  (`multiple_testing`, `pbo_diagnostic`), against the ledger trial count 105
  and the four pre-registered T2 streams.
- **Cost stress:** 1× / 2× / 3× fees as in §3 and §4.3.
- **Stability:** chronological halves, calendar-year buckets and causal BTC
  regime buckets as in §4.3; separate LONG/SHORT metrics as in §4.3.
- **Risk claims:** calendar-bucket portfolio bootstrap `P(DD ≥ limit)` at 0.5 %
  risk with the risk grid reported, MTM cross-check via `portfolio_mtm.py`,
  trade-level max drawdown R reported alongside; headline = bootstrap
  `P(DD ≥ limit)` (AGENTS.md §2b.5). No diversification/combination claim is
  made, so no matched-risk combination or daily-P&L correlation claim is
  required; realised daily-P&L correlation between the two arms is reported
  descriptively for transparency only.
- **Independent reproduction:** the reviewer reruns the fixed reproduction
  command on `/tmp/data/fresh` (read-only) and must reproduce all headline
  metrics from the committed evidence to 1e-8.

---

## 6. Rollback and safety

- **Files touched (research-only):** this pre-registration,
  `research/external_tech/evidence/v24/T2/` evidence (`PREREGISTRATION_COMMIT.json`,
  `DATA_MANIFEST_T2.json`, `result.json`, `T2_RESULT.md`, `REPRODUCE.md`,
  `trades/*.csv.gz` + `*.json`, `statistics*.json/.md`, review files), new
  research scripts `tools/v24_t2_*.py` and tests `tests/test_v24_t2.py`. Raw
  market data stays in `/tmp/data/fresh` (read-only) and is never committed.
- **Not touched:** no frozen strategy (`core/supply_demand*.py`,
  `core/adaptive_strategy.py`), no `config.yaml`, no risk limit, no
  qualification threshold, no paper state, no service, no deployment, no
  production or live path; no order-placing or credential-holding code; no new
  dependency; no paid API/model/credit; no credential or environment secret is
  read or written.
- **Rollback:** revert the research commit(s) on the task branch; the trial is
  research-only so there is zero production impact and no state to restore.
- **Safety declaration:** research/paper only; no real-money orders; public
  keyless data only; all binds read-only; any candidate promotion or
  deployment requires separate explicit owner approval.

---

## 7. Results and decision (to be completed after the run only)

**No result exists yet.** This section is empty at pre-registration time: no
fresh data has been fetched, mounted, read or analysed for V24-T2, and no
metric has been computed. It may only be filled after the pre-registered run
on `/tmp/data/fresh` with the fixed gates above; no gate may be added,
removed or weakened then.

| Field | Value |
|---|---|
| Completed UTC | *(to be filled after the run)* |
| Raw evidence path(s) | `research/external_tech/evidence/v24/T2/result.json`, `T2_RESULT.md`, `REPRODUCE.md`, `trades/`, `statistics*.json` |
| Baseline (Arm A / Arm B / pooled): n / win % / net expectancy R / profit factor / total R / max drawdown R | *(to be filled)* |
| Candidate (Arm A / Arm B / pooled): n / win % / net expectancy R / profit factor / total R / max drawdown R | *(to be filled)* |
| Separate LONG / SHORT metrics (both arms, pooled; baseline vs candidate) | *(to be filled)* |
| Accepted-stream SHORT share (baseline vs candidate; mechanism M1) | *(to be filled)* |
| Cost stress 1× / 2× / 3× | *(to be filled)* |
| Calendar-year buckets (n ≥ 5 share positive) | *(to be filled)* |
| Chronological halves | *(to be filled)* |
| Causal BTC regime buckets (`btc_trend` / `btc_vol` / `btc_reversal`) | *(to be filled)* |
| Portfolio bootstrap P(DD ≥ 10 %) / P(DD ≥ 15 %) at 0.5 % risk; MTM cross-check | *(to be filled)* |
| Multiple-testing diagnostics (BH-FDR adjusted p, DSR N=105, PBO) | *(to be filled)* |
| Gate table (all §4.3 gates with exact boolean and value) | *(to be filled)* |
| Decision | `PASSED_DEV / PAPER_ONLY` or `REJECTED_AT_DEV` or `BLOCKED` (research-only; no promotion) |
| Limitations and next trigger | *(to be filled; e.g. fresh-pair listing histories, dynamic funding intervals, 1 h/4 h path resolution, per-trade R units, no promotion without separate owner approval)* |

---

## Appendix A — Fixed reproduction interface (implementation stage)

The implementation stage must provide exactly this interface (frozen flags
and paths; no new parameters beyond those named here):

```
VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python \
  tools/v24_t2_funding_gate.py --data /tmp/data/fresh \
  --manifest research/external_tech/evidence/v24/T2/DATA_MANIFEST_T2.json \
  --out research/external_tech/evidence/v24/T2 \
  --seed 20261221 --arms c2,vol --gate c2_tailwind_5e-5,cofg_k90

/home/ubuntu/edge/.venv/bin/python -m pytest -q tests/test_v24_t2.py
```

with `REPRODUCE.md` recording the exact commands, environment
(`VIZHI_FRESH_DATA=/tmp/data/fresh`), Python path, seeds and block-length
values actually used. `result.json` must contain `trial_id` (`V24-T2`),
`pre_registration_sha256`, `fresh_manifest_sha256`, `verdict`
(`PASS`/`REJECT`), `gates` (dict of every §4.3 gate with exact booleans and
values), `metrics` (baseline + candidate: overall/side/halves/year/regimes,
n, expectancy, profit factor, max drawdown R, cost stress, DSR/PBO/BH,
bootstrap/MTM, mechanism SHORT share), and the reproduction command. Evidence
only under `research/external_tech/evidence/v24/T2/`; tools under
`tools/v24_t2_*.py`; tests under `tests/test_v24_t2.py`. No strategy, config,
risk, paper-state, service or production change; no promotion.
