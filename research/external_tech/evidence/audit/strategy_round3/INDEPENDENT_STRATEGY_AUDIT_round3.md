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
