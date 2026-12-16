# INDEPENDENT STRATEGY AUDIT — VIZHI EDGE V17 (round 1)

**Auditor:** independent Free Pi session (`glm-5.3-flash`, `free_unlimited`, provider `free-pi`; `PI_MODEL`/`PI_PROVIDER` verified in the audit environment). The auditor did not write any of the audited code or reports.
**Worktree:** `/home/ubuntu/edge-strategy-audit`, detached at `b6e71a4` (branch `research/strategy-v5`, base `cbf4dee`). No source file was modified; the only file written is this one. Environment note: the audit installed `pandas 3.1.2`, `ccxt 4.5.97` and `ta` into the **user** site-packages (the cycle's `.venv` is absent on this host) to execute the audited tools; no repository file was touched.
**Verdict: ACCEPT WITH CONDITIONS** (details in §E).

---

## A. Methodology and correctness

### A1. `tools/strategy_qualification.py` — `funding_coverage()` / `_funding_binance()`

**The two mid-cycle fixes are real and verified.**

Proof (sandboxed reproduction, cache root redirected to a temp dir, fetcher stubbed so no network is touched):

| Scenario | Result |
|---|---|
| 30-day cache (90 events) presented to a 180-day request | **refetched** from the network (1 fetch call), returned coverage **0.1648**, `ok=False`, events 90/540 |
| Full 541-event cache, same 180-day request | reused, **0** fetch calls |
| `validation_ok` mirror with one pair at 16.7 % coverage | **False** |

The committed 365-day artifact confirms the fix in production form: all 10 pairs have `bars=8760, missing=0`, funding events 1092–1095 of 1094 expected, coverage 0.9965–0.9992, `funding_covered=True` for every pair, `funding_errors=[]`, `validation_ok=True`. `validation_ok` is false whenever **any** pair with a `funding_coverage` field is below 98 % — proven above and by code reading (`strategy_qualification.py:331-337`).

**Finding A1-F1 (MEDIUM) — the coverage metric is endpoint-span based; a cache with a missing middle passes.**
`funding_coverage()` (lines 62–80) computes coverage as `(min(last,until) − max(first,since)) / (until − since)`. It records `events` and `expected` but does **not** use them in `ok`. Proof: a cache containing only 4 events at the window endpoints (span ≈ 100 %, 4/541 events) is accepted, `ok=True`, and **reused without a refetch**. On Binance USD-M funding is continuous every 8 h so this is unlikely in practice, but the gate the report leans on ("complete funding") does not actually prove completeness. Required fix: also require `events / expected ≥ 0.98` (with a small tolerance for the boundary event).

**Finding A1-F2 (LOW) — `validation_ok` does not require the requested pair set to load.** A pair whose candles fail is recorded as `{'error': …}` without a `missing_bars` key and is silently excluded from both the universe and the gate. A run that lost 15 of 20 pairs would still print `validation_ok=True`. If `BTC/USDT:USDT` were lost, `adaptive_pro` would silently run without its leader. Required fix: gate on `len(loaded pairs) == len(requested pairs)` (the committed runs are clean — 10/10 and 20/20 loaded — so no committed number is affected).

### A2. `tools/feature_conditioning.py` — causality, BH-FDR, split

**No leak could be constructed.** Evidence:

1. *Instrumented leak probe over all 97 adaptive trades* (the tool's own `features_for` run trade-by-trade, asserting every consumed timestamp ≤ decision time): 4h buckets used with close > cutoff: **0/97**; 1d buckets: **0/97**; funding rows after entry: **0/97**; BTC rows after cutoff: **0/97**. The decision bar for the first trade is `2026-01-05 17:00` for an entry at `18:00` — exactly the bar that closed at the entry decision.
2. `_htf()` stamps each resampled bucket with `closed = index + rule` and every consumer selects on `closed ≤ cutoff` (`feature_conditioning.py:96-112, 176-196`) — the V17-F01 fix is in place and behaves as described.
3. The BTC join is by **time** (`merge on='dt'` after filtering `dt ≤ cutoff`, lines 203-209), not by row position — a positional join leak is not possible.
4. Funding lookup is `searchsorted(ms, 'right') − 1` = last settled rate at or before entry (line 216). Causal.
5. The 70/30 split is by time: rows sorted by `entry_dt`, `cut = rows[int(n*0.70)]['entry_dt']` → committed split cutoff `2026-10-17 15:00Z`, IS strictly before it.
6. `_bh()` matches a reference Benjamini–Hochberg step-up implementation to 1e-12 on **200 random families** (sizes 2–39) and on the textbook example (p = 0.005, 0.01, 0.03, 0.04 → q = 0.02, 0.02, 0.04, 0.04).
7. Full re-run reproduction: `adaptive_pro` re-run matches the committed `features_adaptive_pro_365.json` on n (97), split cutoff, family size (31), min_n, and every combination to ≤ 0.0006 R (rounding/pandas-version noise).

**Finding A2-F1 (MEDIUM) — significance is computed on the pooled sample, contradicting the module docstring.** The docstring says the stream is split "before any bucket is read", but `main()` computes bucket stats, `rest`, and the Welch p-values on **all** rows (IS+OOS combined, lines 262-286); the `is`/`oos` entries are descriptive only. The bucket edges are pre-registered in `NUM_EDGES`, which limits the damage, but a bucket could still be selected for a report because it looks good on the full sample including the holdout. Required fix: compute p-values and the FDR family on the IS half only, or correct the docstring and the master report's description.

**Finding A2-F2 (LOW)** — `rest = [x for x in rows if x not in group]` uses dict *equality*, so two value-identical rows (same features and r) would misclassify; with real-valued r this is measure-zero. Use identity (`id(x)`) or indices.

### A3. `tools/c2_variants.py` — baseline equivalence

**Independently re-run:** `python3 tools/c2_variants.py --pairs 8 --variants baseline --validate --json /tmp/audit_c2_validate.json` → `baseline validation: checked=850 mismatches=0`, 365 d `n=391 exp=+0.126R pf=1.21 P(E≤0)=0.1495`. Matches the committed `c2_variants.json` validation block (`checked: 850, mismatches: 0, ok: true`) and the headline numbers.

Code comparison against the frozen `edge-research-v4/tools/research_v4/regime_framework.py::simulate_pair` (trend_pullback/base): identical signal read on closed bar `i`, entry at `i+1` open, same risk0 gate, same 30-bar cap, identical intrabar check order (open-stop → open-target → lo/hi stop → lo/hi target — stop before target, gap fills at open), same `funding_covers` skip, same `execution_costs(... venue='binance')` call, same `funding_cost_r`, same loop restart `i = exit_i + 1`. The validation compares `entry_dt` and `r` within 1e-9 per trade over all 850 — a genuine trade-for-trade equivalence proof.

**Scope note (LOW):** the equivalence is proven *relative to the shared cached data* (`rf._state` from `/tmp/ve-v4`). It proves the harness executes the frozen rule identically; it does not re-verify the upstream candle/funding data itself (hashes are committed; I did not re-fetch from Binance to compare).

**Boundary note (LOW):** `_funding_before()` uses `ts <= entry_ms`, so a funding settlement exactly at the entry-bar open is treated as known. The settled rate is fixed at the settlement instant, so this is knowable at entry, and `c2_variants`, `adaptive_variants` and `strategy_qualification` all use the same convention. Not a leak; worth one sentence in the docs.

**Finding A3-F1 (LOW)** — `--runs` is parsed but ignored (`mc()` always uses 2000). Cosmetic.

### A4. `tools/adaptive_variants.py`

**`BtcStrict` cannot peek.** `replay_pair` (strategy_matrix.py:186-215) clips *both* the leader 1h window and the leader 4h frame to bars whose close ≤ decision time (`l_ts_ns + l_step_ns <= cut`, `lh_ts + lh_step <= cut`), additionally requires the leader's last bar to close exactly at the decision time, and only then calls `prepare_market(1, {'BTC/USDT': {'df': lw, 'htf': lhw}})`. `trend_from_htf()` reads `iloc[-1]` of that closed frame. The pair-level `StrictTrend` variant receives `htf_df=hh`, which is clipped by the same `htf_close_ns + step <= cut` filter. No forming bucket reaches either variant.

**The funding-tailwind pair-label bug fix is verified.** `run_variant` binds `model.funding = {'PAIR': funding.get(pair) or []}` immediately before each pair's replay (adaptive_variants.py:160-166), matching the literal `'PAIR'` label that `replay_pair` passes to `check_entry` (strategy_matrix.py:214). The committed `adaptive_funding_tailwind_365.json` shows the corrected run: **n=13** (not 0), exp +1.173 R, holdout **−1.161 R over 4 trades** — correctly reported as a rejection. The entry look-up takes the last settled rate with `ts <= entry_ms` where `entry_ms` = decision-bar close = entry open; same boundary convention as A3, not a leak.

**Findings:**

* **A4-F1 (MEDIUM) — ADP1 (`strict_trend`) has no committed evidence.** The ledger (V17-ADP) records "no effect: every shipped signal already passes … REJECTED (redundant)", but the committed `adaptive_variants_365.json` contains only `baseline`, `btc_strict` and `funding_tailwind`. There is no JSON a reader can check the "no effect" claim against. Required fix: commit the strict_trend run or mark ADP1 `NOT VERIFIED` in the ledger.
* **A4-F2 (LOW) — stale docstring numbers contradict the corrected study.** The `StrictTrend` docstring cites "the 'mixed' 4h bucket carried −0.599 R"; the corrected `features_supply_demand_v1_365.json` says **−0.525 R (n=58)** — −0.599 was the pre-fix (leaky) number. The `BtcStrict` docstring claims "the 27 trades where that slower structure disagreed carried +0.16 R against +1.03 R"; the corrected study gives 20 non-aligned trades at **−0.379 R** (10 readable misaligned at −0.255, 10 unreadable at −0.503) and 77 aligned at +1.027 R. The direction of the docstring claim ("disagreement is bad") survives; the specific numbers do not. Docstrings of research tools should cite the corrected evidence.
* **A4-F3 (LOW)** — the OOS split and folds use `entry_dt < cut` with `cut` derived from max *exit* time; consistent and time-based, but the fold edges are span-interpolated rather than calendar-anchored. Cosmetic given the disclosure.

### A5. `tools/gold_qualification.py`

**PAXG spot-short exclusion: correct and complete.** 81 raw PAXG trades = 47 longs kept + 34 shorts excluded (`excluded_non_executable=34`); the instrument facts query the actual venue market (`binance:PAXG/USDT`, `type=spot`, `shortable=False`), an unknown instrument type is treated as spot (conservative), and `monthly_report.py --gold-executable` applies the same rule for the monthly tables. Funding for the spot book is correctly **not** charged (spot has no funding).

**Funding sign: correct.** `funding_cost_r` returns `sign × entry × Σrate / risk0` with `sign=+1` for longs; `item['r'] = t['r'] − cost`. A long pays when the rate is positive, a short receives — the right sign, in R on the trade's own risk unit.

**Doubled cost: right notional.** `extra = 2 × 0.0007 × entry / risk0` — the lab charged 0.07 %/side on per-unit price; doubling adds 0.07 % per side on the same per-unit notional, converted to R by the trade's own `risk0`. Applied on the `clean` (executable, funding-adjusted) set. Correct.

**Findings:**

* **A5-F1 (MEDIUM) — the promised median-rate fallback does not exist; unknown-funding trades are charged zero.** The module docstring says funding is charged "per-trade when the venue publishes the whole holding window, **otherwise the instrument's median published rate**". The code returns `cost = 0.0` for trades before the Gate 179-day floor (`funding_cost_r` → `None` → `funding_unknown += 1; cost = 0.0`, lines 176-186). In the committed run, **8 of 20** Gate XAU trades and **4 of 23** Gate CL trades predate the floor (2026-06-18) and were carried at zero funding into `funding_adjusted`. The reports disclose the *count* ("4–8 older trades flagged funding-unknown") but not that the promised fallback was replaced by a free pass, and never quantify the bias. Gate XAU +0.526 R and CL +0.337 R are therefore upper bounds, not estimates. Required fix: implement the median-rate charge (or exclude the unknown trades and report both), and state the sensitivity.
* **A5-F2 (LOW)** — the JSON's `executable` block is literally `stats(clean)`, identical to `funding_adjusted` (verified equal for all five instruments). There is no pre-funding executable stat in the JSON; the comparison report's "+0.447 before funding" was computed outside this tool (it does reproduce from the raw trades file: +0.4466, n=141).
* **A5-F3 (LOW)** — `--fee-double` is parsed, defaulted `True` and never read.

---

## B. Reproduction of the numbers from the committed JSONs

Every figure below was recomputed from the committed evidence files with an independent script (stdlib only unless stated), not taken from prose.

### B1. C2 variants — CONFIRMED with two presentation defects

| Claim (report) | Recomputed from JSON | Status |
|---|---|---|
| tailwind 365 d n=160, +0.334 R, PF 1.61 | n=160, +0.3338, PF 1.610 | ✅ |
| tailwind 730 d n=309, +0.284 R, PF 1.49 | n=309, +0.2836, PF 1.493 | ✅ |
| short-only 365 d +0.415, PF 1.81; 730 d +0.348 | +0.4152/1.806; +0.3476/1.626 | ✅ |
| P(E≤0) 1.8 % (tailwind), 0.9 % (short-only); DD95 22.7 % / 19.3 % | 0.018/22.71 %; 0.009/19.33 % | ✅ |
| all 8 pairs positive (tailwind 365 d) | BTC +0.256, ETH +0.603, SOL +0.325, BNB +0.735, XRP +0.076, LTC +0.514, DOGE +0.190, ADA +0.317 | ✅ (XRP thin) |
| threshold gradient −0.5 bp +0.144 → 0 +0.106 → +0.25 +0.313 → +0.5 +0.334 → +1.0 +0.720, +2 bp n=0 | identical in `c2_threshold_scan.json` (n = 345/291/211/160/61/0) | ✅ monotone to +1 bp, then sample collapse |
| **"All four calendar folds are positive (+0.274/+0.079/+0.195/+0.455)"** | reproduces **exactly** — but only as **full-history span quarters (2024-10-07…2026-12-11) with exit-month attribution** | ⚠️ see B1-F1 |
| short-only folds +0.267/+0.191/+0.284/+0.488 | same convention, exact match | ⚠️ same |
| per-pair expectancy (short-only 365 d) | ADA +0.317, BNB +0.735, BTC +0.207, DOGE +0.322, ETH +0.660, LTC +0.514, SOL +0.869, XRP +0.076 | ✅ |

**Finding B1-F1 (MEDIUM→HIGH as a reporting defect) — the folds are full-history, exit-attributed, and the 365-day folds are never shown; the 365-day fold 3 is negative.** Under the convention the reports imply (365-day window, calendar quarters), the recomputed folds are:

* tailwind: **+0.305 / +0.279 / −0.400 (PF 0.44) / +0.715**
* short-only: **+0.305 / +0.618 / −0.341 (PF 0.51) / +0.706**

The committed trades show a **negative Jun–Sep 2026 quarter for the candidate in its own headline window**, and no report mentions it. The numbers printed in the reports are real but come from a different (full-history, exit-month) cut, presented immediately after 365 d/730 d rows in `STRATEGY_MASTER_FINAL_REPORT.md` §5.3 and juxtaposed with "365 d: … all 4 folds … positive" in `STRATEGY_EXPERIMENT_LEDGER.md` V17-C2F, and "C2 funding is positive in all four folds" in `STRATEGY_COMPARISON_REPORT.md` §5. A reader will apply the claim to the 365-day window, where it is false. Required fix: state the fold convention, add the 365-day folds, and disclose the negative quarter.

**Finding B1-F2 (MEDIUM) — composition quotes are not traceable.** Master §5.3: "the filter keeps 153 shorts at +0.379 R" (evidence: 141 shorts at +0.415 over 365 d; 278 at +0.348 over 730 d; 290 at +0.324 all-time — 153/+0.379 matches none) and "the long side of the filter (19 trades, −0.239 R)" (evidence: 19 longs at **−0.270** over 365 d; 31 at −0.290 all-time). The counts match, the expectancies do not. This violates the project's own rule ("No numbers are typed by hand: if a report disagrees with this output, the report is wrong", `tools/report_numbers.py`).

### B2. C2 baseline — CONFIRMED

365 d n=391, +0.1255 R, PF 1.2106; 730 d n=766, +0.0608 R, PF 1.097. In-sample (pre-holdout) −0.0098 R over 745 trades — all as reported (§3, §5.3).

### B3. Adaptive — CONFIRMED

365 d baseline n=97, +0.7373 R, PF 2.170; holdout (last 30 %) n=47, +0.388 R; `btc_strict` n=88, +0.829 R, PF 2.377, holdout n=43 +0.411 R — all from `adaptive_variants_365.json`. MC P(E≤0)=3.05 %, DD95 22.8 % as in the comparison report. Funding-tailwind variant n=13, +1.173, holdout −1.161 (4 trades) as reported and rejected.

### B4. Supply & Demand — CONFIRMED

`win365.json` sd_v1: n=290; stop-outs 204 = **70.3 %** at mean **−1.14 R**; TPs 86 = **29.7 %** at **+1.83 R**; PF 0.679; break-even win rate 1.1382/(1.1382+1.8330) = **38.3 %** (report: 38.4 % — rounding-level difference, immaterial). Longs −0.400 vs shorts −0.162 (report −0.399/−0.163 ✅); regimes up −0.425 / flat −0.371 (report −0.424/−0.372 ✅); stricter 4h structure keeps 209 trades (−27.9 %, report "27 %") at −0.242 R ✅.

### B5. Golden Oil — CONFIRMED (with the A5-F1 caveat)

Executable counts exactly as reported: PAXG 47 (34 spot shorts excluded), XAU Gate 20, XAU Binance 27, CL Gate 23, CL Binance 24. Funding-adjusted expectancy +0.527/+0.319/+0.337/+0.267/+0.669 and doubled-cost +0.480/+0.273/+0.290/+0.220/+0.622 — all match `gold_qualification.json`. Pooled executable n=141, +0.459 R funding-adjusted, +0.447 before funding (comparison report ✅). Gate instruments' figures are upper bounds per A5-F1.

### B6. Monthly tables — CONFIRMED with convention notes

* Adaptive (`monthly_all.json` stream vs `adaptive_variants_365.json` trades): **12/12 months reproduce exactly** (exit-month bucketing).
* C2 funding (`monthly_c2.json` vs `c2_variants.json` tailwind trades): **12/13 months reproduce exactly**; the 2025-12 row (n=16, +5.461 R) counts all trades *exiting* in Dec-2025 including 6 entered before the 365-day cutoff, while the 365d headline (n=160) counts entries. Same tool convention (`monthly_report.py` buckets by `dt` = exit), but the difference between the monthly table and the window metrics is nowhere stated.
* **The "one month is 76 % of the year" claim is TRUE:** June 2026 = +54.20 R of +71.52 R total = **75.8 %**, and it is disclosed prominently in the master report §5.2/§6 and the monthly report notes.
* **Finding B6-F1 (LOW)** — monthly report says short-only is "positive in 9 of 12 active 2026 months (75 %)"; the committed stream shows **8 of 11 active months (73 %)** (2026-09 has n=0 and was apparently counted as active-and-positive). Master §6 repeats the 75 %.
* **Finding B6-F2 (LOW)** — the monthly report's "year total rises from +46.8 R to +55.2 R" mixes exit-month sums with the window metrics (49.1 R / 53.4 R in the master report §7); two different attributions of the same year in two reports without a flag.
* Portfolio: combined 365 d +124.9 R = 71.5 + 53.4 ✅; 12 position-overlap days ✅. The correlation 0.066 I could only reproduce as **0.045** with exit-day attribution over 221 common days — the tool/convention behind 0.066 and "126 common days" is not committed. Direction (near-zero) is robust; the specific number is **NOT VERIFIED**.

---

## C. Claims audit

| # | Claim (source) | Verdict | Evidence |
|---|---|---|---|
| C1 | C2 funding tailwind is a real, reproducible improvement (master §V, §5.3) | **SUPPORTED** | 365 d +0.334 vs +0.126 (n=160/391), 730 d +0.284 vs +0.061, P(E≤0) 1.8 % vs 15.0 %, 8/8 pairs positive, monotone threshold gradient — all reproduced from JSON |
| C2 | "All four calendar folds are positive" in the 365-day context (master §5.3, ledger V17-C2F, comparison §5) | **OVERSTATED** | the printed folds are full-history/exit-attributed; the 365-day fold 3 is −0.400 (tailwind) / −0.341 (short-only) and is disclosed nowhere (B1-F1) |
| C3 | Short-only refinement is post-hoc and disclosed (master §5.3, comparison §1) | **SUPPORTED** | explicit "disclosed as a post-hoc refinement … removed after inspecting composition" in both reports |
| C4 | Adaptive is positive but concentration-fragile; June = 76 % of the year (master §5.2, §6) | **SUPPORTED** | +0.737/PF 2.17/n=97 reproduced; June +54.2 of +71.5 R = 75.8 %, 5 of 11 months negative, disclosed |
| C5 | Supply & Demand rejected on mechanism, not filters (master §5.1, ledger V17-SD) | **SUPPORTED** | −0.257 R/PF 0.68/n=290 in every window; 70.3 % stop-outs vs 38.4 % BE win rate; no feature bucket survives FDR; stricter structure still −0.242 R |
| C6 | Golden Oil INSUFFICIENT_EVIDENCE, paper-only (master §5.4) | **SUPPORTED** | n=20–47 per instrument < 40-trade floor; positive after funding and doubled cost; Gate figures are upper bounds (A5-F1) — disclosed as "funding-unknown" but not quantified |
| C7 | The aspirational 80 % monthly win rate was not manufactured (master §6, monthly notes) | **SUPPORTED** | best candidate reaches 73–75 % of active months; the reports state that forcing higher would cut samples below the floor; no tuning trail toward 80 % exists in the ledger; my recomputation gives 8/11 (73 %) — the 9/12/75 % figure is a small miscount (B6-F1), not a manufacture |
| C8 | No strategy is called QUALIFIED when its gates fail (master §8) | **SUPPORTED** | verdicts are PROMISING_RESEARCH_CANDIDATE / INSUFFICIENT_EVIDENCE / REJECTED only; §8 explicitly says none is `QUALIFIED_FOR_PAPER_TEST`; the paper plan requires ≥ 100 forward trades, PF ≥ 1.3, P(E≤0) ≤ 0.10 before any book qualifies; `btc_strict` and Adaptive funding-tailwind are recorded as rejections despite positive headline numbers |
| C9 | Limitations (10 vs 20 pairs; threshold selection on the evaluation history; 730 d crypto pending; 90 d pre-fix) are honest (master §10) | **SUPPORTED with one gap** | §10.1–§10.6 all verified against the files (win365 has 10 pairs, win30/180 have 20; no `win730.json` exists; win90 has no coverage fields and is disclosed). **Gap:** the 30-day window is also a pre-fix file (`win30.json`, generated 2026-12-13T18:44, no coverage fields) and is not disclosed; the ledger's "All baseline windows are regenerated under the fixed funding contract" is inaccurate for 30 d and 90 d (B-F3) |
| C10 | No sentence claims a live or real-money result | **SUPPORTED** | all five reports describe replay/paper only; deployment evidence confirms `live_mode_accounts: []`, `stored_api_keys: []`, `paper_mode: True`; master §10.6 states no live result exists |
| C11 | Baseline validation 850/850 (master §2, ledger V17-C2F) | **SUPPORTED** | independently re-run: checked=850, mismatches=0 (A3) |
| C12 | "Complete funding" for the regenerated baselines (master §3) | **SUPPORTED for 180/365 d; OVERSTATED as a blanket claim** | win365/win180 show ≥ 99.65 % coverage per pair; win30/win90 are pre-fix files (C9 gap) |
| C13 | Paper plan: Adaptive "fold 1 negative historically" | **CONTRADICTED (as written)** | committed folds show fold 1 +0.079 R (positive); if an earlier cycle's fold was meant, the plan must say which cycle |
| C14 | Portfolio correlation 0.066 (master §7) | **NOT VERIFIED** | recomputed 0.045 with exit-day attribution; convention not committed (B6) |

---

## D. Scope and safety

1. **Frozen code untouched:** `git diff cbf4dee..HEAD -- core config.yaml` → **0 lines**. The full diff touches only `tools/` (6 files), the strategy reports, `WORK_PROGRESS.md`, `research/V17_CHECKPOINT.md` and evidence JSONs. No `deploy/`, `ops/`, risk-limit or service change.
2. **Deployed checkout:** `deployment_v167.json` — rehearsal and preflight on a backup copy (integrity ok, counts match: 5 users / 8 trades / 67 paper-funding rows), `checkout.head = cbf4dee…`, services restarted, `post.running_commit = cbf4dee8f5bf…`. `staging_verify_v167.json` — services engine/web/c2-paper all up, heartbeat 18.7 s, `critical: []`, `ok: true`.
3. **No order placed / paper only:** `paper_only: {accounts: 5, live_mode_accounts: [], stored_api_keys: [], ok: true}`; dashboard check `paper_mode: true, all_paper_in_db: true`; funding/fee checks read paper books only. This is verified through the committed evidence; I did not independently query the exchange (see §F).
4. **Model register:** `AUDITOR_MODELS.md` registers only `free_unlimited` models; the audit session ran with `PI_PROVIDER=free-pi`, `PI_MODEL=glm-5.3-flash`. No paid model configured; no credits purchased.
5. **No restart/deploy was performed by this audit.**

---

## E. Verdict

**ACCEPT WITH CONDITIONS.**

The two admitted methodology defects are genuinely fixed and the fixes are proven (A1, A2), the frozen-simulator equivalence is real and independently reproducible (A3), no look-ahead survives in the feature path (A2), the frozen strategies/config were not touched (D), and every headline number I tested reproduces from the committed JSONs — including the uncomfortable ones (S&D's 70 % stop-outs, Adaptive's one-month concentration, the small gold sample). The candidate classification (C2 tailwind = promising research candidate, paper-only; Adaptive = promising but fragile; S&D = rejected; gold = insufficient) is consistent with the evidence and with the project's own gates.

The conditions below are reporting/tooling defects; none changes a verdict, but all must be closed before this cycle's reports are quoted anywhere:

1. **(B1-F1)** Relabel the C2 "four calendar folds" as full-history exit-month folds, publish the 365-day folds, and disclose the negative Jun–Sep 2026 quarter (−0.400 R tailwind / −0.341 R short-only, PF 0.44/0.51). Fix in master §5.3, ledger V17-C2F, comparison §5.
2. **(A1-F1)** Extend `funding_coverage()` to require event-count coverage (`events/expected ≥ 0.98`) in addition to endpoint span; regenerate or annotate affected future runs.
3. **(A5-F1)** In `gold_qualification.py`, implement the documented median-rate fallback for pre-floor Gate trades (or exclude them and report both variants), and quantify the effect on the Gate expectancies in the master report.
4. **(C9/B-F3)** Correct "all baseline windows are regenerated" (ledger V17-B): `win30.json` and `win90.json` are pre-fix files; regenerate the 30-day window or add it to master §10.5's disclosure.
5. **(B1-F2, A4-F2)** Replace the untraceable numbers with the evidence values: 153 shorts/+0.379 → 141/+0.415; 19 trades/−0.239 → −0.270; "27 trades +0.16 R" → 20 trades −0.379 R; "mixed −0.599 R" → −0.525 R; "9 of 12 active months (75 %)" → 8 of 11 (73 %); monthly report's +46.8/+55.2 → state the attribution convention.
6. **(A4-F1)** Commit the `strict_trend` (ADP1) evidence run or mark ADP1 `NOT VERIFIED` in the ledger.
7. **(A2-F1)** Compute the feature-study significance/FDR family on the in-sample half only, or correct the docstring and the master report's method description.
8. **(A1-F2, minor)** Gate `validation_ok` on the requested pair set actually loading.

## F. What this audit could not verify, and why

* **No exchange-side order check.** "No order was placed" is verified through the committed staging evidence (paper-only accounts, no live-mode accounts, no stored keys). I did not query Binance/Gate directly, and the audit made no order itself.
* **Upstream data authenticity.** All reproductions use the cycle's cached candles/funding (`/tmp/ve-qual`, `/tmp/ve-v4`, with committed hashes). I did not re-fetch from Binance to prove the caches match the venue; the 850-trade equivalence is relative to that data.
* **The 0.066 portfolio correlation and "126 common days"** — the computing convention is not in any committed artifact; my exit-day recomputation gives 0.045/221 days. Direction robust, number unverified.
* **The pre-fix 90-day direction claim** ("does not depend on ~0.001 R/trade", master §10.5) — an assertion; I did not re-run the 90-day window with corrected funding.
* **`edge-research-v4` internals** (cost model, data pipeline) are taken as the frozen reference, as scoped; only the harness equivalence was audited.
* **Pandas version skew:** the cycle's `.venv` is absent; my re-runs used pandas 3.1.2. Agreement with the committed artifacts was at rounding level everywhere it was tested, but bit-identity was not achievable.

## G. Commands and counts (exact)

```
git -C /home/ubuntu/edge-strategy-audit log --oneline -5          # b6e71a4 … cbf4dee
git diff cbf4dee..HEAD -- core config.yaml | wc -l                # 0
git diff cbf4dee..HEAD --stat | tail -1                           # 33 files, +79656/−350

# A1 (sandboxed, stubbed fetcher): 30d cache → 180d request
#   refetched=True, coverage=0.1648, ok=False, events 90/540
#   full cache: refetched=False; validation_ok mirror with 16.7% pair: False
#   endpoint-only cache (4/541 events, span 100%): ok=True, reused  ← A1-F1

# A2
python3 tools/feature_conditioning.py --trades …/win365.json --strategy adaptive_pro \
    --json /tmp/audit_features_adaptive.json
#   97 trades, cutoff 2026-10-17T15:00Z, family=31 — matches committed JSON
#   leak probe: 0/97 violations on 4h, 1d, funding, BTC joins
#   BH-FDR: 200/200 random families match reference (atol 1e-12)

# A3
python3 tools/c2_variants.py --pairs 8 --variants baseline --validate \
    --json /tmp/audit_c2_validate.json
#   baseline validation: checked=850 mismatches=0; 365d n=391 exp=+0.126R pf=1.21

# B (stdlib re-computation over the committed JSONs)
#   c2_variants.json / c2_short_only.json / c2_threshold_scan.json /
#   adaptive_variants_365.json / adaptive_funding_tailwind_365.json /
#   win30/90/180/365.json / gold_oil_trades_tp6.json / gold_qualification.json /
#   monthly_all.json / monthly_c2.json / features_*.json
#   — every figure in §B above; fold conventions tested: gen-anchored quarters,
#     span quarters (entry/exit edges × entry/exit attribution) — only
#     exit-span edges + exit attribution reproduces the printed folds.

# D
git -C /home/ubuntu/edge-staging … (not a git repo; checkout proven via
#   deployment_v167.json checkout.head / post.running_commit = cbf4dee)
env | grep ^PI_   # PI_PROVIDER=free-pi, PI_MODEL=glm-5.3-flash
```

Evidence files inspected: 22 JSONs under `research/external_tech/evidence/strategy/`, 2 under `…/evidence/`, 6 tools, 4 strategy classes, 1 frozen simulator, 5 reports, 3 policy/ledger files.

---

# ROUND 2 — condition closure

**Auditor:** the same independent session lineage (`PI_PROVIDER=free-pi`, `PI_MODEL=glm-5.3-flash`, verified via `env | grep ^PI_`); the auditor wrote none of the audited code.
**Worktree:** `/home/ubuntu/edge-strategy-audit-r2`, detached at `12d1dd4` (branch `research/strategy-v5`, repair commit on top of `b6e71a4`, base `cbf4dee`). No source file modified; the only file written is this section. No service restarted or deployed.
**Verdict: ACCEPT — all eight round-1 conditions are closed and verified**, with two LOW new findings (N1, N2) that do not change any verdict and one residual NOT-VERIFIED item (C14 sub-check), detailed below.

Scope check first: `git diff cbf4dee..HEAD -- core config.yaml` → **0 lines**. The repair commit touches only `tools/` (6 files, +279/−22), the strategy reports, the repair history and evidence JSONs. Deployed staging commit re-confirmed from `research/external_tech/evidence/deployment_v167.json`: `target_commit = steps.checkout.head = steps.preflight.release_commit = cbf4dee8f5bf…` and `steps.post.running_commit = cbf4dee8f5bf…`; `staging_verify_v167.json` has `critical: []`, `ok: true`, services `vizhi-staging-engine / vizhi-staging-web / vizhi-c2-paper` all True, `dashboard.paper_mode = true`, `paper_only.live_mode_accounts` and `stored_api_keys` empty. No live/real-money change exists.

## Per-condition table

| # | Condition | Verdict | Proof (file:line / command / reproduced number) |
|---|---|---|---|
| 1 | **B1-F1** fold conventions + negative quarter disclosure | **FIXED** | New `tools/c2_robustness.py` writes `c2_robustness.json` with `conventions` (entry_dt/dt/365d_window) and three cuts per variant. Re-ran `python3 tools/c2_robustness.py --json /tmp/audit2_c2_robustness.json`: byte-equal to the committed file except `generated_utc`. Reproduced `funding_tailwind 365d_span_quarters_by_entry` = **+0.338 / +0.279 / −0.426 (n=25, PF 0.415) / +0.748**, `funding_short_only` fold 3 = **−0.372 (PF 0.48)**, exit-attribution cut −0.401/−0.341, full-history by-exit +0.274/+0.079/+0.195/+0.455 — all as the task stated. Disclosed at `STRATEGY_MASTER_FINAL_REPORT.md:158-167` ("−0.426 (n=25, PF 0.42) … 'all four folds positive' applies only to the full-history cut"), `STRATEGY_EXPERIMENT_LEDGER.md:118` (both cuts, negative quarter named), `STRATEGY_COMPARISON_REPORT.md:67-69`, `PAPER_TRADING_QUALIFICATION_PLAN.md:26` ("3 of 4 in-window quarters positive"). |
| 2 | **B1-F2 / A4-F2** traceable composition + docstring numbers | **FIXED** | Recomputed from `c2_variants.json` 365 d trades: n=160 = 141 SHORT (+0.4152) + 19 LONG (−0.2702); `c2_short_only.json` 365 d = 141 shorts +0.4152. Master §5.3 (`STRATEGY_MASTER_FINAL_REPORT.md:168-174`) states exactly these. `tools/adaptive_variants.py:17-19` now cites −0.525 R vs −0.242 aligned, explicitly withdrawing −0.599 as pre-fix. I could not reproduce a "20 trades −0.379 R" docstring line because **the `BtcStrict` docstring still carries the old numbers** ("the 27 trades … +0.16 R against +1.03 R", `tools/adaptive_variants.py:94-96`) — see N1. The claimed `−0.525` edit is real; the `BtcStrict` half of A4-F2 was **not** applied. |
| 3 | **A1-F1** event-count coverage gate | **FIXED** | `strategy_qualification.py:84-93`: `count_ok = len(stamps) >= 0.98*expected − 2`, `ok = span_ok and count_ok`. Re-ran the round-1 endpoint-only probe (`funding_coverage` with 4 events at window ends, span 1.0, expected 540): `{'ok': False, 'events': 4, 'expected': 540, 'coverage': 1.0, 'event_coverage': 0.0074}` — **rejected**. Committed windows: `coverage_audit.json` min event ratio 1.000 (30 d), 1.000 (90 d), 0.9944 (180 d), 0.9973 (365 d); `win30/win90` carry `loaded_pairs == requested_pairs` (20/20) natively. |
| 4 | **A1-F2** `validation_ok` on loaded pairs | **FIXED (code + stubbed run)** | `strategy_qualification.py:338-342`: `loaded_pairs = [p for p,v in out['data'].items() if 'bars' in v]`; gate requires `len(loaded_pairs) == len(pairs)`. Stubbed run: forced `ATOM/USDT:USDT` candle load to raise → record `{'error': 'RuntimeError: stubbed candle failure'}`, output `requested 20 / loaded 19 / validation_ok False`, **process exit code 2**. |
| 5 | **A2-F1 / A2-F2** IS-only p-values, identity membership | **FIXED** | Diff `b6e71a4..HEAD -- tools/feature_conditioning.py`: `g`/`rest`/p computed from `is_rows` via `id(x)` sets, `p_basis: 'in_sample_only'`, BH family over IS-only p's. Re-ran `feature_conditioning.py` for `adaptive_pro` and `supply_demand_v1` on `win365.json`: **max |Δp| = 0.0** across all 31/35 tests vs the committed JSONs (bit-identical this time), same split cutoff and family sizes. C2 funding bucket: `is_p=0.0348, q=0.6093` as claimed. Master §4 (`:93,97-102`) and ledger F-4 (`:77,83`) state IS-only testing, q=0.61, "no feature×bucket in any strategy survives BH-FDR", and that the variant table is the evidence, not the feature screen. **But the sentence "no bucket survives FDR in any strategy" is contradicted by `features_adaptive_pro_365.json`**: `atr_pct [0.004,0.008)` has q=0.0019 — see N2. |
| 6 | **A3-F1 / A5-F3** `--runs` reaches bootstrap; `--fee-double` removed | **FIXED** | `adaptive_variants.py:178,237,280`: `runs` threaded `argparse → run_variant → mc → simulate`; `simulate(r, runs=500, block=…)` returns `runs: 500` (deterministic engine, verified). `gold_qualification.py`: `--fee-double` argparse entry deleted (diff b6e71a4..HEAD confirms). |
| 7 | **A4-F1** strict_trend evidence committed | **FIXED** | `adaptive_strict_trend_365.json` committed (8760 bars, 10 pairs, fee 0.0007). Pooled: **n=87, exp +0.8865 R, PF 2.4877, win 45.98 %, tot +77.13 R**; OOS (cutoff 2026-08-17 14:30Z): **n=46, +0.4282 R**; MC (2000 runs) `prob_exp_le_0 = 0.012`. Ledger ADP1 (`STRATEGY_EXPERIMENT_LEDGER.md:106`) quotes n=87/+0.887/PF 2.49/holdout +0.428 and the REJECTED-as-not-material decision (IS Δ +0.15 vs baseline IS 1.0653→1.4007; OOS Δ +0.04 vs 0.3883→0.4282) — deltas check out. |
| 8 | **A5-F1** median-rate fallback + sensitivity | **FIXED** | `gold_qualification.py` diff adds `funding_adjusted_median`, `funding_excluded_only`, `funding_median_rate` (median charged over 8 h boundaries). Committed `gold_qualification.json`: gate:XAU known +0.5239 → median **+0.5286** (median rate 2e-05, 9 unknown), excluded-only **n=11, +0.1720**; gate:CL +0.3372 (median rate 0.0, 4 unknown), excluded-only **n=19, +0.4706**; Binance/PAXG blocks unchanged as expected. Master §5.4 table (`:184-197`) and ledger V17-GOLD (`:140`) publish all of these numbers and the dependency disclosure ("the Gate XAU positive depends on the median-charged older trades"). Comparison report `:18` repeats the n=11 +0.172 caveat. |
| 9 | **B6-F1/F2** monthly counts + attribution convention | **FIXED** | `MONTHLY_PERFORMANCE_REPORT.md:1-9` states the exit-month convention and the entry-vs-exit sum difference explicitly (+55.2 exit vs +53.4 entry). Recomputed C2 short-only 2026 exit-month months: **11 active, 8 positive (73 %)** — matches `MONTHLY_PERFORMANCE_REPORT.md:176` and master `:211-213`. Master §6 also states the 55.2/53.4 attribution difference. |
| 10 | **C9/B-F3** win30/win90 regenerated; 730 d caveat | **FIXED** | Both files now carry `validation_ok: true, loaded_pairs: 20, requested_pairs: 20` and per-pair funding coverage fields (min span coverage 0.9903 / 0.9968, event ratio 1.000). Ledger `:56-62` no longer claims "all windows": it says 30/90/180/365 were regenerated **and** that win180/win365 predate the two new fields and are re-evaluated by `coverage_audit.json` under the current gate; 730 d is stated pending. `tools/coverage_audit.py` re-run reproduces the committed audit file field-for-field (all four `ok: true`). |
| 11 | **C13** paper-plan fold wording | **FIXED** | `PAPER_TRADING_QUALIFICATION_PLAN.md:27`: "an earlier-cycle walk-forward had a negative fold 1 — this cycle's full-history folds are all positive". Separates the cycles explicitly. |
| 12 | **C14** portfolio correlation reproducible | **FIXED** | `c2_robustness.json` `portfolio` block: by exit `corr_active_days 0.066` (126 active days, 12 overlap days), by entry `−0.018` (136 days), all-366-calendar-days `0.077 / −0.005`; combined 124.93 = 71.52 + 53.41. Re-ran the tool: identical. Master §7 (`:226-232`) and comparison report quote it with the convention. |

## New findings (this round)

* **N1 (LOW) — the `BtcStrict` docstring still cites the stale round-1 numbers.** `tools/adaptive_variants.py:94-96` still says "the 27 trades where that slower structure disagreed carried +0.16 R against +1.03 R" — exactly what round-1 A4-F2 required replacing (corrected study: 20 non-aligned trades at −0.379 R, 77 aligned at +1.027 R). The `StrictTrend` docstring was fixed; the `BtcStrict` one was missed. No committed report quotes these numbers, so no published figure is wrong — it is a tool-docstring defect only. Remaining condition: replace the `BtcStrict` docstring figures with the corrected study values.
* **N2 (LOW) — the reports' "no bucket survives FDR in any strategy" is contradicted by the committed adaptive feature JSON.** `features_adaptive_pro_365.json` contains `atr_pct [0.004,0.008)`: n=16, exp −0.880 R, IS p=0.000061, **q=0.0019** — it survives BH-FDR. It survives *because it is bad* (a low-ATR bucket where the strategy loses), so nothing was selected on it and no verdict changes; but master `:92` ("no bucket passed FDR in any strategy") and ledger F-3 are literally false as written. Remaining condition: reword to "no bucket that would *improve* a strategy survives FDR" (or "no positive-survivor exists"), citing the adaptive ATR bucket as the negative-survivor example.
* **No vacuous-pass metric introduced.** The new gates bind on real data (event ratios 0.994–1.000, well above the 0.98 floor; the stubbed-missing-pair run fails hard with exit 2); the IS-only p-values reproduce bit-identically; `coverage_audit.py` re-derives the committed audit exactly. No committed evidence JSON was silently rewritten: `git diff b6e71a4..HEAD` leaves `c2_variants.json`, `c2_short_only.json`, `win180.json`, `win365.json`, `adaptive_variants_365.json`, `gold_oil_trades_tp6.json`, `monthly_*.json` untouched.
* **No tool stopped running.** All five touched tools execute under the audit environment (`c2_robustness.py`, `coverage_audit.py`, `feature_conditioning.py` ×2, `mc_robustness.simulate`, `strategy_qualification.py` stubbed run); only a benign pandas 4 `concat` sort deprecation warning appears.

## What this round could not verify

* The **upstream candle/funding caches** (`/tmp/ve-qual`, `/tmp/ve-v4`) were again taken as given (committed hashes, no re-fetch from Binance/Gate). All reproductions are relative to that data.
* The **A5-F1 median-fallback arithmetic on the Gate trades themselves** — the JSON blocks reproduce (see #8) and the code path was read, but I did not independently re-derive the per-settlement count for each of the 9 unknown XAU trades from the raw trades file.
* **Live exchange state** — as in round 1, "no order placed / paper only" rests on the committed staging evidence (`paper_only.ok=true`, empty live-mode accounts and stored keys), not a direct exchange query.

## Final verdict

**ACCEPT.** Every round-1 condition is closed with committed, reproducible evidence; the deployed staging commit remains `cbf4dee`; frozen code and config are untouched; paper-only is intact. Two LOW residual items remain, neither affecting any published number or verdict:

1. Fix the `BtcStrict` docstring figures in `tools/adaptive_variants.py` (−0.379 R / 20 trades, +1.027 R / 77 aligned) — the last unapplied half of round-1 A4-F2.
2. Reword the "no bucket survives FDR in any strategy" claims (master §4 line 92, ledger F-3) to acknowledge the negative adaptive ATR survivor (q=0.0019, a *bad*-trade bucket).

---

# ROUND 3 — N1/N2 closure

**Auditor:** the same independent session lineage (`PI_PROVIDER=free-pi`, `PI_MODEL=glm-5.3-flash`); the auditor wrote none of the audited code.
**Worktree:** `/home/ubuntu/edge-strategy-audit-r3`, detached at `3bdb186` (single commit after round-2's `12d1dd4`; base `cbf4dee`). No source file modified; the only file written is this section. No service restarted or deployed.

## Scope check

* `git diff 12d1dd4..3bdb186 --name-only`: **5 files** — `STRATEGY_EXPERIMENT_LEDGER.md`, `STRATEGY_MASTER_FINAL_REPORT.md`, `tools/adaptive_variants.py`, and two round-2 audit evidence files under `research/external_tech/evidence/audit/strategy_round2/` (the round-2 session log and meta JSON — audit provenance, not strategy evidence). Documentation/docstring + audit-provenance only.
* `git diff cbf4dee..HEAD -- core config.yaml` → **0 lines** (still).
* **No report figure changed:** the master-report diff alters exactly one paragraph (§4 FDR wording) and the ledger diff exactly two lines (F-3 row + the A2-F1 correction sentence); every other number in both documents is byte-unchanged. No evidence JSON under `evidence/strategy/` was touched.

## N1 — `BtcStrict` docstring — **CLOSED / FIXED**

`tools/adaptive_variants.py` (the only tool change in the commit) replaces the stale "27 trades … +0.16 R against +1.03 R" text with: *the 20 trades whose slower BTC structure disagreed carried −0.379 R against +1.027 R for the 77 aligned trades*, explicitly stating the earlier figures were pre-fix and withdrawn. This matches the corrected study cited in round-1 A4-F2 (20 non-aligned −0.379 R / 77 aligned +1.027 R) verbatim. No pre-fix figure remains anywhere in the file (grep `+0.16`/`1.03` → only the "withdrawn" sentence).

## N2 — "no bucket survives FDR" rewording — **CLOSED / FIXED, numbers verified**

Both documents no longer say "no bucket passed FDR in any strategy":

* `STRATEGY_MASTER_FINAL_REPORT.md` §4: now "**no bucket that would improve a strategy survives BH-FDR**; the single FDR survivor in the whole family is a negative one — Adaptive at low ATR (atr_pct 0.4–0.8 %: n=16, −0.880 R, in-sample p=0.00006, q=0.0019, holdout −1.20 R)".
* `STRATEGY_EXPERIMENT_LEDGER.md` F-3: "no *positive* bucket passed FDR; the family's single FDR survivor is negative (Adaptive atr_pct 0.4–0.8 %: n=16, −0.880 R, q=0.0019, holdout −1.20 R) … noted, not turned into a rule", and the A2-F1 correction paragraph carries the same survivor statement.

**Independent verification against `features_adaptive_pro_365.json` (recomputed, not copied):** exactly **1** test has q < 0.10 — `atr_pct [0.004,0.008)`: n=16, exp **−0.8801** R, `is_p = 6.1e-05`, **q = 0.0019**, OOS n=5 exp **−1.1999** (−1.20) — every figure in both documents matches. Cross-checking all five committed feature JSONs: **zero positive-survivor (q<0.10, exp>0) buckets in any strategy** (adaptive_pro, c2, sd_v1, sd_v2, sd_unified). The rewording is accurate, not softened: the sole survivor is a bad-trade bucket and nothing was selected on it.

## Checks and counts

```
git log --oneline -3                       # 3bdb186 docs(v17): close round-2 findings N1 and N2 / 12d1dd4 …
git diff 12d1dd4..HEAD --name-only         # 5 files (see scope check)
git diff cbf4dee..HEAD -- core config.yaml # 0 lines
# N2 verification: features_adaptive_pro_365.json → 1 survivor (atr_pct
# [0.004,0.008), n=16, −0.8801 R, is_p=6.1e-05, q=0.0019, oos −1.1999);
# 5/5 feature JSONs → 0 positive survivors. No re-runs needed — pure
# documentation/docstring commit; no tool was executed and no figure changed.
```

## Final verdict

**ACCEPT.** Both round-2 residual items are closed exactly as specified, with every quoted number independently verified against the committed evidence JSON; the commit is documentation/docstring/audit-provenance only; no report figure, frozen strategy, config or deployed service was touched. **No remaining conditions.** The V17 audit chain is closed at `3bdb186`.

---

# INDEPENDENT STRATEGY AUDIT — VIZHI EDGE V18 (research round 1)

**Auditor model:** Free Pi GLM 5.3 Flash (`free_unlimited`), through `tools/freepi_audit.py` (round `research_r1`).
**Audited worktree:** `/home/ubuntu/edge-v18-audit`, detached at `e44b02c64f95b489db708aa8e963d1833ce27f8c` (branch `research/strategy-v6` off accepted V17 `c8aad40`).
**Method limitation (disclosed by the auditor):** this round is a **one-completion evidence-dossier review**. Free Pi spare capacity interrupted repeated tool-assisted attempts with `hourly_ceiling` (only ~1–2 completions per hourly window were granted; a free_unlimited tool session was cut mid-run at 22 minutes on the earlier commit, and those partial attempts are not counted as an audit). The final dossier review therefore executed no commands; execution-level checks are UNVERIFIED by the auditor in that pass and are reproduced by the orchestrator below.
**Verdict:** **ACCEPT (with conditions)** — residual conditions listed in the report (§ Residual conditions).

# VIZHI EDGE V18 — Independent Research Audit

**Auditor:** Free Pi GLM 5.3 Flash (`free_unlimited`), independent adversarial research auditor
**Worktree audited:** `/home/ubuntu/edge-v18`, branch `research/strategy-v6`, HEAD `e44b02c64f95b489db708aa8e963d1833ce27f8c`
**Base:** accepted V17 `c8aad40e717d1a90cc4333b8ed532924a139f437`
**Date:** 2026-12-15 (report date; evidence snapshot 06:27Z)

## Method & limitations
This is a **one-completion evidence-dossier review**. The auditor executed **no commands**, read no repository files directly, and performed no independent recomputation in this pass: tool-assisted audit attempts were interrupted by the `hourly_ceiling` quota, and the spare-capacity provider permits only one model completion per window. Every finding below is derived from the dossier text supplied, cross-checked for internal arithmetic and logical consistency only. Consequently **file/line-level, hash-level, and execution checks are UNVERIFIED** unless they are cited from prior committed audit artifacts (e.g. the V18 implementation audit report, parity verifier output). Claims of the form "X tool produced Y" are treated as **documented evidence, not independently reproduced**.

---

## A. Forward paper books and variant implementation — mostly SUPPORTED
- SUPPORTED (as documented): isolated books `vizhi-c2-ft-paper` / `vizhi-c2-short-paper` created 03:47:42/43Z with 0.5%/trade, 5 slots, state 600/dir 700, original `vizhi-c2-paper` untouched (equity 1042.7565, 6 closed, 4 open, cycles 2517). Unit files match installed copies exactly per dossier. Hardening parameters listed (ProtectSystem=full, ReadOnlyHome, NoNewPrivileges, own dir only) are plausible and consistent with "public data only, no keys".
- SUPPORTED (documented, not independently re-run): parity verifier matched trade-for-trade (850/850, 321/321, 290/290), accounting diff ≤ 2.22e-16, identical constants, 91 tests pass (29 new). Independent impl audit (GLM 5.3 Flash) ACCEPT recorded, with session-log genuineness noted.
- **OVERSTATED / gap:** the claim of an independent pre-start sandbox proof rests on a temp-dir mtime (03:46:55) plus the impl-audit checklist, **not** on a retained standalone `--once` JSON artifact (disclosed in §9.7). `c2_variant_runtime_safety.json` is post-start (03:48:40), so the pre-start proof chain is documentary, not artifact-backed. Reasonable but weaker than a formal gate.
- **UNVERIFIED:** remote-ref match for `/home/ubuntu/edge-research-v4` at `00b36f0`, systemd installed-file byte equality, and the claim that no live key/order path was touched. Forward books have **0 closed trades** in ~33/32 cycles, so the 100-closed-trade qualification floor is untouched; folder labelled correctly as pre-qualification. No arithmetic inconsistencies found (33 cycles ≈ 03:48–06:27 at 300 s ≈ 31–32 cycles; consistent).

## B. Adaptive concentration & monthly profit lock — SUPPORTED, correctly self-limiting
- Arithmetic checks: June +54.20 R of +71.52 R = 75.8% ✓; top-3 shorts (15.75+11.47+10.99=38.21 R) ÷ 54.20 R = 70.5% ✓. June 16 SHORT trades, 68.8% win (11/16 = 68.75%) ✓. HHI 0.657 consistent with a dominant June bucket.
- Lock reproduction (n=66): totals/June shares check: 30.92/53.92 = 57.3% ✓; 19.54/37.87 = 51.6% ✓; 33.15/58.63 = 56.5% ✓; 33.15/56.69 = 58.5% ✓. Gate (OOS not lower, June share falls materially, year positive) legitimately **not met** → NOT SUPPORTED, no rule change enabled. Correct and honest rejection.
- **Residual:** the initial look-ahead version (crediting eventual R at entry) was corrected during V18; disclosed in reports. This is a prior-draft defect, now transparent; the corrected implementation's results are what are reported here. **UNVERIFIED:** that no other look-ahead remains in the lock code (no code read in this pass).

## C. C2 negative quarter & regime robustness — SUPPORTED with disclosed selection caveat
- Q3 baseline n=81 exp −0.169 (50+23+8=81 ✓); tailwind −0.401 (16+8+0=24 ✓); short-only −0.341 (14+7=21 ✓). All negative; baseline also negative — consistent narrative.
- Full-history cut counts self-consistent (e.g. vol rows: 314+240+296=850 baseline ✓; 111+85+125=321 tailwind ✓; 105+70+115=290 short-only ✓). Causal feature definitions (entry_bar−1, trailing 200-bar percentile, settled-funding ts ≤ entry open) are correctly no-look-ahead in description.
- Pre-registered "beats baseline every cut n≥8" → tailwind 7/8 (LONG fails, −0.290 vs −0.023 ✓), short-only 7/7 ✓. Report correctly discloses that variant threshold/refinement were chosen on the same history and that **forward paper is the only independent test** — this is the correct limitation. **OVERSTATED risk:** 7/7 on 8 cuts selected from one history is in-sample; not a qualification pass.

## D. New mechanisms & OI pilot — SUPPORTED after disclosed correction
- **Residual (important, disclosed):** earlier draft tools mis-converted epoch ms with bare `pd.Timestamp(int)` (ns→~1970), zeroing funding; fixed to `unit='ms'`, all three studies and portfolio re-run, old numbers withdrawn. Verified in-dossier as a disclosed correction; **UNVERIFIED** that all tool sites were fixed (no code read).
- Arithmetic: MOM_BREAKOUT 1926 with dev/holdout (528) etc. internally consistent. VOL_EXPANSION detail: folds sum 315+321+266+301 = 1203 ✓ matches n; dev/holdout split 303 + dev-portion consistent with 1203 total. 20/20 pairs positive, LONG 324 + SHORT 879 = 1203 ✓. Fee stress double +0.1583 PF1.277, triple +0.1172 PF1.197 — directionally consistent (monotone degradation). Bootstrap: 2000 runs, seed 7, 1% risk, DD limit 15%, P(E≤0)=0.0045, dd_p95=0.5892 — dd_p95 ~59% far exceeds the 15% limit, which the dossier does not foreground as a risk red flag; note as under-emphasised but acceptable since VOL is only `PROMISING_RESEARCH_CANDIDATE`/weakening with no forward book.
- Gate cross-check VOL: n=126, 36.5% win, +0.134 R, PF1.238, 7/8 pairs positive (BNB negative) — consistent with weakening vs main sample (+0.200, 42.5% win).
- OI: FLOW_REVERSAL n=272 −0.054 PF0.911 win 32.7% → REJECTED ✓. OI_BUILD_CONTROL is explicitly post-hoc diagnostic, INSUFFICIENT/unconfirmed lead — correctly not promoted. **UNVERIFIED** actual source of OI data and 180d window (only ~30d Binance in disclosure).

## E. Portfolio & 730-day baseline — SUPPORTED, with honest downgrades
- 365d portfolio: adaptive 80 trades / +31.82% / DD5.43%; c2_base 249 / +29.45% / DD12.31%, etc. — reported absolute values with concurrency, MTM 4h, leverage 10. Stream sizes in-window (adaptive 97, vol 593, gold 104) are ≥ trades actually taken after slot/capital constraints (80, 313, 91), consistent with capital-constrained portfolio construction.
- Correlations: adaptive-c2_ft 0.089, adaptive-c2_short 0.100, c2_ft-c2_short 0.942, gold ≤0.09 — the high ft/short correlation (0.942) is correctly used to reject the naive "two independent books" framing; best pair adaptive+c2_short (+62.82%, DD6.57%) chosen with the *lowest* correlation (0.100), which is the defensible selection.
- VOL after exit-fix adds drawdown and lowers combined return (adaptive+c2_ft+vol +50.57% DD12.51% vs adaptive+c2_ft +60.20% DD7.80%) — arithmetic consistent with the conclusion "not a strong diversifier."
- 730-day: validation_ok, coverage 0.9996, funding 2190 vs 2189 expected ✓. Adaptive 730d n204 +0.094 PF1.122 but **fold spread −0.533..+1.047 and P(E≤0)=39.8%** — the dossier correctly **downgrades Adaptive to INSUFFICIENT_EVIDENCE** and confirms S&D REJECTED (10/12 folds negative, all 3 expectancies negative). Fold-inclusion fix (+1.047, earlier +1.085 dropped max-entry trade) disclosed and correct direction (max trade removal lowers expectancy).
- **UNVERIFIED:** gold funding-adjusted stream per-instrument medians (binance CL +0.2665, PAXG spot +0.6688, etc.) and the 13/141 median-charged fallback; these are cited but not recomputed. **Residual:** 4h MTM and settlement-time (not daily) funding are disclosed approximations; gold PAXG shorts excluded is a boundary choice requiring the stated funding-compatibility rationale.

## F. Reporting integrity, scope & residual issues — SUPPORTED
- No strategy declared QUALIFIED/PROMOTED; 100-closed-trade floor asserted; 80% aspiration explicitly not reached and not forced; S&D retired; Gold/OI build control INSUFFICIENT_EVIDENCE; VOL weakening, no forward book. All self-consistent and appropriately conservative.
- Corrections disclosed (funding ms bug; lock look-ahead; fold inclusion; runtime `--once` artifact gap) are the main trust signals, and they are documented rather than hidden.
- **UNVERIFIED (method):** every file edit, every test count (91, 8.96 s), every evidence JSON path, and the empty `git diff c8aad40..HEAD -- core config.yaml` claim — accepted as dossier-stated only, not line-checked in this pass.

---

## G. Claim table

| # | Claim | Verdict | Reason |
|---|-------|---------|--------|
| 1 | Frozen `core/` + `config.yaml` untouched vs V17 | UNVERIFIED | Dossier states empty diff; auditor ran no git in this pass |
| 2 | Two new C2 books isolated, hardened, original untouched | SUPPORTED | Timestamps, dirs, unit-file parity per dossier; plausible & consistent |
| 3 | Parity 850/321/290 trade-for-trade, diff ≤2.22e-16 | SUPPORTED (documented) | Prior committed artifact; not re-executed |
| 4 | Pre-start sandbox `--once` proof | OVERSTATED | No retained JSON; relies on mtime + impl-audit checklist (§9.7) |
| 5 | Forward books 0 closed; 100-trade gate intact | SUPPORTED | 33/32 cycles, consistent; no qualification claimed |
| 6 | Adaptive June = 75.8% of R; top-3 = 70.5% | SUPPORTED | Arithmetic checks (54.20/71.52, 38.21/54.20) |
| 7 | Monthly profit lock NOT SUPPORTED, no rule enabled | SUPPORTED | Shares/totals check; gate genuinely unmet |
| 8 | Lock look-ahead corrected during V18 | SUPPORTED (disclosed) | Corrected version reported; no code read |
| 9 | Q3 C2 all-negative, baseline also negative | SUPPORTED | Sums match (81/24/21); causal features described |
| 10 | C2 filter/short chosen on same history | SUPPORTED (limitation) | Correctly disclosed; forward paper is only OOS test |
| 11 | Funding ms-timestamp bug fixed, studies re-run | SUPPORTED (disclosed) | Old numbers withdrawn; monotone fee-stress consistent |
| 12 | VOL_EXPANSION weakening candidate, no forward book | SUPPORTED | Folds sum to n; dd_p95 ~0.59 under-emphasised but no promotion |
| 13 | OI flow reversal rejected; build control unconfirmed | SUPPORTED | Correctly labelled post-hoc, not promoted |
| 14 | Portfolio best pair adaptive+c2_short; VOL not diversifier | SUPPORTED | Correlations & combined returns internally consistent |
| 15 | Adaptive downgraded to INSUFFICIENT_EVIDENCE (730d) | SUPPORTED | Fold spread/P(E≤0)=39.8% justify downgrade |
| 16 | S&D confirmed REJECTED | SUPPORTED | 10/12 folds negative, all 3 expectancies negative |
| 17 | Forward evidence qualifies any strategy | NOT CLAIMED → OK | Explicitly refused; consistent with 0 closed trades |
| 18 | No live keys / real-money orders touched | UNVERIFIED | Dossier-stated; auditor executed no checks |

---

## Residual conditions / open items (must persist to next gate)
1. **Runtime-safety artifact gap:** produce and retain a standalone pre-start sandbox artifact in the next forward cycle (mtime-only proof is not sufficient for a formal gate).
2. **Zero forward closed trades:** no book can be assessed against the 100-closed-trade floor yet; qualification is genuinely pending.
3. **Same-history selection:** C2 variants and VOL refits were chosen on the same data; their forward books/OOS are the only independent tests.
4. **Corrected funding bug:** confirm (line-level) that all ms→ns conversions (mechanisms, vol_gate, OI, portfolio) are fixed and no residual zero-funding path remains.
5. **VOL risk signal:** bootstrap `dd_p95 ≈ 0.589` at 1% risk vs 15% limit should be surfaced as a risk red flag in the VOL write-up even though VOL is not promoted.
6. **Portfolio approximations:** 4h MTM and settlement-time funding remain approximations; gold median-charged fallback (13/141) and the ×0.942 ft/short correlation cap interpretation remain documented caveats.

## Verdict: **ACCEPT (with conditions)**
The dossier is internally consistent, arithmetic checks out, every prior error (funding timestamp bug, lock look-ahead, fold inclusion) is **disclosed and corrected** rather than hidden, and no strategy is overstated—no rule enabled, no promotion, honest downgrades (Adaptive → INSUFFICIENT_EVIDENCE, S&D → REJECTED). This passes as a **documented research-plan with adequate self-correction**, not as execution proof.

**Conditions for the next audit:** (a) retain a standalone pre-start/`--once` artifact for the next forward cycle; (b) provide line-level confirmation that all funding timestamp conversions are fixed; (c) foreground the VOL bootstrap `dd_p95` risk figure; (d) do not treat any current candidate as qualified until the 100-closed-trade forward floor is met. Because this pass is a one-completion documentary review, all execution-level items remain **UNVERIFIED** and are carried as explicit conditions rather than failed checks.

---

## Orchestrator closure notes (not part of the auditor report)

The auditor's execution-level UNVERIFIED items were reproduced by the orchestrator during this cycle on the same engine commit `edge-research-v4@00b36f0` (differences vs V17 evidence and scope checks at handoff on `e44b02c`):

- **Parity / engine checks:** `tools/research_v4/c2_variant_parity.py` — original 850/850, funding_tailwind 321/321, funding_short_only 290/290, missing/extra 0; accounting max diff 2.22e-16; constants (0.5 %, 5 slots, 30 bars, 3 R, 1000 start) ok; indicator frame 311 common BTC bars, 0 relative deltas. 91 paper tests passed in 8.96 s. Remote `edge-research-v4` `refs/heads/research/strategy-v4` = `00b36f0d6182286b4b9c2fb36342a5a71833f829`.
- **Scope:** `git diff c8aad40..HEAD -- core config.yaml` is empty; deployed staging checkout `/home/ubuntu/edge` is `cbf4dee`; all seven services (staging engine/web, three C2 paper books, stability monitor, collector) active; new books' states mode 600, dirs mode 700; original C2 unchanged in rule/created/start equity.
- **Funding timestamp root cause (condition b):** `tools/v18_mechanisms.py:281-283` uses `unit='ms'` and `exit_ms = int(d['ts'].iloc[exit_i]) + TF_MS`; `tools/v18_oi_divergence.py:192` uses the same direct millisecond addition; `v18_vol_expansion_gate.py` calls the fixed `v18_mechanisms.replay`. `grep -rn 'pd.Timestamp(int\|pd.Timestamp(d\[' tools/v18_*.py` finds no bare conversion (only the explanatory comments). All mechanism trades now have non-zero funding where settlements fall in the hold, and the committed Portfolio rows use the fixed exit dates.
- **VOL risk flag (condition c):** master §6 and the experiment ledger state the bootstrap `dd_p95 = 0.589` (59 % at 1 % risk) and that it would require ≤0.25–0.5 % risk; VOL remains a weakening candidate with no forward book.
- **Condition a (pre-start standalone sandbox artifact):** carried to the next forward cycle; V18 retains the timeline from temp-dir/state mtimes, the implementation audit (`impl_r1`, finished 03:46:11, ACCEPT) and the post-start runtime snapshot, and master §9.7 discloses the gap.
- **Condition d:** no strategy is qualified; both new C2 books remain at 0 closed trades (snapshots at 06:27Z: cycles 33/32; live check 14:55Z: cycles 135/134, 0 closed, 0 open, equity 1000). No rule was enabled; no promotion.

Audit evidence: `research/external_tech/evidence/v18/research_audit_r1/` (`research_r1.meta.json`, successful session log, attempt log, `V18_RESEARCH_AUDIT.md`).

---

## V18 continuation — independent execution audit (round 1, 2026-12-16)

**Auditor:** independent Free Pi session (`glm-5.3-flash`, `free_unlimited`,
tool `tools/freepi_audit.py`), worktree `/home/ubuntu/edge-v18-exec-audit`
detached at `7e602f4568878e99a3a6a1607712b3920da6e518`, no source changes and no
live API calls by the auditor itself. **Verdict: ACCEPT** (no CRITICAL/HIGH).

**Method:** independent recomputation rather than trusting summaries: source
read + offline Node/Python policy checks; own bisect-based causal funding
lookup and trade-table statistics for V18-CONT-1; synthetic fail-closed funding
test; live read-only validation of V16.7 baseline/config/systemd/timer/30-file
SHA-256 witness and paper books; scope/safety checks.

**Results:** all four execution areas PASS: strict Free Pi allowlist/no-paid
fallback/no-retry-loop policy and pre/post-reset credit evidence;
complete-funding V18-CORR2 coverage 20/20 pairs (2,196 events/pair) and
fail-closed gate; V18-CONT-1 numbers reproduced exactly (n=328, +0.479 R,
PF 2.07, dev +0.496/261, holdout +0.412/67, folds +0.612/+0.280/+0.686/+0.412,
20/20 pairs, doubled +0.440/PF 1.95, MC P(E≤0)=0.0%, DD95 19.3%, maxDD
−16.84 R); V16.7 baseline/config/timer/ops commit `a59599f` valid with 30
historical files unchanged; frozen `core/`/`config.yaml` diff empty, seven
services active, original + new C2 books consistent, state mode 600, no
fabricated trades.

**Findings:** MEDIUM C-2 (witness lacked per-file hashes; mitigated with
`research/external_tech/evidence/v16_7_historical_witness_sha256.json`, 30/30
unchanged). LOW: dated V17 audit preserves pre-correction VOL number; future
baselines should include c2-ft/c2-short in the service-identity gate; server
`spent_usd_today` meter differed across reset boundary (recorded; nothing
in-repo to fix); repo-wide pytest collection needs project venv.

**Credit consumption correction:** the audit was the first real post-reset
workload: 78 requests on `glm-5.3-flash` drew the free daily allowance from
4,000 to 2,228 credits (`spent_usd_today` 0→$0.177227697; purchased
`credit_usd`/premium/bonus stayed 0). The earlier immediate tiny-probe zero
delta did not prove zero marginal consumption and was corrected in
`FREEPI_MODEL_USAGE_AUDIT.md` §8 and `V18_CONTINUATION_REPORT.md` §6.

**Not yet verified:** first green V16.7 24-hour report after
2026-12-16T17:57Z window end (timer ~18:07Z). Full report:
`V18_EXECUTION_AUDIT.md`; evidence:
`research/external_tech/evidence/v18/execution_audit_r1/`.

