# P23-REGIME Evidence-Backed Correction Plan (NOT IMPLEMENTED — owner approval required)

Generated: 2026-12-21 (UTC). **Status: recommendations only.** No strategy
rule, freeze exception, risk limit, `config.yaml`, paper state, service,
production deployment or live/real-money trading is changed. All binding
rejections (V21-T1..T4, V19-IMP-1..3, V20-C2-E4, DERISK, CORR-0.8, XASSET,
M1–M3/H4–H5, H6/H7, SD-V1/V2/U/RJ, etc.) remain closed. Any future correction
requires separate owner approval, a committed pre-registration (trial ID,
data manifest, fixed gates, multiple-testing correction) and fresh
out-of-sample/forward validation.

## 1. What the evidence supports (and does not support)

**Supported correction directions (hypotheses to test, not adopted rules):**

1. **C2/VOL directional asymmetry / regime exposure (T1, T2).** The frozen
   funding-tailwind gate is strongly short-selective (C2 gate-pass 88.1%
   SHORT; VOL gate-pass 92.8% SHORT) and short-side profitability is
   regime-concentrated: C2 funding bull −0.052R and reversal_up −0.172R vs
   range +0.194R/reversal_down +0.243R; VOL bull −0.016R vs bear +0.335R/
   range +0.273R, low-vol +0.574R vs high 0.164R. The 37-trade forward book
   is 37/37 SHORT and lost −0.541R/trade during a rally (28/37 stop-outs,
   PF 0.303). Mechanism is rule/funding/gate direction plus market regime,
   not execution/parity (exact parity passes; forward 1m replay 0
   gap-through-stop).
2. **Giveback / exit management (T3).** 26.6–38.1% of primary historical
   trades reached ≥0.5R and closed ≤0 (10.2–21.1% reached ≥1R then ≤0);
   forward 43.2% reached ≥0.5R then lost; median giveback 1.2–1.4R and
   forward 1.45R; TP exit share only 16.7–18.4% for C2/VOL and 0/37 forward.
   This is a real path-quality observation, but MFE is retrospective and
   tighter targets/trailing may hurt trend-following winners (R56/R57/R62/R63).
3. **Adaptive regime/vol context (T4).** Committed 318-trade stream:
   high BTC ATR-vol +0.430R vs low −0.624R (primary BH p_adj=0.022), overall
   CI −0.209..0.414, long −0.061R vs short +0.203R; cost stress 3× −0.010R.
   High-vol association is statistically noted but sample/CI/thin-cost make
   any filter unverified.
4. **Gold/Oil and legacy S&D (T5/T6).** Gold/Oil actual 81 trades +0.319R
   (CI −0.038..0.688; pair-trend bear +0.402R, bull +0.536R, range −0.452R
   n=13; PAXG only supplementary) → continue paper, no correction yet.
   Legacy S&D remains negative (V1 −0.193R n=329; V2 −0.103R n=143; unified
   −0.066R n=144) → keep REJECTED, do not revive.
5. **Evidence/monitoring hygiene (T0).** Correct the V22 descriptive
   lookahead alignment and use P23 causal labels; keep per-trade MFE/MAE/
   giveback/regime monitoring; no strategy behavior change.

**Not supported by this evidence:** changing frozen strategy parameters now;
assuming a regime filter will pass out-of-sample; assuming longer/shorter
targets/trailing will improve net expectancy; raising risk, leverage or
capital; live promotion of any book; declaring decay from n=37; reviving
rejected mechanisms (breadth/correlation/funding thresholds/S&D/momentum).

## 2. Correction options — expected benefit, risk, validation

| ID | Candidate correction (research hypothesis only, NOT implemented) | Evidence basis | Expected benefit (if it holds OOS) | Risks / failure modes | Required validation before owner approval |
|---|---|---|---|---|---|
| **T0** | Evidence/monitoring correction: fix V22 descriptive lookahead context; adopt P23 causal monitoring tables (side/regime exposure, MFE/MAE/giveback, funding/interval validation). No strategy rule change. | Confirmed V22 `btc_context` bar-time inclusion defect and P23 causal outputs; all P23 trade files/parity/data checks. | Reliable monitoring; prevents false regime conclusions; earlier detection of short/crowding concentration. | Low; process/tooling only; must not become an after-the-fact filter. | Read-only tests; audit; no strategy/config/risk change; owner acceptance of corrected evidence. |
| **T1** | C2/VOL side/regime guard candidate: e.g., a fixed causal `btc_trend`/`btc_reversal` condition restricting entries in adverse side/regime (no parameter sweep; exact fixed rule). | Primary BH associations: C2 funding btc_trend (adj 0.089), btc_reversal (0.0496); VOL btc_trend (0.0496), btc_vol (0.0304); forward all-short rally loss; external R33/R35/R44/R58. | Reduce exposure to historically negative bull/reversal_up buckets and correlated all-short drawdowns; potentially higher PF/lower drawdown. | In-sample data already used in V18–V21; V21 breadth filters rejected at dev; overfit/selection risk; lower trade count; missed recoveries; regime definitions change over time; funding/carry selection confounded. | New pre-registration + trial ID; fresh unseen/forward window never used for this rule; fixed one or few pre-registered variants; no grid/search; long+short metrics; costs/funding; chronological halves/years/regimes; DSR/PBO/BH-FDR; portfolio bootstrap P(DD≥limit) + MTM; 2×/3× cost; parity/causality/truncation tests; pass all gates before paper-only trial. |
| **T2** | C2/VOL funding-gate/selection rework (e.g., separate carry from direction; require side alignment with causal trend; cap short concentration). Prior V19-IMP/ V20-E4/V21 rejected; only a genuinely new pre-registered rule allowed. | Gate-pass 88–93% short; short regime dependence; external funding/carry crowding R42–R45/R61; only 57.8% raw C2 short vs 88.1% gate short. | Retain carry while reducing unintended directional concentration; fewer one-sided reversal losses. | Re-tunes rejected thresholds (not allowed without new mechanism); carry may be priced/compress (R60); fees/funding; selection overfitting; may remove historical short edge. | Same fresh-OOS gates as T1; explicitly justify new mechanism (not threshold tweak); preserve all binding rejections; code/config frozen until approval; separate data manifest. |
| **T3** | Exit-policy candidate for C2/VOL (and separately Adaptive): fixed alternative exit rule (e.g., one pre-registered trailing/breakeven/partial-TP or target/time-cap change) evaluated against frozen baseline; no post-hoc optimization. | Giveback/exit quality table (winners median giveback 0.36–0.71R; losers 1.40–1.63R; forward 43% reach ≥0.5R then lose; TP share 17–18%); external stop/exit evidence R41/R49–R51/R62/R63 mixed. | Capture more open profit / reduce giveback after MFE; potentially higher expectancy/PF/lower DD. | MFE retrospective; winners need room; trend-following positive skew/optimal capture unknown; overfit to same data; fees/funding; partial fills/gap risk; worse PF. | Pre-register exact exit rule(s) and gates before run; test on fresh unseen/forward data and walk-forward/purged CV with embargo; matched risk + portfolio bootstrap/MTM; 2×/3× costs; both halves/regimes/sides; no parameter sweep; stop/reject if any gate fails; do not change frozen rules before approval. |
| **T4** | Adaptive volatility/regime context candidate: fixed causal vol-conditioned exposure or side/size rule; preserve disabled reversal modes and current frozen rules. | Adaptive committed high-vol +0.430R vs low −0.624R (BH adj 0.022); overall CI includes 0; 2023/2025 negative; prior V4/V18 regime research descriptive only. | Avoid low-vol/range losses; align with high-vol edge. | Small n (318; low-vol n=45), CI wide, long/short gap; previous adaptive variants rejected/paper-only; overfit; changes to frozen adaptive require owner approval and fresh data. | New pre-registration with fixed rule and unseen/forward data; preserve freezing; no re-run of rejected families; DSR/PBO/BH; costs/funding; MTM/bootstrap; paper-only gate first. |
| **T5** | Gold/Oil: no rule correction now; continue paper forward; collect actual-instrument forward record and rollover/session data. | 81 actual trades +0.319R CI −0.038..0.688; only 2026; PAXG supplementary n=47 not substitutable; external donchian/trend evidence positive but cross-asset/short samples. | Accumulate forward evidence; clarify rollover/session risk. | Small sample/unstable; contract rollover; proxy misuse if PAXG merged; paper-only; no live promotion. | Continue paper monitoring; require adequate actual-instrument forward sample and rollover/session validation before any future trial; no proxy substitution; no risk/live change. |
| **T6** | Legacy Supply & Demand: keep REJECTED; no correction/reopen. | S&D V1/V2/U negative/negative/weak; binding rejections; P23 confirms negative expectancy and long-side weakness. | None; avoids wasted re-testing. | Re-opening a rejected family is overfitting/data reuse. | No action; preserve ledger/binding rejections. |
| **T7** | Forward paper / portfolio monitoring: continue four mainnet books unchanged; no risk/leverage change; flag all-short concentration and regime exposure in monitoring; use matched-risk portfolio bootstrap/MTM before any allocation review. | 37 closed trades / −0.541R / 37 short; 100-trade floor; V21 T3/T4 portfolio overlays rejected; V5 MTM/bootstrap standards. | Honest forward evidence; early warning; no forced/panic changes. | Stopping/changing risk rules based on small sample; correlation clustering; allocator overfit. | Keep paper books running; 100 closed trades or pre-registered sequential monitor alert; P2-1/P2-2 separate owner approval; matched-risk/MTM comparison; no live/real-money. |

## 3. Validation requirements common to any future correction

1. **Pre-registration first:** use `docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`;
   assign trial ID; record owner approval commit, exact rule, data manifest
   SHA-256, window (fresh unseen or forward only for the new rule), costs
   (real fees + settled funding, dynamic intervals), fixed trials and gates,
   multiple-testing correction, kill/rollback criteria. No threshold/pair/grid
   changes after results.
2. **Causality/parity:** signal at closed bar; entry next open; causal context
   only (`ts + bar <= decision`); no full-sample quantiles/smoothing; truncation
   lookahead tests; parity against frozen baseline; data quality gate 0
   gaps/duplicates/OHLC/funding errors; fail-closed funding coverage.
3. **Statistical gates:** net OOS expectancy >0, PF preferably ≥1.5, defined
   risk drawdown ≤10–15 % at chosen budget (portfolio bootstrap
   `P(DD>=limit)` + MTM cross-check), stability across chronological halves/
   regimes, sufficient n/100-trade forward floor where applicable, doubled/tripled
   cost survival, parameter-neighbour robustness (only if a fixed small grid
   pre-approved), DSR/PBO/BH-FDR accounting against ledger trials, separate
   long/short metrics, no cherry-picked buckets.
4. **Portfolio/risk:** matched total risk for any book combination; realised
   daily-P&L correlation; funding/concurrency/margin/gaps via `portfolio_mtm.py`;
   regime MC diagnostic not used to lower risk; no production/live/real-money
   change; no forced trades.
5. **Operational:** paper-only first; monitor forward; owner approval gate;
   rollback path; preserve historical FAILs/rejections; commit all evidence and
   manifests.

## 4. Recommended owner decisions at P2 gate

1. **Accept P2-3 investigation evidence** and the correction plan as research
   only (no implementation).
2. **Keep freeze and all four mainnet paper books running unchanged**; no
   strategy/risk/config/deployment change; continue monitoring until 100
   closed trades or pre-registered sequential alert.
3. **Do not implement T1–T4 now.** If the owner wants to pursue a correction,
   authorize a separate pre-registered trial with fresh/unseen or forward-only
   data; start with one fixed question (e.g., T3 exit-policy or T1 regime guard)
   and require all validation gates above; respect V21/V19/V20 binding
   rejections.
4. **Correct the V22 descriptive study/tool** as a research-hygiene action
   (no strategy effect) and retain P23 causal outputs as authoritative.
5. **P2-1/P2-2/P2-4..P2-7 remain deferred** pending separate approval; no
   live/real-money trading.
