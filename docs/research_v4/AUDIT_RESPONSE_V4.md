# Research audit response — 2026-12-05

Branch `research/strategy-v4`, base `4a55987`, response commits through
`f1ac731`. Research/paper only. Staging and `~/edge` were not modified.

| Audit item | Action | Verdict |
|---|---|---|
| H8 losing-trade anatomy | 1,390 trades walked for MFE/MAE and signal-bar features | PF gap is payoff/win-rate, not costs |
| H8 root cause | 26.33 % win rate vs 31.03 % needed at 3.33:1 | structural |
| H8 improvements | H14 (close+volume+separation), H15 (volume+separation), frozen before independent read | **REJECT** both on 2019–2022 |
| Adaptive validation | 70 trades, −25.76 R; 42 down/SHORT = −25.20 R | regime-dependent, not an entry bug |
| Adaptive concentration | top two pairs 227.8 % of net profit; six pairs negative | **REJECT** for promotion |
| Adaptive frequency | 0.81 trades/pair-month; P(zero in 5 days) = 0.346 | genuine sparsity |
| Adaptive diagnostic bug | failed DB reads now `UNVERIFIED`, `data_complete=False` | **FIXED**, 3 tests |
| Gold/oil spot shorts | 21 PAXG short signals removed; long-only n=33 PF 2.642 | corrected |
| Gold/oil funded perps | Binance XAU n15 PF 1.489, CL n19 PF 1.619; Gate n5/n15 | `INSUFFICIENT_EVIDENCE` |
| H12 recovery | cooldown/resume ends at 14.93 % DD in stress (5 resumes) | **NO_RECOVERY_POLICY_QUALIFIED** |
| H12 hard limit | ladder also exceeds 10 % under stress; latch can gap | preserve hard entry limit |
| H5 inconsistency | branch already ships `breakeven_at_r: 0`; H5 is INAPPLICABLE | corrected in AMENDMENT 7 |
| Report reconciliation | 23 headline numbers recomputed from evidence JSON | **RECONCILED** |

## Qualification status

No strategy meets PF ≥ 1.5, maximum drawdown ≤ 10 % and positive net expectancy
on independent data. H8 remains the strongest research-only candidate; H14/H15
failed the independent 2019–2022 era. Adaptive and gold/oil remain paper-only.
No strategy is promoted, no threshold relaxed, no trade forced.

## Verification

- `pytest tests/test_research_v4.py tests/test_entry_diagnostics.py -q` → 18 passed.
- `python -m tools.research_v4.reconcile_evidence` → 23/23 RECONCILED.
- Evidence: `h8_diagnostics_v4.json`, `crypto_trend_h14*_v4.json`,
  `crypto_trend_h15*_v4.json`, `adaptive_failure_v4.json`,
  `gold_oil_executable_v4.json`, `gold_oil_executable_summary_v4.json`,
  `trend_book_executable_v4.json`, `h12_validation_v4.json`,
  `reconciliation_v4.json`.
