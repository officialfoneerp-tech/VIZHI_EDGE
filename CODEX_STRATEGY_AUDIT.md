# VIZHI EDGE independent strategy evidence audit

Source `c5ac7a2a7c2a527f0431fa1158df5afa44f408ab`. Evidence comes from synthetic replay oracles and independent arithmetic on committed trade rows. The audit made no strategy changes, ran no parameter sweep and initiated no persistent forward run. The readback script recomputes count, expectancy, total R, profit factor and pair-removal sensitivity without invoking a backtest. [Readback script](audit_evidence/research_readback.py) · [Results](audit_evidence/research-readback.json)

## Adaptive and Adaptive Pro

The long Binance sample is positive in raw R, below the 1.5 PF gate, and negative in the stored production-budget portfolio. The short Gate and Binance windows are positive, with material venue/window sensitivity.

| Stored window | n | Independently summed R | PF | Top two by net R | Their share of signed net R | Remaining after removing top two |
|---|---:|---:|---:|---|---:|---:|
| Binance 8 × 12,000h | 126 | +25.7802 | 1.2929 | BNB and ETH | 99.83% | +0.0427R / 90 trades / PF 1.0006 |
| Binance 8 × 3,000h | 40 | +14.1021 | 1.5384 | BNB and ADA | 102.74% | −0.3858R / 27 trades / PF 0.9812 |
| Gate 8 × 3,000h | 30 | +25.2633 | 2.6786 | BNB and LTC | 80.85% | +4.8368R / 19 trades / PF 1.3770 |

The 102.74% share occurs because losing markets subtract from the signed denominator. As a share of positive pair contributions the top two account for 62.34%, 65.51% and 71.71% respectively. BNB leads all three available artifacts, but the second contributor changes. Removing BNB alone gives PF 1.1349, 1.2812 and 1.9670 respectively. These are diagnostic removals after observing results and carry no validation credit. The 3,000-hour Binance sample overlaps the longer Binance sample and the two venues share underlying assets and market regimes. The three rows do not establish three independent trials.

- In the 12,000-hour Binance artifact the production budget closed 6 and returned **−16.947%** with **17.335%** drawdown. The conservative 0.5%/3-slot diagnostic closed 93 and returned **+10.843%** with **8.338%** drawdown. The positive 3,000-hour production budgets, +79.099% and +89.816%, are useful test hypotheses and highly dependent on the sampled window.
- The recorded unseen-universe folds have 47, 25, 23 and 41 closed raw trades. Conservative returns are **−10.451%, +2.532%, +10.840%, +12.078%**. Fold 1 is negative under every profile. Calendar alignment is a meaningful improvement. R08 shows a non-default warmup is not passed through, and the test stream drops entries still open at fold end because the underlying replay returns closed trades only. The unseen assets are from a current liquid universe, so the result does not address delisted survivorship or temporal independence.
- The stored 9,000-bar holdout reports Adaptive +0.5448R/PF 1.9038 on 20 trades. R11 invalidates the selector's general window guarantee. Missing lower-bound filtering, an inferred start, and reliance on trade rows from the same earlier replay leave the holdout unverified as an untouched, cost-complete dataset. R03 demonstrates leader look-ahead with offset series. Historical leakage magnitude remains unmeasured where original candle input and alignment cannot be independently established.
- Persistent forward documentation records a longest checkpoint of 463 cycles and zero entries, and describes the long checkpoint as pre-parity. Later saved evidence also lists 70 cycles with zero entries and a one-cycle isolated parity smoke. An infrastructure loop that cycles with zero trades gives no evidence about slippage, funding, loss tails or post-restart fills. Runtime and forward parity failures in F07, F08, F17 and F18 further limit performance inference. The audit used recorded evidence and did not query, restart or signal the active process. [Forward report](docs/recovery/FORWARD_TEST_REPORT.md)

**Disposition: PAPER_ONLY, experimental.** Require a repaired execution clock and funded replay, a frozen universe including listing changes, independent calendar/venue evidence, a prespecified concentration stress and observed closed forward trades under audited risk. The research does not support a real-money rollout.

## Gold and Oil

| Venue and instrument | n | Full-window total R | PF | Doubled-fee PF | First / second trade-count half |
|---|---:|---:|---:|---:|---:|
| Gate XAU perp | 9 | +7.9133 | 2.5121 | 2.3707 | +4.4800R / +3.4333R |
| Gate CL perp | 17 | +9.2714 | 1.8858 | 1.7734 | +0.2933R / +8.9781R |
| Binance XAU perp | 15 | +5.9667 | 1.5701 | **1.4817** | +1.3400R / +4.6267R |
| Binance CL perp | 19 | +7.1862 | 1.5721 | **1.4794** | **−0.7533R** / +7.9395R |
| Binance PAXG token proxy | 23 | +23.5933 | 2.8785 | 2.7165 | +14.4867R / +9.1067R |

The lab has real strengths. The breakout levels are shifted to the prior 20 bars, the EMA rules are causal, the lab uses the following open for entry, and its stop-gap policy uses the opening print. Actual perp rows are kept apart from PAXG in the instrument table. The cross-asset output openly reports realized-only drawdown.

The evidence has meaningful defects and qualifiers.

- Both Binance perp doubled-fee PFs miss the audit skill's 1.5 threshold, and CL fails the first-half criterion. The master plan describes 1.5 as preferred. Under the stricter project research skill, the appendix's “passes the doubled-cost gate” and “nothing else in the screen fails” claims are unsupported. The doubled run stresses the fixed fee only. The perpetual cashflows, funding marks, spreads, rollover/basis sensitivity and session effects are not measured. `gold_oil_independent.json` uses a 6% target, while `gold_oil_halves.json` uses 10%. They should not be pooled as repeated confirmation of an unchanged configuration. [Earlier artifact](docs/recovery/gold_oil_independent.json) · [Extended artifact](docs/recovery/gold_oil_halves.json) · [Published gates](docs/recovery/STRATEGY_MASTER_PLAN_V3.md)
- R05 proves a target gap can lose to a subsequent intrabar stop in the lab. R09 gives the inverse operational concern for downside protection, with the paper engine exiting at a stop that the opening print has already crossed. The runtime substitutes a nearby ticker for a historical signal close, while the lab uses next-bar open. Neither shared parameters nor a plausible signal rule establish execution parity.
- The lab records equal trade-count halves and quarters by exit time. Those are descriptive partitions. There is no verified point-in-time contract selection, no validated forced-exit comparison at sample end and no committed raw candle/funding bundle for a clean-room rerun of the metals evidence. Treat overlapping venue results as paired market evidence rather than independent experiments.
- Combined book evidence depends on budget. Under the recorded production budget, metals alone gained **45.562%** and the combined book lost **16.974%**; the combined book took the same six closed trades as Adaptive alone. Under the conservative budget the combined book's **16.607%** return exceeds metals' **12.450%**, with worse realized drawdown (**5.840%** vs **4.113%**) and lower return/drawdown (**2.844** vs **3.027**). The creditable interpretation depends on the objective. A risk-adjusted improvement and diversification at the production budget are unsupported. [Cross-asset output](docs/recovery/cross_asset_portfolio.json)

**Disposition: PAPER_ONLY, experimental.** Neither Gold nor Oil meets the stated release gate.

## Rejected strategy evidence

- **S&D V1 and V2:** V1's 57-trade holdout is a genuine positive artifact within the repository (+10.22R/PF 1.30), while its later 203 trades sum to −57.05R/PF 0.65. V2 shows −8.81R in its holdout and −11.47R after. The strong negative shifts, plus known timing and stop simulation issues, support continued rejection for live use. [Holdout data](docs/recovery/holdout_eval.json)
- **Unified and confirmed rejection:** The independent rejection variant is negative in both venues in the saved research, with published PF 0.345 Binance and 0.409 Gate. A down-regime-only redesign also degraded the saved outcomes. This is negative evidence within those designs. [Confirmed rejection study](docs/recovery/SD_REJECTION_RESEARCH.md) · [Unified failure analysis](docs/recovery/SD_UNIFIED_FAILURE_ANALYSIS.md)
- **Momentum and carry:** M1/M2/M3/H4/H5 lack stable positive after-cost portfolio evidence. The multi-settlement funding carry version reports PF 0.912, declining to 0.837 under doubled fees, and negative unseen-universe direction. Keep the rejection history and correct shared funding coverage before comparing effect sizes. [Momentum exit research](docs/recovery/EXIT_RESEARCH.md) · [Carry research](docs/recovery/FUNDING_CARRY_RESEARCH.md)

## Causality, artifacts and promotion

The main replay uses closed-bar information at an entry stamped one hour earlier in the test. BTC leader alignment can expose later context and opening gaps can be priced at the wrong stop. Funding duplicate checks, the UTC daily-loss reset and holdout boundaries fail independently. These flaws affect the strength of historical promotion evidence even when a causal signal implementation is otherwise sound. The older stress tool also labels cumulative prefixes as walk-forward. The separate calendar fold implementation is the appropriate artifact to discuss when evaluating independent time windows, with the limitations above.

Owner role, explicit confirmation and CAS are present in the lifecycle implementation. The MariaDB registry cannot store a normal suspension on the fresh shipped schema, and approval fingerprints omit shared execution/risk dependencies. Artifact hash equality proves file integrity, while measured quantitative gates require independently verified result content. See V04–V06 and the defensive review notes in the [defect register](CODEX_DEFECT_REGISTER.md).
