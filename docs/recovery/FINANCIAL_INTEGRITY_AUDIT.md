# FINANCIAL INTEGRITY AUDIT — RESEARCH ENGINES

Date: 2026-12-05 · branch `recovery/production-v2` · every row names the test
or artifact that proves it. A row is only PASS when a check actually ran here.

Scope: every replay/research engine that produces a number someone might act
on — S&D V1/V2/Unified/Rejection, Adaptive, momentum M1–M3/H4/H5, gold/oil,
funding carry — plus the portfolio simulator that turns their trades into a
book, and the paper engine that mirrors them forward.

## 1. Check-by-check

| # | Check | Verdict | Evidence |
|---|---|---|---|
| 1 | **Look-ahead bias** | **PASS** | `test_engine_no_lookahead.py` (4): S&D V2, Adaptive and the carry lab are re-run with every bar after a cutoff multiplied by 2.7; every trade that closed before the cutoff must be bit-identical. `test_replay_integrity.py` (2) adds the stub-strategy causality and stop-first cases. |
| 2 | **Survivorship bias** | **PARTIAL** | `extended_dataset_manifest.json` records each pair's onboarding date and listing eligibility; `universe_audit.py` checks the universe as of the run. Contracts delisted before the fetch cannot be reconstructed from the public API — stated, not hidden. |
| 3 | **Candle timestamp / forming-bar errors** | **PASS** | Marks use open-time + one bar (T68); `exit_available_dt` prevents same-bar capital reuse (T107); `test_engine_no_lookahead.py::test_htf_resample_never_includes_the_forming_bar` proves the 4h frame never carries an open bucket. |
| 4 | **Position sizing** | **PASS** | Risk distance is taken from the SIGNAL bar's ATR, never the entry candle (`test_strategy_perf`/momentum sizing regression, T83). Sizing is `equity × risk% / stop distance`, then capped by margin, floored to the venue step, and refused if that breaks a minimum. |
| 5 | **Order execution realism** | **PARTIAL** | Paper fills require price to trade through the level by `fill_through_atr` (honest fills); fill-or-cancel and TTL-resting paths are tested. Residual: no queue-position or partial-fill model beyond the Gate emulator, so a fill is still assumed at the level once touched. |
| 6 | **Funding + trading fees** | **PASS** | 0.07 %/side applied on both legs; funding charged per settlement with the correct sign (`funding_cost_r`), and `audit_funding` refuses a pair whose coverage, cadence or rate is implausible. Empty funding is never read as zero (T85). |
| 7 | **Stop / trailing-stop behaviour** | **PASS** | OHLC stops with gap-at-open, stop-before-target, entry-bar stop check and post-close trail amendment (`_simulate_position`); `test_replay_integrity` stop-first; gold/oil "both levels in one bar books the stop first". |
| 8 | **Portfolio exposure** | **PASS** | `tools/portfolio_sim.py` enforces shared equity, max open slots, total stop-risk cap, per-pair ownership, same-side cap and margin; `test_portfolio_sim.py` + margin-policy tests. Signals are filtered through it before any result is called a portfolio. |
| 9 | **Margin and liquidation risk** | **PASS (fixed this cycle)** | `core/order_constraints.stop_vs_liquidation()` is now the single implementation used by `run_live` **and** `run_paper`; see §2. Margin is computed at the live leverage figure via one shared `margin_leverage_for()`. |
| 10 | **Correlated positions** | **PARTIAL** | Same-side cap and `block_same_pair` limit concentration; entry-cluster statistics recorded (`ADAPTIVE_ROOT_CAUSE.md`: max 4 simultaneous, 88 singles). Residual: no cross-pair correlation matrix, so two highly correlated alts can still be taken as separate slots. |
| 11 | **P&L correctness** | **PASS** | Close path writes trade + `DailyStats` in one transaction; R is measured from the entry stop; `REAL_ONLY` guards real-money aggregates; paper equity is realised-only and strategy-scoped (`paper_momentum_equity`). |
| 12 | **Drawdown / daily-loss enforcement** | **PASS (fixed this cycle)** | Live: `daily_loss_limit_reached` + `peak_drawdown_limit_reached`. Paper: `core/paper_risk.PaperRiskBook` now applies both per book, on that book's own curve, with its own profile limit — `test_paper_risk.py` (9), `test_paper_book_isolation.py` (4). |
| 13 | **Exchange-specific minimums / precision** | **PASS** | `market_rules_from_ccxt` + `apply_order_rules` floor to the venue step and enforce min amount/cost with contract size; a size a floor pushes under a minimum is refused, never bumped (`test_paper_execution_rules.py` 15). `min_order_audit.json` documents the real limits. |
| 14 | **Data completeness** | **PASS** | `require_complete_data=True` makes gaps/duplicates invalidate a result (`validation_ok=False`, CLI exit 2); `walkforward_audit` proves one gap-free shared timestamp vector. |
| 15 | **Small-account feasibility** | **PASS with a documented limit** | `MIN_ORDER_AUDIT.md`: a $10 Binance book at 0.5 % risk fills only 5/32 pair/stop combinations, Gate 24/32. The conservative candidate is a $100-book strategy; the engine refuses rather than over-risking. |

## 2. Defects confirmed and fixed in this cycle

| Defect | Impact | Fix |
|---|---|---|
| Paper path had **no liquidation check** while live refused `LIQ_TOO_CLOSE` | Paper could open at 10x a trade live would refuse; the forward record would be optimistic | One shared `stop_vs_liquidation()` used by both paths; `paper_forward` passes the live config values. 6 tests. |
| `adaptive_walkforward --warmup` parsed then ignored (hard-coded 250) | Any warm-up comparison silently ran 250 bars | `warm = int(args.warmup)`; dead index bounds removed. |
| Paper books enforced **neither** brake, and both guards read one shared config | Three books at three budgets were unguarded and could not be guarded independently | `PaperRiskBook` per book, per-profile limits, own curve. |
| `production_profile` substituted 2 %/15 %/10 % when config was missing | A "production" result could be a research default | `RiskConfigError`, no substitution. |

## 3. What this audit does NOT prove

- No live exchange fills were available, so execution realism is bounded by
  the emulator and the honest-fill rules.
- Correlation risk is capped by count, not modelled as covariance.
- Survivorship for delisted contracts is disclosed, not solved.
- A book can pass every check here and still lose money; these are integrity
  checks, not profitability evidence. Profitability verdicts live in
  `STRATEGY_VALIDATION_MATRIX.md` and none of the V3 candidates is promoted.

## 4. Correlated positions — PARTIAL, now measured

The book caps same-direction count but not covariance. A correlation guard was
built and measured (`CORRELATION_CONTROL_RESEARCH.md`): refusing a
same-direction position correlated ≥0.8 with an open one. It is **off by
default** because it worsens both return and drawdown for the 2 % and 3 % books.
For the 0.5 %/3-slot book it cuts worst drawdown 11.24 % → 8.59 % for a 2.7 %
relative return cost, which is the first control to improve that book's
risk-adjusted result. Row stays **PARTIAL** until a forward paper comparison
exists; the mechanism (blocking co-moving duplicates) is now tested and
available rather than assumed.
