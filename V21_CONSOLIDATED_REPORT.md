# VIZHI EDGE — V21 Consolidated Research & Monitoring Report

**Date:** 2026-12-20 (UTC) · **Research branch:** `research/strategy-v7` (base `ad982f4`, V21 pre-registration `7eb85f4`, worktree `/home/ubuntu/edge-v19`)
**Deployed staging:** unchanged `cbf4dee` (`/home/ubuntu/edge`) · **Monitor fix branch:** `fix/v20-monitor-heartbeat-zero` @ `217609c` (`/home/ubuntu/edge-v20-monitor-fix`, **not deployed**)
**V16.7 report branch:** `ops/release-evidence` @ `ec1983b` (`/home/ubuntu/edge-report-v16-1`)
**Scope:** research, read-only monitoring and deployment preparation only — **no production deployment, no live/real-money order, no strategy/risk/`config.yaml` change to any running engine, no paper state change, no paid model or purchased credit.**

## 0. Verdict summary

| Workstream | Result | Evidence |
|---|---|---|
| V21-T1 C2-BREADTH | **REJECTED_AT_DEV** — candidate expectancy and PF below frozen C2 baseline; holdout/unseen not evaluated per pre-registration. | `research/external_tech/evidence/v21/breadth_trials.json` |
| V21-T2 VOL-FUND-BREADTH | **REJECTED_AT_DEV** — candidate expectancy, PF and max drawdown worse than frozen VOL+funding baseline; holdout/unseen not evaluated. | same |
| V21-T3 PORTFOLIO-CORR (`correlation_limit=0.8`, window 30) | **REJECTED_AT_DEV** — drawdown improved 0.54 pp but return fell 44.0 % (21.34 % vs 38.08 %) and return/DD fell 2.19 → 1.27; fails retention and ratio gates. | `research/external_tech/evidence/v21/portfolio_trials.json` |
| V21-T4 PORTFOLIO-SAMESIDE (`same_side=1`) | **REJECTED_AT_DEV** — drawdown improved 4.84 pp but return fell 66.0 % (12.96 % vs 38.08 %) and return/DD fell 2.19 → 1.03; fails retention and ratio gates. | same |
| Data / parity validation | **PASS** — 20-pair 730d and 20-pair pre-2024 unseen funding audits 100 % complete; zero overlap; all six adapter parity checks 0 mismatches before candidate results. | both JSONs |
| Reference comparison / correlations | **RECORDED** — existing books, V19 portfolio cases, monthly/cost-stress and 365d daily-R correlations committed. | `research/external_tech/evidence/v21/reference_comparison.json` |
| V16.7 windows | `20261217T1019Z-24h` PASS, `20261218T1019Z-24h` PASS, `20261219T1019Z-24h` **FAIL** solely from the known one-sample `customer_heartbeat` alert (`age_s=0.0`). Historical FAIL kept. | `ops/release-evidence` `ec1983b` |
| Forward paper monitoring | All 8 services + report timer active; 4 crypto paper books healthy, 0 open, no unresolved funding; monitor heartbeat ok. No strategy qualified. | `research/external_tech/evidence/v19/forward_status.json/.md` |
| V20 monitor fix staging proposal | Prepared for owner approval; **not deployed**. | `V20_MONITOR_FIX_STAGING_PROPOSAL.md` |

**Bottom line:** none of the four pre-registered V21 hypotheses beat its frozen
baseline at the development stage. All four are rejected with no rescue tuning
and no holdout/unseen result was used to resurrect them. Existing paper books
and monitoring remain untouched; no new strategy is qualified (100-closed-trade
forward floor unmet for every crypto book).

## 1. Pre-registration and data integrity

`research/external_tech/evidence/v21/V21_PREREGISTRATION.md` was committed
before any V21 candidate replay (`7eb85f4`): four fixed trials only, staged
dev → holdout → unseen gates, no threshold/parameter/pair/cost/gate changes
after results.

- **Dev:** entries `2024-12-15T00:00Z <= entry_dt < 2026-06-14T00:00Z`, 20
  Binance USD-M pairs from `/tmp/ve-qual` (1h candles + settled funding).
- **Holdout:** entries `>= 2026-06-14T00:00Z` in the same 730d cache.
- **Unseen:** public keyless Binance USD-M data strictly before
  `2024-12-14T00:00Z`, all 20 pairs = 8 core pairs from `/tmp/ve-v19` + 12
  freshly fetched pairs (`AVAX`, `LINK`, `DOT`, `BCH`, `TRX`, `NEAR`, `APT`,
  `ARB`, `OP`, `SUI`, `INJ`, `ATOM`) recorded in
  `research/external_tech/evidence/v21/unseen_extra_manifest.json`.
- **Funding audit:** 20/20 pairs `grid_missing=0`, `tail_missing=0`,
  coverage `1.0`, `all_funding_ok=true` on both 730d and unseen panels;
  unseen/730d overlap bars = 0. Every held trade requires all expected 8h
  settlements in `(entry_ms, exit_ms]`; missing boundary or interior events
  fail closed.
- **Adapter parity before results (0 mismatches each):** C2 730d baseline
  850/850; C2 frame builder vs `regime_framework._state` 8/8 pairs; V19
  gate-first VOL 730d 357/357; unseen C2 baseline 1833/1833; unseen C2
  funding tailwind 657/657; unseen VOL core-8 436/436.
- **Costs/causality:** aligned 4h bars, signals use only closed bars, next-bar
  open entry, stop checked before target, 0.07 %/side execution model plus
  settled funding; breadth uses core-8 EMA50 on closed aligned bars with
  >=100 bars and >=6 eligible, `breadth == 0.50` rejects both sides.

## 2. V21-T1 / V21-T2 — entry breadth filters (dev panel)

Both trials were evaluated on the fixed dev panel and failed the fixed
dev gate; per pre-registration their holdout and unseen panels were **not**
evaluated.

| Trial | Arm | n | Win % | Exp R | PF | Total R | Max DD R | Max losing streak | Positive months | Worst / best month R | Doubled / tripled fee exp R |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| T1 C2 | baseline | 1381 | 34.1 | +0.0225 | 1.034 | +31.10 | −112.49 | 31 | 10/18 | −48.10 / +41.17 | −0.0058 / −0.0341 |
| T1 C2 | breadth | 1141 | 33.2 | +0.0086 | 1.013 | +9.80 | −88.64 | 41 | 8/18 | −41.88 / +39.68 | −0.0197 / −0.0481 |
| T2 VOL | baseline | 284 | 51.8 | +0.4620 | 2.021 | +131.21 | −15.75 | 7 | 11/18 | −9.11 / +35.13 | +0.4245 / +0.3870 |
| T2 VOL | breadth | 218 | 49.1 | +0.4023 | 1.846 | +87.71 | −16.83 | 10 | 10/18 | −10.26 / +35.13 | +0.3654 / +0.3285 |

- **T1 gates:** `n >= 0.50*baseline` PASS (1141 ≥ 690.5); expectancy > baseline
  FAIL (+0.0086 vs +0.0225); PF ≥ baseline FAIL (1.013 vs 1.034); maxDD no
  worse PASS (−88.64 vs −112.49) → **REJECTED_AT_DEV**.
- **T2 gates:** `n >= 0.50*baseline` PASS (218 ≥ 142); expectancy > baseline
  FAIL (+0.4023 vs +0.4620); PF ≥ baseline FAIL (1.846 vs 2.021); maxDD no
  worse FAIL (−16.83 vs −15.75) → **REJECTED_AT_DEV**.
- **Directional split (dev):** T1 baseline 37.4 % long / 62.6 % short vs
  breadth 35.8 % / 64.2 %; T2 baseline 7.7 % / 92.3 % vs breadth 6.4 % / 93.6 %.
- **Year buckets (dev):** T1 both arms 1/2 positive year buckets (2025
  negative, 2026 positive); T2 both arms 2/2 positive. These do not override
  the failed dev gate.

## 3. V21-T3 / V21-T4 — portfolio exposure controls (dev panel)

Combined book = frozen C2 funding-tailwind (`c2_ft`, 613 dev entries) + frozen
V19 gate-first VOL+funding (`vol_funding`, 284 dev entries), 20 pairs. Fixed
conventions: start equity 1000, risk 0.5 %/trade, `max_open=5`, leverage 10,
max total stop risk 10 %, max margin 30 %/trade, min notional 5, one position
per pair, default same-side cap 3, no drawdown/daily halt, MTM on closed 4h
candles (`bar_seconds=14400`), complete data required. Each panel starts fresh
at 1000. Both trials failed the fixed dev gate; holdout/unseen were **not**
evaluated.

| Trial | Arm | Closed | Return % | Max DD % | Return / DD | Max DD $ | Win % | Exp R | PF (R) | Total R | Max DD R | Streak | Positive active months | Worst / best month % |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| T3 corr | baseline | 433 | +38.077 | 17.374 | 2.1916 | 206.72 | 40.0 | +0.1607 | 1.272 | +69.57 | −36.77 | 16 | 11/18 | −6.19 / +11.95 |
| T3 corr | candidate | 322 | +21.337 | 16.830 | 1.2678 | 187.24 | 39.8 | +0.1282 | 1.217 | +41.28 | −36.61 | 13 | 10/18 | −4.22 / +9.02 |
| T4 same-side | baseline | 433 | +38.077 | 17.374 | 2.1916 | 206.72 | 40.0 | +0.1607 | 1.272 | +69.57 | −36.77 | 16 | 11/18 | −6.19 / +11.95 |
| T4 same-side | candidate | 202 | +12.956 | 12.534 | 1.0337 | 131.92 | 39.6 | +0.1261 | 1.214 | +25.47 | −26.69 | 8 | 10/18 | −3.75 / +6.03 |

Monthly return curves contain 7 flat months (2024-12 and 2026-07..12); the
18 active months are counted above. Full monthly maps are in
`portfolio_trials.json`.

- **T3 gates:** `validation_ok` PASS; maxDD reduction ≥ 0.10 pp PASS (0.544
  pp); return retention ≥ 90 % FAIL (21.337 < 34.269); return/DD improves FAIL
  (1.2678 < 2.1916) → **REJECTED_AT_DEV**. Rejections: `correlated=432`,
  `same_side=116`, `same_pair=26`, `slot=1` (vs baseline `same_side=445`,
  `same_pair=17`, `slot=2`). Candidate traded 223 `c2_ft` + 99 `vol_funding`
  (vs 297 + 136 baseline).
- **T4 gates:** `validation_ok` PASS; maxDD reduction ≥ 0.10 pp PASS (4.840
  pp); return retention ≥ 90 % FAIL (12.956 < 34.269); return/DD improves FAIL
  (1.0337 < 2.1916) → **REJECTED_AT_DEV**. Rejections: `same_side=695` (vs
  baseline 445). Candidate traded 136 `c2_ft` + 66 `vol_funding`.
- **Directional exposure:** baseline 25.9 % long / 74.1 % short; T3 candidate
  32.9 % / 67.1 %; T4 candidate 33.7 % / 66.3 %.
- Both overlays reduced drawdown, but at a return cost far larger than the
  pre-registered 10 % retention allowance; no parameter was tuned to rescue
  them.

## 4. Existing reference books and correlations

`research/external_tech/evidence/v21/reference_comparison.json` (committed
reference streams; 730d full history and common 365d window since
`2025-12-15`; costs/funding as in the source evidence):

| Book | n | Win % | Exp R | PF | Total R | Max DD R | Streak | Positive months | Worst / best month R | Doubled / tripled fee exp R | Long / short |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| C2 baseline | 850 | 36.5 | +0.0634 | 1.101 | +53.85 | −45.40 | 26 | 15/27 | −32.04 / +29.32 | +0.0308 / −0.0017 | 42.9 / 57.1 |
| C2 funding tailwind | 321 | 41.1 | +0.2647 | 1.456 | +84.96 | −16.48 | 11 | 14/26 | −8.59 / +25.86 | +0.2330 / +0.2013 | 9.7 / 90.3 |
| C2 short-only tailwind | 290 | 42.8 | +0.3240 | 1.576 | +93.95 | −13.94 | 10 | 14/24 | −7.55 / +25.86 | +0.2925 / +0.2611 | 0.0 / 100.0 |
| VOL funding tailwind (V19) | 357 | 51.5 | +0.4483 | 1.978 | +160.04 | −15.75 | 7 | 14/24 | −9.11 / +35.13 | +0.4096 / +0.3709 | 7.8 / 92.2 |
| Adaptive 365d | 97 | 43.3 | +0.7373 | 2.170 | +71.52 | −14.71 | 9 | 6/11 | −6.57 / +54.20 | +0.6432 / +0.5491 | 27.8 / 72.2 |
| Gold executable funded | 141 | 49.6 | +0.4594 | 1.913 | +64.77 | −4.49 | 7 | 23/36 | −3.25 / +13.55 | +0.4126 / +0.3658 | 61.7 / 38.3 |

Common 365d window: C2 baseline n=391 +0.1255 R PF 1.211; C2 funding tailwind
n=160 +0.3338 R PF 1.610; C2 short-only n=141 +0.4152 R PF 1.806; VOL funding
n=155 +0.4126 R PF 1.907; Adaptive n=97 +0.7373 R PF 2.170; Gold n=104
+0.3614 R PF 1.680.

V19 portfolio cases (committed, unchanged; MTM at 0.5 % risk): single books
`adaptive_only` +31.82 %/DD 5.43 %, `c2_base_only` +29.45 %/12.31 %,
`c2_ft_only` +22.58 %/6.27 %, `c2_short_only` +25.23 %/5.63 %,
`vol_funding_only` +16.63 %/4.86 %, `gold_only` +18.69 %/4.38 %; combinations
`adaptive+c2_ft` +60.20 %/7.80 %, `adaptive+c2_short` +62.82 %/6.57 %,
`all_existing_paper_books` +53.59 %/10.72 %, `all_paper_books_plus_vol_funding`
+42.69 %/12.77 %. Adding VOL funding at matched risk lowered return and raised
drawdown in these cases; no allocation/risk change is proposed.

Daily realised-R correlation over the common 365d window (280 active days,
pairwise intersection of exit days; selected): `c2_ft` vs `c2_short` **0.963**,
`c2_ft` vs `c2_base` 0.757, `c2_ft` vs `vol_funding` **0.215**, `vol_funding`
vs `c2_base` 0.212, `vol_funding` vs `adaptive` 0.257, `vol_funding` vs `gold`
0.179, `adaptive` vs `gold` 0.175, `c2_ft` vs `adaptive` 0.079, `c2_ft` vs
`gold` 0.013, `c2_base` vs `gold` −0.008. The three C2 books are highly
overlapping; VOL funding and Gold/Adaptive are much less correlated.

## 5. Forward paper monitoring (separate from replay; never mixed)

Snapshot `2026-12-20T19:43Z` via `tools/v19_forward_monitor.py`
(`research/external_tech/evidence/v19/forward_status.json/.md`):

| Book | Unit | Cycles | Equity | Return % | Closed | Open | PF | Accepted | Rejected | Health |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| c2_original | vizhi-c2-paper | 4115 | 996.2974 | −0.3703 | 18 | 0 | 0.922 | 18 | 71 (`max_open`) | ok |
| c2_funding_tailwind | vizhi-c2-ft-paper | 1631 | 959.2511 | −4.0749 | 8 | 0 | 0.0 | 8 | 12 (11 funding, 1 max_open) | ok |
| c2_short_only | vizhi-c2-short-paper | 1630 | 959.2575 | −4.0742 | 8 | 0 | 0.0 | 8 | 12 (11 funding, 1 max_open) | ok |
| vol_funding_tailwind | vizhi-vol-fund-paper | 1312 | 984.5757 | −1.5424 | 3 | 0 | 0.0 | 3 | 2 (funding headwind) | ok |

- All eight services (`vizhi-staging-engine`, `vizhi-staging-web`,
  `vizhi-c2-paper`, `vizhi-c2-ft-paper`, `vizhi-c2-short-paper`,
  `vizhi-vol-fund-paper`, `vizhi-stability-monitor`, `vizhi-collector`) and
  `vizhi-v16-1-report.timer` are active. Monitor heartbeat
  `2026-12-20T19:34:27Z`: ok, 488 samples, 0 critical, 0 missed, no restart;
  `ALERTS.log` last entry is the historical `2026-12-19T16:49:26Z`
  `customer_heartbeat` false alert.
- All four JSON books have `funding_unresolved=0`, 0 open positions; C2
  original realised −$3.7025, FT/short each −$40.75 (8 closed all SHORT stops),
  VOL −$15.4243 (3 closed stops).
- Staging paper (read-only DB): Adaptive 11 closed −$0.9903 (3 wins, fees
  $0.5046), 11 accepted / 31 rejected `SAME_SIDE_CAP (2)`; Gold users 2/3 one
  XAU short open each; heartbeat `2026-12-20T19:43:08Z`; pairs_meta eligible
  500 / scanned 547. **Unrealised P&L is null** (staging DB has no live mark
  feed; not fabricated).
- **Qualification:** no strategy is qualified. Every crypto book is far below
  the 100-closed-trade forward floor; paper results are small-sample
  observations and are not merged with replay statistics.

## 6. V16.7 windows and monitor fix

- `20261217T1019Z-24h` (`8591454`) and `20261218T1019Z-24h` (`bfbe9e1`): PASS
  (97/97 samples, 0 missing/failed/gaps/restarts/duplicates, identity
  unchanged, host reboot false, verify/integrity ok).
- `20261219T1019Z-24h` (`ec1983b` on `ops/release-evidence`): **FAIL**, sole
  reason the known one-sample `customer_heartbeat` alert at
  `2026-12-19T16:49:26Z` (`age_s=0.0` treated as missing by
  `(d['age_s'] or 1e9) <= 180`). Historical FAIL preserved.
- Fix `fix/v20-monitor-heartbeat-zero` @ `217609c` (parent `cbf4dee`):
  `age_within()` helper + 3 regression tests; targeted suite 57 passed on
  `/home/ubuntu/edge-v20-monitor-fix`. **Not deployed.**
- Staging deployment proposal for owner approval:
  `V20_MONITOR_FIX_STAGING_PROPOSAL.md` (diff, tests, risks, deploy/verify/
  rollback commands, expected one-sample `monitor_restart` on restart).

## 7. Verification commands and limitations

```bash
cd /home/ubuntu/edge-v19
/home/ubuntu/edge/.venv/bin/python tools/v21_breadth.py \
  --json research/external_tech/evidence/v21/breadth_trials.json
/home/ubuntu/edge/.venv/bin/python tools/v21_portfolio.py \
  --json research/external_tech/evidence/v21/portfolio_trials.json
/home/ubuntu/edge/.venv/bin/python tools/v21_reference.py \
  --json research/external_tech/evidence/v21/reference_comparison.json
/home/ubuntu/edge/.venv/bin/python -m pytest \
  tests/test_v21_breadth.py tests/test_v20_research.py -q
# 11 passed (7 new V21 tests + 4 V20 tests)
/usr/bin/python3 tools/v19_forward_monitor.py \
  --json research/external_tech/evidence/v19/forward_status.json \
  --md research/external_tech/evidence/v19/forward_status.md
```

**Limitations (explicit):**

1. T1–T4 were rejected at the pre-registered dev stage; their holdout and
   unseen results were deliberately not computed or used. No rescue tuning was
   attempted.
2. V21 tested four pre-registered hypotheses; multiple comparisons mean even a
   pass would only be a research candidate requiring independent replication,
   never live promotion.
3. Forward book samples are tiny (3–18 closed trades) and not qualification
   evidence; `c2_funding_tailwind`/`c2_short_only` are 0/8 wins and VOL 0/3
   in early forward observation.
4. The V16.7 `20261219T1019Z-24h` FAIL is a monitoring false alert from a
   now-fixed defect; the fix awaits owner-approved staging deployment, and
   restarting the monitor creates a known one-sample `monitor_restart` critical
   event.
5. Temporary market-data caches (`/tmp/ve-qual`, `/tmp/ve-v19`,
   `/tmp/ve-v21-unseen`) are not committed; manifests and audits are committed.
6. No production deployment, no live/real-money order, no strategy/risk/
   `config.yaml`/paper-state change, and no paid model/credit occurred.

## 8. Files and next action

New/changed research artifacts on `research/strategy-v7`:

- `research/external_tech/evidence/v21/V21_PREREGISTRATION.md` (committed
  `7eb85f4`), `unseen_extra_manifest.json` (committed `7eb85f4`)
- `tools/v21_breadth.py`, `tools/v21_portfolio.py`, `tools/v21_reference.py`
- `research/external_tech/evidence/v21/breadth_trials.json`,
  `portfolio_trials.json`, `reference_comparison.json`
- `tests/test_v21_breadth.py`
- refreshed `research/external_tech/evidence/v19/forward_status.json/.md`
- `V21_CONSOLIDATED_REPORT.md`,
  `V20_MONITOR_FIX_STAGING_PROPOSAL.md`, updated `WORK_PROGRESS.md`,
  `FINAL_OWNER_HANDOFF.md`, `FORWARD_PAPER_TRADING_STATUS.md`,
  `docs/recovery/STRATEGY_TRIAL_LEDGER.md`

**Owner decisions requested:** (1) approve or decline the monitor fix staging
deployment in `V20_MONITOR_FIX_STAGING_PROPOSAL.md`; (2) no live promotion or
risk/config change is proposed — paper books continue monitoring.
