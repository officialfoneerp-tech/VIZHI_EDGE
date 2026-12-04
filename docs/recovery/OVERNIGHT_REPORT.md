# OVERNIGHT DEVELOPMENT REPORT

Date: 2026-12-05 (overnight pass) · branch `recovery/production-v2`
Starting commit: `76141eb` · this pass: 4 commits, all pushed
Environment: Node/Python 3.12 venv, real MariaDB 10.11 staging, 2 cores, 35 GB free

Production was not touched. No merge to `main`, no deployment, no real-money
order, no approval gate weakened.

---

## 1. Starting state (what I found)

Two previous sessions had both left **uncommitted V3.1 work** in the tree, and
the second one had been editing the same files while the first was running. The
first job of this pass was therefore reconciliation, not new work.

- Both sets of edits were **merged, none reverted**.
- Every claimed invariant was re-verified **by inspecting the source**, not by
  trusting the earlier reports.
- One orphaned research process from the closed session was writing
  unattributed evidence to `/tmp`; it was stopped and its output was not used.

## 2. Completed tasks

### Priority 1 — engineering
| Task | Result |
|---|---|
| Reconcile both sessions' work | merged; invariants verified; `f2ee59b` |
| Fail-closed production risk profile | `RiskConfigError`; the silent 2 %/15 %/10 % substitution is gone |
| Per-book paper brakes | `PaperRiskBook` — each book's own daily-loss and peak-drawdown limit on its own curve |
| Paper leverage parity | one shared `margin_leverage_for()` used by `main.py` and the paper runner |
| Exchange precision / minimum orders | `market_rules_from_ccxt` + `apply_order_rules`: floor to step, min amount/cost with contract size, **refuse** rather than bump |
| **Liquidation parity (new defect)** | paper had **no** `LIQ_TOO_CLOSE` check while live did → one shared `stop_vs_liquidation()`; `864de7b` |
| **`--warmup` ignored (new defect)** | parsed then hard-coded to 250; fixed |
| Isolated strategy books | equity, open, pending, daily loss, drawdown all strategy-scoped; restart-persistence tested |

### Priority 2 — strategy research (all pre-registered, negatives kept)
| Hypothesis | Result | Verdict |
|---|---|---|
| H7 funding carry, 168h hold | n=769, **−0.0729 R**, PF 0.912; carry itself pays (−30 R credit) but price move is 2× that; unseen universe −0.0877 R | **REJECT** |
| H8 progressive de-risking | fixes fold 1 in every profile (−16.04→−15.11 %, −10.93→−9.91 %, −15.18→−13.74 %) but folds 2–4 lose more; mean return falls for 2 of 3 profiles | **REJECT** |
| H9 correlation guard (≥0.8) | hurts 2 %/3 % books; **conservative book improves: DD 11.24→8.59 %, fold 1 −10.93→−8.21 %** | **NOT ENABLED**; recorded for a forward test |
| Gold/Oil extended | all five instruments positive (PF 1.57–2.88), doubled cost survives, 4/5 both halves positive | **PAPER_ONLY** (n = 9–23) |
| Fold-1 root cause | loss cluster + hard brake that then holds +0.29 R signals; alignment/warm-up proven **not** the cause | documented |
| Adaptive stability / concentration | BNB+ETH are **99.8 %** of the 12k edge; removing both leaves +0.04 R. Reproduced on both venues: BNB best every window, BTC negative every window | descriptive; **PAPER_ONLY** unchanged |
| H10 cross-asset book (Adaptive + gold/oil) | conservatively: combined +16.61 %/DD 5.84 (R/DD 2.84) vs metals alone +12.45 %/DD 4.11 (**R/DD 3.03**); every arm restricted to the shared window | **COMBINED_NOT_BETTER** |

### Priority 3 — financial integrity
`FINANCIAL_INTEGRITY_AUDIT.md`: 15 checks, each naming the test that proves it.
New empirical proof: `tests/test_engine_no_lookahead.py` re-runs **both real
engines and the carry lab** with every bar after a cutoff multiplied by 2.7;
every trade that closed before the cutoff must be bit-identical. 4 tests pass.

### Priority 4 — paper forward
Runner restarted on the fixed code and verified live: **3 isolated books, 10×
leverage, venue rules resolved 8/8, per-profile limits (3 %/2 %/0.5 %,
slots 5/5/3), brake state present**, heartbeat ≤ 60 s, 0 cycle errors.
**0 entries** — activity was not manufactured. Records persist across restart
(new test).

### Priority 5 — system audit
`PRODUCTION_LAYER_AUDIT.md` refreshed. UI: 26 pages, **0 layout problems**.
Security: bandit **0 HIGH**, 41 MEDIUM all triaged (see §6).

### Priority 6 — long-run quality
No duplicate processes, one paper runner, disk 65 % with 35 GB free, logs
bounded, no unnecessary downloads (cached datasets reused).

### Priority 7 — verification
Two passes: (a) architecture/source/security/financial/research review, (b)
full regression + artifact-hash verification (**0 mismatches of 26**) + `git
log` review of every commit.

## 3. Confirmed defects and fixes

| # | Defect | Severity | Fix |
|---|---|---|---|
| 1 | Paper path never enforced the liquidation buffer | **Critical** (paper could open what live refuses) | shared `stop_vs_liquidation()` in both paths |
| 2 | Paper books enforced neither daily-loss nor drawdown, on one shared config | High | `PaperRiskBook` per book, per-profile limits |
| 3 | `production_profile()` substituted 2 %/15 %/10 % when config was missing | High | `RiskConfigError`, fail closed |
| 4 | `adaptive_walkforward --warmup` parsed then ignored | High | uses `args.warmup` |
| 5 | Dead index-based fold bounds alongside `common_fold_bounds` | Low | removed |
| 6 | `gold_oil_lab` had no doubled-cost gate | Medium | added |

## 4. Strategy comparison (current evidence)

| Strategy | Net expectancy | PF | Doubled cost | Unseen/holdout | Verdict |
|---|---:|---:|---|---|---|
| S&D V1 / V2 | −0.21 / −0.18 R | 0.73 / 0.73 | fails | fails | REJECT |
| S&D Unified | +0.048 R | 1.08 | fails | fails | REJECT |
| S&D rejection-after-tap | −0.355 R (Bin) / −0.317 R (Gate) | 0.35 / 0.41 | fails | both venues negative | REJECT |
| Momentum M1–M3, H4, H5 | negative | ≤1.10 | fails | fails | REJECT |
| Funding carry 8h / 168h | −0.03 %/trade / −0.073 R | ≤1.14 | fails | unseen −0.0877 R | REJECT |
| ADX trend candidate | −0.056 R | 0.92 | fails | fails | REJECT |
| **Adaptive** | **+0.20 R (12k)** | **1.29** | survives (+0.97 R bootstrap) | fold 1 negative, holdout +0.545 R | **PAPER_ONLY** |
| **Gold/Oil** | **+0.38 to +1.03 R** | **1.57–2.88** | **survives** | 2 venues, both instruments | **PAPER_ONLY** |

Only Adaptive and Gold/Oil remain candidates, both **paper only**, both limited
by forward evidence (Adaptive) or sample size (Gold/Oil).

## 5. Historical and forward performance

- **Historical:** see `STRATEGY_VALIDATION_MATRIX.md`. Adaptive is the only
  crypto family with positive replay, positive holdout and surviving doubled
  cost — and it still fails one of four walk-forward folds.
- **Forward:** 86 cycles / 1.46 h on the fixed runner, three books at equity
  100.0, **0 entries**, heartbeat < 1 s at the final check. This is not a forward record yet and is not claimed as
  one. The 8h carrier (previous runner) reached 165 cycles / 2.8 h with 0
  entries; its records were preserved.

## 6. Security findings

- bandit: **0 HIGH**. 41 MEDIUM, all benign: research `/tmp` path constants,
  parameterised SQL whose only interpolation is a module/dialect constant, and
  one **false positive** (a `requests` call whose `timeout=` sits on the
  continuation line).
- No secret added anywhere; the staging DB credential for the 0-skip run was
  generated per run, never written to disk, and its temporary user dropped.
- Residual, unchanged: no external penetration test; CSP still permits inline
  scripts on the dashboard.

## 7. Production-layer readiness

| Layer | Status |
|---|---|
| 1 UI/UX | PARTIAL — 26 pages, 0 layout problems; pixel-level vision review blocked by tooling |
| 2 Backend/API | PASS — 1243 passed / 0 skipped / 0 failed |
| 3 DB/financial integrity | PASS — 15-check audit |
| 4 Auth/isolation | PASS |
| 5 Hosting/deploy | PARTIAL — no VPS/SSH in this workspace |
| 6 Engine/bg jobs | PARTIAL — paper parity fixed; strategy edge unproven forward |
| 7 CI/testing | PASS |
| 8 Security | PASS/PARTIAL — no pen test |
| 9 Exchange reliability | PASS |
| 10 Market data | PASS |
| 11 Scaling | PASS to 250 accounts/process (earlier drill, not re-run) |
| 12 Monitoring | PASS |
| 13 Backup/DR | PASS/PARTIAL — staging round trip green; production drill is an owner action |

## 8. External blockers (unchanged, not workable here)

Authenticated testnet keys, production VPS/SSH, real production fills, an
external penetration test, and human pixel-level UI review. A vision-model
pixel pass is additionally blocked because the image tool only reads files
inside a different workspace root.

## 9. Final regression

- **With real MariaDB 10.11 staging: 1243 passed / 0 skipped / 0 failed /
  31 subtests** (`pytest tests`), re-run after the final code change.
- Without a staging URL: 1241 passed / 2 conditionally skipped.
- 77 net new tests since `76141eb` (parity, brakes, isolation, no-lookahead,
  walk-forward audit/alignment, carry, de-risk, correlation, restart
  persistence).

## 10. Latest verified commit

`c37bad6` (then this consolidation commit). Each was pushed and verified
against `origin/recovery/production-v2`. Seven commits this pass:
`f2ee59b`, `864de7b`, `590f376`, `19713e3`, `a160fb8`, `a646b02`, `969d837`,
`c37bad6`.

## 11. Resume checkpoint

Next session should:
1. Run `PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q` first.
2. Re-check `/tmp/ve-forward/status.json` for the forward record; the paper
   books are the only outstanding evidence for Adaptive.
3. If Adaptive accumulates entries, evaluate them against the pre-registered
   gates before any promotion discussion.
4. The correlation guard's conservative result (H9) is the one control worth a
   forward A/B on the paper books.

## 12. GLM Flash independent audit handoff

See `MODEL_REVIEW_HANDOFF.md` §7 for the scoped review request: the paper
parity path (`stop_vs_liquidation`, `apply_order_rules`, `margin_leverage_for`),
the per-book brakes, the fail-closed profile, the walk-forward fold
construction, and the three research verdicts that were *rejected* (carry,
de-risking, correlation default-on).
