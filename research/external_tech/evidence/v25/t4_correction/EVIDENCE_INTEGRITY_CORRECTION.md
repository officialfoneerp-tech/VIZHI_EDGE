# V24-T4 — Evidence-Integrity and Reporting Correction (2026-12-23 audit)

**Original verdict unchanged: V24-T4 is REJECTED.** This correction resolves the
runner/schema/reporting inconsistencies found after V24-T4; it does not alter any
rule, gate, data, result metric or the rejection.

## Verified locked artifacts

| Artifact | SHA-256 / verification |
|---|---|
| Pre-registration file `T4_PREREGISTRATION.md` | `5d9985de2a69482c6f61c478a374383268f6f5f282554a0523b1c56c49ca351b` — matches `PREREGISTRATION_COMMIT.json` and `result.json.pre_registration_sha256`; commit `36bea583608add77aa744e9813e36530c875fac5` |
| Manifest file `DATA_MANIFEST_T4.json` | file SHA-256 `54cfa4dda6c799141ef8680f5cf2c67d3a44d03582f38e5766392d01c09be24c` — matches raw manifest commit `58e4007` and is the value stored in `result.json.fresh_manifest_sha256` |
| Manifest canonical self-hash (embedded field) | `9e1cfdc1d981479b81ea79f07afeb94830272e9d0aca0706fb0d0f88fc67e03e` — matches runner state `experiments.T4.fresh_manifest_sha256` |
| Original `result.json` | file SHA-256 `375831772501cb824707bf14d66e38729075d2737bba83f91853462b8026dec8` (retained unchanged) |
| `T4_RESULT.md` | file SHA-256 `ae03f175c0f5cc3cdabefeb5fe7c184c1183e16285972e79b169f3deb1345539` |

Both manifest hashes are legitimate but name different things: the canonical
content self-hash (`9e1c…`) vs the file byte hash (`54cf…`). T4's implementation
wrote the file hash under `fresh_manifest_sha256`, while the runner expected the
canonical self-hash. The data, manifest, trades and tests are intact: `tests/test_v24_t4.py`
**9 passed** on `2026-12-23` with `VIZHI_FRESH_DATA=/home/ubuntu/vizhi-autonomous/public-data/T4`
(raw cache retained; hashes verified); `T4_RESULT.md` already documented both
hashes correctly.

## Actual pre-registered gate status (authoritative; read from committed result.json and T4_RESULT.md)

- **Passed (6):** `G1_net_expectancy`, `G3_improvement_vs_baseline`, `G4_drawdown`,
  `G10_funding_integrity`, `G13_mtm_cross_check`, `G15_independent_reproduction`
  (G15 is deterministic local reproduction from committed per-trade CSVs;
  independent reviewer rerun remains pending).
- **Failed (9):** `G2_profit_factor`, `G5_sample_adequacy`,
  `G6_calendar_year_buckets`, `G7_chronological_halves`, `G8_cost_stress`,
  `G9_sides`, `G11_concentration`, `G12_portfolio_bootstrap`,
  `G14_parity_causality`.
- **Kill criteria:** `K4_parity_subset_failed = true` (one BEL SHORT candidate
  entry not in T4-BASE set; candidate subset audit failed), `K7` independent
  reviewer reproduction pending. `K1/K2/K3/K5/K6 = false`.
- Headline metrics (unchanged): candidate n=49, expectancy +0.03754R,
  PF 1.04998, maxDD −16.995R, total +1.8395R vs baseline n=107, expectancy
  −0.07136R, PF 0.90722, maxDD −30.230R; candidate net expectancy negative at
  2x/3x fee stress; 2025 bucket negative; early half −0.664R; SHORT −0.0495R;
  CHR contributes 185% of candidate total R; bootstrap P(DD≥15% at 1%)=0.4342.

## Root causes of the reporting inconsistency

1. **Gate schema mismatch:** result gate records use key `"pass"`; runner
   `validate_result` only checked `"passed"`/`"ok"`, so it reported every gate as
   not passed.
2. **Manifest hash alias:** result stored the manifest file hash under
   `fresh_manifest_sha256`; runner compared it against the canonical manifest
   self-hash and emitted `fresh_manifest_sha256 mismatch`, causing the decision
   reason to say `invalid result integrity/validation` and state result
   `REJECTED` with all gates listed as failed.
3. **Reporting propagation:** `DECISION.md`, the base ledger V24-T4 entry and
   the runner state repeated the generic invalid-integrity message rather than
   the genuine failed gate list.

## Resolution (2026-12-23)

- Runner `validate_result` fixed at `e5e9815` on `research/v23-autonomous` to accept the
  legacy `"pass"` boolean key and either the canonical manifest self-hash or the
  actual manifest file SHA-256 (regression test added; 11 runner tests pass). Revalidation of T4 gives exactly the six passed/nine failed gates above and `manifest_hash_alias=true`. No gate threshold or
  verdict logic relaxed: `verdict=REJECT` still auto-rejects; real failed gates
  are still reported individually.
- This correction + `DECISION_CORRECTION.md` committed on `research/v24-t4`;
  base ledger T4 entry corrected to state the genuine failed gates/K4 and that
  verdict **REJECT** stands.
- No strategy/config/risk/paper-state/service/production change; no retry or
  tuning; original result.json and raw evidence left intact.
