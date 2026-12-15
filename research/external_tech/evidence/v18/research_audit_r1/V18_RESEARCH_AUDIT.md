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
