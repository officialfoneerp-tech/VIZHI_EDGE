# FINAL AUDIT 2 — strategy, risk and evidence integrity

Auditor: independent evidence pass (separate from `FINAL_AUDIT_1.md`)
Date: 2026-12-04 · Branch `recovery/production-v2` · packaged commit (`git log -1`)

## Scope
Are the strategy claims actually supported by the raw trades, is the replay
causal, and is the new risk control wired and tested? This audit does **not**
judge code style or hosting; that is Audit 1.

## Checks and results
| # | Check | Method | Result |
|---|---|---|---|
| 1 | Portfolio metrics not trusted blindly | Re-read every raw `r` from `/tmp/ve/matrix20_final.json`, recomputed expectancy, PF, max DD and consecutive losses independently of `metrics()` | Matches: V1 n=177 exp −0.211633 DD −42.953854 PF 0.727146; V2 n=59 exp −0.158731 DD −14.433602 PF 0.773670; Adaptive n=68 exp **+1.046108** DD −5.343529 PF 3.377709 |
| 2 | Replay integrity tests | `test_replay_integrity` (future-bar causality, stop-first) | 2/2 pass |
| 2b | Drawdown order bug found by this audit | Pooled DD was summed in per-pair order, not chronological | Fixed: all trades sorted by exit time before pooled metrics; report/JSON numbers corrected (this is why V2/Adaptive DD changed from the earlier draft) |
| 3 | Look-ahead | `tools/replay_causality_check.py`: full 3,000 bars vs cut at 2,400, compare every trade closed before the cut, real leader data for Adaptive | **causal=True**; prefixes identical: S&D 9, V2 4, Adaptive 4 |
| 4 | Walk-forward / halves | Chronological first vs second half from raw trades | V1 −5.0R / −32.4R (both negative); V2 +0.5R / −9.9R; Adaptive +39.0R / +32.1R (both positive) |
| 5 | Regimes | Causal 200-EMA + 50-bar slope label recorded at signal time | V1 negative in up/down/flat; V2 positive only up, negative down/flat; Adaptive positive up (+39.4R) and down (+31.7R) |
| 6 | Monthly | Raw trades grouped by exit month | V1 negative every month; V2 positive Aug/Sep then negative Oct/Nov; Adaptive positive every month with trades |
| 7 | Adaptive filter really helps | `tools/adaptive_ab.py`, same 8 pairs, bars, costs, fills, exits | Filter on 30 trades +0.845R PF 2.69 DD −4.35R; all modes 39 trades +0.555R PF 1.93 DD −4.89R |
| 8 | Overfitting guard | No rule/parameter fitted on the tested window; Adaptive defaults already shipped before this run | No parameter changed to make a row positive. V1/V2 left exactly as shipped and still fail |
| 9 | Drawdown guard wired | `core/user_runtime.py`, `main.py`, configs | Real pre-cycle + in-`run_live` entry hold; per-strategy paper hold; `max_drawdown_percent: 15`; 5/5 tests pass |
| 10 | Drawdown guard fails safe | Unit cases: limit 0/None off, no history, unreadable curve, bad equity, recovery below threshold, other strategy isolated | 5/5 pass; unreadable book → hold (fail closed) |
| 11 | Forward paper is real and honest | `tools/paper_forward.py`, public feeds only, throwaway SQLite | 53 cycles / ~53 min at audit time, equity 100.0, **0 entries**; no private client, no orders |
| 12 | Live-money safety | Reviewed config and switches | V1/V2 rejected; Adaptive still paper-only; gold/oil `paper_only: true`; no real-money order was placed by this work |
| 13 | Funding included | Gate.io settled rates charged per trade; 375 events/pair | V1 −0.2119R, V2 −0.1597R, Adaptive +1.0401R (20 pairs, 3,000 bars) |
| 14 | Longer window | 8 pairs × 5,000 bars, same costs/fills/exits | V1 −0.2110R (both halves −0.211); V2 +0.0246R but halves −0.280/+0.329; Adaptive +0.9826R, halves +1.476/+0.509 |
| 15 | Repair sweep | 12 V1 variants, 5 V2 variants | No variant positive in both halves; nothing adopted |
| 16 | Adaptive frequency | 11,000 bars, real setup+filter counts | 80 setups → 24 allowed; 55 blocked by ADX; ADX 35 beats 30/25 on expectancy/PF |

## Corrections made by this audit
- Chronological pooled max drawdown replaced the per-pair-order figure.
  Final values: V1 −43.0R, V2 −14.4R, Adaptive −5.3R.
- The Adaptive A/B drawdown figures were corrected after re-running on the
  fixed ordering: −4.35R (filter) vs −4.89R (all modes).

## Findings
- **No unsupported positive claim remains.** The only positive row is
  Adaptive replay, and it is explicitly labelled paper-only / forward-unproven.
- **No overfit promotion:** V1 and V2 stay rejected even though they are the
  owner’s live strategies.
- **Causality passed** on the real code with the real leader data.
- **Remaining evidence gap:** ~53 minutes of forward time and 0 forward
  trades is not a long-term record. No such claim is made.

## Verdict
**Strategy/evidence integrity: PASS for the claims made.** Live-strategy
readiness remains **FAIL / NOT VALIDATED** for V1 and V2; Adaptive remains a
**paper-only candidate** until a real forward record exists.

## Addendum — strategy/risk pass, 2026-12-04
- Extended data to 9,000 × 1h per pair and read the oldest 2,000 h once as a
  frozen holdout. Adaptive **+0.545 R/PF 1.90 (n=20)** holdout, **+0.771 R**
  after; V1 +0.179 R then **−0.281 R**; V2 holdout **−0.245 R**.
- Doubled cost Adaptive **+0.969 R/PF 3.06**, block-bootstrap p05 **+0.489**,
  P(exp≤0)=0.00, all four walk-forward folds positive.
- Capital-constrained portfolio (corrected MTM/per-observation DD):
  Adaptive-only **+139.66 %/DD −12.72 %**; S&D V1 **−18.23 %/DD −20.01 %**;
  all three **+13.50 %/DD −18.33 %** with 267 drawdown-held signals.
  Aggressive 5 % **+45.66 %/DD −16.97 %**, 10 % **+32.10 %/DD −21.12 %** —
  defaults stay at 1–2 %. The earlier −30.24 %/−67.63 % figures came from the
  pre-fix simulator and are superseded.
- **Adaptive remains PAPER_ONLY**; no completed forward record. V1/V2 remain
  REJECTED. No rule or parameter was changed to improve a result. Verdict:
  **LIVE NOT APPROVED.**
