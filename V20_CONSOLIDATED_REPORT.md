# VIZHI EDGE — V20 Consolidated Research & Monitoring Report

**Date:** 2026-12-20 (UTC) · **Research branch:** `research/strategy-v7` (base `4f03193`, worktree `/home/ubuntu/edge-v19`)
**Deployed staging:** unchanged `cbf4dee` (`/home/ubuntu/edge`) · **Paper implementation branch:** `research/vol-funding-v1` @ `13fe839` (`/home/ubuntu/edge-vol-funding`)
**V16.7 report branch:** `ops/release-evidence` @ `bfbe9e1` (`/home/ubuntu/edge-report-v16-1`) · **Monitor fix branch:** `fix/v20-monitor-heartbeat-zero` @ `217609c` (`/home/ubuntu/edge-v20-monitor-fix`, not deployed)
**Scope:** research, read-only monitoring and diagnosis only — **no production deployment, no live/real-money order, no strategy/risk/`config.yaml` change to any running engine, no paid model or purchased credit.**

## 0. Verdict summary

| Workstream | Result | Evidence |
|---|---|---|
| 1. V16.7 24h release windows | Two consecutive windows **PASS**: `20261217T1019Z-24h` and `20261218T1019Z-24h`; 97/97 samples, 0 missing/failed/gaps/restarts/duplicates, verify ok, integrity ok, service identity unchanged, host reboot false. Third window `20261219T1019Z-24h` not yet due (timer next `2026-12-20 18:09:52Z`). | `research/external_tech/evidence/releases/v16.7/` on `ops/release-evidence` (`8591454`, `bfbe9e1`) |
| 2. C2 drawdown investigation | Live C2 original drawdown **$74.3525 / 6.945%** (mark-to-market peak $1070.6499 → trough $996.2974) over 2.50 days; 12 closed trades since peak (8 stop-loss, 4 time exits), all SHORT, realised **−$19.9841 / −3.7882 R**; last 8 entries all stopped out; max closed-trade losing streak **4**. Historical 730d baseline max DD **−46.45 R**, max losing streak **26**, 17 runs ≥ 9; unseen pre-2024 baseline max DD **−39.45 R**, max losing streak **29**, 32 runs ≥ 9. **No defect, no rule/filter/risk change.** | `research/external_tech/evidence/v20/c2_drawdown_investigation.json/.md` |
| 3. V20 unseen validation (pre-2024, 8 pairs) | Adapter reproduced committed 730d baseline **850/850** (0 mismatches). **V20-C2-E1 PASS** (n=1833, +0.0724 R, PF 1.118); **V20-C2-E2 PASS** (n=657, +0.1137 R, PF 1.192); **V20-C2-E3 PASS** (n=589, +0.0736 R, PF 1.122); **V20-C2-E4 FAIL** (range-only n=567, +0.0651 R, PF 1.106, does not beat unseen baseline +0.0724 R). No new strategy promoted; E4 rejected. | `research/external_tech/evidence/v20/V20_PREREGISTRATION.md`, `c2_unseen_validation.json` |
| 4. Forward paper monitoring | Snapshot 2026-12-20 14:34Z: all 8 services active; monitor heartbeat 14:34:27Z (468 samples, 0 critical/missed, no restart). `c2_original` 4053 cycles/equity 996.2974; `c2_ft` 1569/959.2511; `c2_short` 1568/959.2575; `vol_funding` 1250/984.5757. Staging Adaptive 11 closed −0.9903; Gold user2/3 one XAU short each, cumulative equity 100.0110. | `research/external_tech/evidence/v19/forward_status.json/.md` |
| 5. VOL single degraded cycle | One cycle degraded at `2026-12-19T20:00:10Z` with `ATOM/USDT:USDT: invalid OHLCV`; next cycle `20:05:11Z` ok; no state loss, cycles continued; `funding_unresolved=0`; message retained in `state.errors`; no code/service change. | `vol-fund-paper/state.json`, `journalctl -u vizhi-vol-fund-paper` |
| 6. Monitor false-alert root cause | One-sample `customer_heartbeat` alert at `2026-12-19T16:49:26Z` caused by `(age_s or 1e9)` treating `age_s == 0.0` as missing; next sample 17:04Z ok, no restarts. Fixed in separate worktree/branch with regression tests; **not deployed**. | `/home/ubuntu/edge-v20-monitor-fix`, `fix/v20-monitor-heartbeat-zero` @ `217609c`; `tests/test_v20_monitor_heartbeat_zero.py` |
| 7. Tests | `tests/test_v20_research.py` + V19 QA/policy targeted suite: **25 passed**; monitor-fix targeted suite: **57 passed**; V16.7 PASS reports verify ok. | exact commands in §6 |

**No strategy is qualified or promoted.** The 100-closed-trade forward floor is unmet for every crypto book. All changes are research/fix branches or read-only evidence; deployed staging remains `cbf4dee`.

---

## 1. V16.7 24-hour release verification

Report worktree `/home/ubuntu/edge-report-v16-1`, branch `ops/release-evidence`. The historical first window `20261215T1757Z-24h` remains **FAIL** (bookkeeping: baseline C2 continuity missing; runtime green; fixed fail-closed in `3737743`) and is not re-labelled.

| Window | Verdict | Samples | Gaps / restarts / duplicates | Verify | Integrity | C2 in window |
|---|---|---|---:|---|---|---|
| `20261217T1019Z-24h` | **PASS** | 97/97 matched, 0 missing, 0 failed | 0 / none / 0 | ok, critical `[]` | ok, 0 FK violations | 1035.7966 → 1021.2522 (**−14.5444**), max DD 2.187%, 288 snapshots, 4 open at close |
| `20261218T1019Z-24h` | **PASS** | 97/97 matched, 0 missing, 0 failed | 0 / none / 0 | ok, critical `[]` | ok, 0 FK violations | 1021.2522 → 996.2974 (**−24.9548**), max DD 2.505%, 288 snapshots, 0 open at close |

- Both windows: observation duration complete, service identity changes none, host reboot `False`, collector runs 4/bad 0, financial fingerprint changed only expected growing fields (`paper_funding_rows`, `paper_funding_rows_distinct`, `paper_funding_total`).
- Staging paper in both windows: Adaptive 0 closed/equity 99.1109 unchanged; Gold users 2/3 0 closed, 1 open each; funding accrual only in second window (+0.0051 each).
- Report commits pushed: `8591454` (`20261217T1019Z-24h`) and `bfbe9e1` (`20261218T1019Z-24h`); remote verified `bfbe9e15c59407eb9be9d537218b651b7cab4e0a`.
- Third window `20261219T1019Z-24h` is not yet due: `vizhi-v16-1-report.timer` next elapse **2026-12-20 18:09:52Z** (last run 2026-12-19 18:08:58Z). It is **pending, not verified here**.

## 2. C2 drawdown investigation (descriptive, no rule change)

Tool: `tools/v20_c2_drawdown.py` (read-only on `/home/ubuntu/c2-paper/state.json` and `events.jsonl`, plus committed `evidence/strategy/c2_variants.json` and V20 unseen output). Evidence: `evidence/v20/c2_drawdown_investigation.json/.md`.

### 2.1 Live C2 original

- **Peak:** equity **1070.6499** at `2026-12-16T16:01:51Z` (mark-to-market with open positions' unrealised P&L).
- **Trough:** equity **996.2974** at `2026-12-19T04:03:42Z`; current/as-of same (0 open positions).
- **Peak→trough drawdown:** **$74.3525 / 6.945%**, duration **2.501 days**; trough→as-of 1.436 days, not recovered.
- **Closed trades since peak:** 12, all SHORT; **8 Stop Loss + 4 Time**; realised sum **−$19.9841 / −3.7882 R**. The balance of the peak-to-trough move is mark-to-market giveback of unrealised gains that existed at the peak (peak equity was not all realised cash).
- **Losing sequence:** max consecutive losing closed trades **4** (two runs of 4); 9 losses / 9 wins overall (50% win rate). The last **8 entries** by entry time (ADA, BNB, BTC, DOGE, XRP, DOGE, XRP, BNB, 2026-12-15→2026-12-18) all ended at stop-loss. The earlier shorthand "9 consecutive stop-losses" was imprecise: the 9th loss is the earlier ETH stop on 2026-12-09, and the closed-trade sequence includes a SOL time-exit win between the two 4-loss runs.
- **Attribution:** all 12 drawdown-window trades SHORT; short adverse move (exit/entry − 1) min −5.87%, max +3.90%, mean +0.94%; funding slightly positive on aggregate, fees normal. By pair: BNB 3 trades −$5.48 / −1.04 R; DOGE 3 −$2.73 / −0.52 R; XRP 3 −$7.72 / −1.51 R; ADA 1 −$5.35 / −1.02 R; BTC 1 −$5.38 / −1.02 R; SOL 1 +$6.68 / +1.32 R.
- **Context:** the stop-outs coincide with a broad crypto rally against short positions; stops were hit at the frozen 1.5×ATR distance, no gap-through anomalies or engine errors (`state.errors=[]`, 0 open, health ok). No new C2 entries since `2026-12-19T04:00Z`; last processed bar `2026-12-20 08:00Z`; 71 historical `max_open` rejections and no filtered events in this window.

### 2.2 Historical / unseen comparison

| Series | n | Exp R | Max DD R | Max losing streak | Runs ≥ 9 | Worst 3d R | Worst 7d R |
|---|---:|---:|---:|---:|---:|---:|---:|
| Live C2 (all closed) | 18 | — | −6.945% mark-to-market (~−14.5R of ~$5.13 risk) | **4** | 0 | — | — |
| 730d baseline (committed) | 850 | +0.0634 | **−46.45** | **26** | **17** | −12.31 | −15.56 |
| 365d baseline subset | 391 | +0.1255 | −46.45 | 26 | 5 | −9.25 | −15.56 |
| Unseen pre-2024 baseline (V20-E1) | 1833 | +0.0724 | **−39.45** | **29** | **32** | −14.17 | −16.34 |

The live drawdown is within the frozen rule's historical distribution; the current sample is tiny (18 closed trades) and this analysis is descriptive, not a claim about future recovery or a reason to change filters, risk fraction, `MAX_OPEN` or exits. **No rule/filter/risk change made or proposed.**

### 2.3 Other JSON paper books (closed trades only)

| Book | Equity | Closed | Closed R | Closed net P&L | Funding | Fees | All stops | Sides |
|---|---:|---:|---:|---:|---:|---:|---|---|
| `c2_funding_tailwind` | 959.2511 | 8 | −8.2069 | −$40.7490 | +$0.2659 | $1.2928 | yes | all SHORT |
| `c2_short_only` | 959.2575 | 8 | −8.2068 | −$40.7426 | +$0.2657 | $1.2923 | yes | all SHORT |
| `vol_funding_tailwind` | 984.5757 | 3 | −3.0921 | −$15.4243 | +$0.0236 | $0.4829 | yes | all SHORT |

## 3. V20 pre-registered unseen validation

Pre-registration: `research/external_tech/evidence/v20/V20_PREREGISTRATION.md` (fixed before the unseen run). Data: V19 unseen keyless public Binance USD-M 1h candles + settled funding, 8 core pairs, **period ends exclusive 2024-12-14 00:00Z**; max unseen candle ms `1734130800000` < V18 min `1734206400000`, **0 overlapping bars**; funding coverage 1.000 for all 8 pairs. Costs/execution and indicators are the frozen C2 convention; no parameter tuning. Adapter check: recomputed 730d baseline **850 trades = committed 850, mismatches 0, ok true** before reading unseen results.

Command:
```
/home/ubuntu/edge/.venv/bin/python tools/v20_c2_unseen.py \
  --manifest research/external_tech/evidence/v19/unseen_data_manifest.json \
  --json research/external_tech/evidence/v20/c2_unseen_validation.json
```

| Trial | Rule | n | Win % | Exp R | PF | Total R | Max DD R | Gate | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|---|
| **V20-C2-E1** | frozen C2 trend-pullback baseline on unseen data | 1833 | 36.7 | **+0.0724** | **1.118** | +132.67 | −39.59 | n≥40, exp>0, PF≥1.10, year share 5/6 = 0.833 ≥ 0.60 | **PASS** |
| **V20-C2-E2** | C2 + funding tailwind (`carry ≥ +0.00005`, 0.5 bp, fail closed) | 657 | 37.6 | **+0.1137** | **1.192** | +74.72 | −22.91 | all E1 gates + beats unseen baseline expectancy | **PASS** |
| **V20-C2-E3** | C2 + short-only funding tailwind | 589 | 36.8 | **+0.0736** | **1.122** | +43.32 | −32.89 | all E1 gates + beats unseen baseline expectancy | **PASS** |
| **V20-C2-E4** | C2 only when causal BTC context is `range` (exploratory) | 567 | 36.0 | +0.0651 | 1.106 | +36.89 | −26.50 | all E1 gates true, but exp 0.0651 ≤ baseline 0.0724 | **FAIL** |

Key detail:
- **E1 years:** 2019 n6 −0.183; 2020 n283 +0.0847; 2021 n384 +0.1289; 2022 n409 +0.0055; 2023 n367 +0.0482; 2024 n384 +0.1052 (5/6 year buckets positive). Side: LONG +0.1388 (939), SHORT +0.0027 (894). BTC trend: bull +0.1825 (704), range +0.0651 (567), bear −0.0582 (562). Pair negatives: BTC −0.0776, ETH −0.0695; ADA +0.2669, BNB +0.1646, SOL +0.2139.
- **E2 years:** 2019 n4 −0.0236 (excluded, n<5); 2020 n91 −0.0520; 2021 n130 +0.1845; 2022 n162 +0.1953; 2023 n121 +0.0488; 2024 n149 +0.1208 (4/5 year buckets positive, positive share 0.80). Side: LONG +0.4617 (68), SHORT +0.0736 (589). Pair negatives: ETH −0.2816, LTC −0.2539. Vol buckets: high −0.1493, mid +0.0931, low +0.4256.
- **E3 years:** 2019 n4 −0.0236 (excluded, n<5); 2020 n71 −0.2373; 2021 n124 +0.1570; 2022 n142 +0.2284; 2023 n111 +0.0214; 2024 n137 +0.0437 (4/5 year buckets positive, positive share 0.80). Pair negatives: ETH −0.2800, LTC −0.2437. Vol buckets: high −0.2137, mid +0.0845, low +0.3867.
- **E4:** in-sample 730d range cut was +0.1935 R vs baseline +0.0634 R, but on genuinely unseen data range-only was **+0.0651 R**, below unseen baseline **+0.0724 R** — an in-sample artefact by the pre-registered gate. **REJECTED_OOS**; no rescue tuning.

Interpretation limits: E1/E2/E3 validate frozen rules on one pre-2024 8-pair era; E2/E3 have negative 2020 and negative ETH/LTC cuts; E2 LONG n=68 is small. No paper/live rule, threshold or allocation is changed by these results.

## 4. Forward paper monitoring (snapshot 2026-12-20 14:34Z)

Authoritative files: `research/external_tech/evidence/v19/forward_status.json/.md` (refreshed via `tools/v19_forward_monitor.py`). All eight services active: `vizhi-staging-engine`, `vizhi-staging-web`, `vizhi-c2-paper`, `vizhi-c2-ft-paper`, `vizhi-c2-short-paper`, `vizhi-vol-fund-paper`, `vizhi-stability-monitor`, `vizhi-collector`; timer `vizhi-v16-1-report.timer` active. Monitor heartbeat `2026-12-20T14:34:27Z`: ok, 468 samples, critical `[]`, missed_samples 0, restart_detected false, gap 898.9 s.

| Book | Unit | Status | Cycles | Equity | Return % | Realised | Unrealised | Open | Closed | PF | Accepted | Rejected |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| c2_original | vizhi-c2-paper | running | 4053 | 996.2974 | −0.3703 | −3.7025 | 0.0000 | 0 | 18 | 0.922 | 18 | 71 |
| c2_funding_tailwind | vizhi-c2-ft-paper | running | 1569 | 959.2511 | −4.0749 | −40.7490 | 0.0000 | 0 | 8 | 0.0 | 8 | 12 |
| c2_short_only | vizhi-c2-short-paper | running | 1568 | 959.2575 | −4.0742 | −40.7426 | 0.0000 | 0 | 8 | 0.0 | 8 | 12 |
| vol_funding_tailwind | vizhi-vol-fund-paper | running | 1250 | 984.5757 | −1.5424 | −15.4243 | −0.0000 | 0 | 3 | 0.0 | 3 | 2 |

- All four JSON books: health ok, 0 open positions, no unresolved funding; `vol_funding` health/cycles current and recovered from the single degraded cycle below.
- Staging paper (read-only DB): Adaptive 11 closed −0.9903 (3 wins, fees 0.5046), 11 accepted / 31 rejected `SAME_SIDE_CAP (2)`; Gold user2/user3 each one XAU short open, cumulative equity 100.0110 (funding +0.0110 each); heartbeat `2026-12-20T14:34:06Z`; pairs_meta eligible 500 / scanned 547; **unrealised P&L is null** because staging DB stores no live mark feed — not fabricated.
- Monitor alert history: `2026-12-17T06:49:34Z` host `unattended-upgrades`/needrestart restart of all 8 services (no reboot, state persisted); `2026-12-19T16:49:26Z` one-sample `customer_heartbeat` false alert (root cause and fix in §5).

## 5. VOL degraded cycle and monitor false-alert fix

### 5.1 VOL paper engine single degraded cycle
- `journalctl -u vizhi-vol-fund-paper` shows `status=degraded` at `2026-12-19T20:00:10Z`, `status=ok` at `2026-12-19T19:55:10Z` before and `20:05:11Z` after; same PID (no restart).
- `/home/ubuntu/vol-fund-paper/state.json` `errors` retains `ATOM/USDT:USDT: invalid OHLCV`; cycles continued (1248 at snapshot → 1250), 0 open/3 closed, `funding_unresolved=0`, health ok at snapshot. `_closed_bars` fails closed on malformed/non-increasing candle data; the next cycle fetched a valid feed. No state loss, no trade/accounting impact, no code or service change. Disclosed as a transient data-quality glitch; root cause is upstream malformed OHLCV for ATOM, not the strategy rule.

### 5.2 Monitor one-sample false alert
- Monitor sample at `2026-12-19T16:49:26Z` had `critical=['customer_heartbeat']`, `heartbeat_age_s=0.0`, status docs ages `0.0, 0.0, 76.2`, `missing=[]`. The next sample `17:04:27Z` was ok (`age_s=79.0`, `critical=[]`), no service restarts.
- Root cause in `/home/ubuntu/edge/tools/staging_verify.py`: `all((d['age_s'] or 1e9) <= 180 for d in docs)` treated a valid `age_s == 0.0` (same-tick write) as falsy/missing. Confirmed defect in monitoring logic, not in the engine.
- Fixed in separate worktree `/home/ubuntu/edge-v20-monitor-fix`, branch `fix/v20-monitor-heartbeat-zero` @ `217609c` (pushed; **not deployed**): helper `age_within(age, limit=180)` returns `age is not None and age <= limit`; used for both top-level heartbeat and customer heartbeat. Regression tests `tests/test_v20_monitor_heartbeat_zero.py` (3 tests) + `tests/test_v16_3_settlement_sync.py` + `tests/test_v16_2_missing_evidence.py`: **57 passed**. Deployed staging/monitor remain `cbf4dee`.

## 6. Commands, tests and reproducibility

```
# V20 unseen validation (adapter + E1-E4)
/home/ubuntu/edge/.venv/bin/python tools/v20_c2_unseen.py \
  --manifest research/external_tech/evidence/v19/unseen_data_manifest.json \
  --json research/external_tech/evidence/v20/c2_unseen_validation.json

# C2 drawdown evidence
/usr/bin/python3 tools/v20_c2_drawdown.py \
  --json research/external_tech/evidence/v20/c2_drawdown_investigation.json \
  --md research/external_tech/evidence/v20/c2_drawdown_investigation.md

# Forward monitoring snapshot
/usr/bin/python3 tools/v19_forward_monitor.py \
  --json research/external_tech/evidence/v19/forward_status.json \
  --md research/external_tech/evidence/v19/forward_status.md

# Research + prior targeted tests (25 passed)
/home/ubuntu/edge/.venv/bin/python -m pytest -q --disable-warnings \
  tests/test_v20_research.py tests/test_v19_playwright_qa_regressions.py \
  tests/test_freepi_audit_policy.py

# Monitor false-alert fix tests in separate worktree (57 passed)
cd /home/ubuntu/edge-v20-monitor-fix && /home/ubuntu/edge/.venv/bin/python -m pytest -q --disable-warnings \
  tests/test_v20_monitor_heartbeat_zero.py tests/test_v16_3_settlement_sync.py \
  tests/test_v16_2_missing_evidence.py
```

- New tests in V20: `tests/test_v20_research.py` (4 tests: streak/drawdown/rolling-worst helpers, V20 gates/verdicts, stats/year buckets).
- Monitor fix tests: 3 new + 54 existing targeted = 57 passed.
- No new Free Pi model calls or credits were used in V20; strict allowlist and purchased `credit_usd=0` unchanged.
- No changes to `core/`, frozen strategies, risk limits, `config.yaml`, deployed engine, paper state, or production services.

## 7. Remaining limitations / non-claims
- **No strategy qualified/promoted.** Forward samples are tiny (C2 original 18 closed; C2 FT/short 8 each; VOL 3); the 100-closed-trade forward floor is far away. Forward results are observations, not qualification.
- C2 drawdown investigation is descriptive and read-only; historical max-DD/losing-streak comparison shows current drawdown is within the frozen rule's historical distribution, but does not predict recovery and does not justify filter/risk changes.
- V20 unseen validation is one pre-2024 8-pair era; E2/E3 have negative 2020 and negative ETH/LTC cuts; E2 LONG n=68 is small; E4 range-only failed unseen OOS and is rejected. No subgroup was promoted.
- Third V16.7 window `20261219T1019Z-24h` is due `2026-12-20 18:09:52Z` and was not yet available at report time; not verified here.
- VOL had one degraded cycle (`ATOM/USDT:USDT: invalid OHLCV`, `2026-12-19T20:00:10Z`); it recovered next cycle with no state/trade loss, and no code change was made.
- Monitor false-alert fix `217609c` is pushed on a separate branch and **not deployed** to the running monitor; deployed monitor remains `cbf4dee`.
- Staging paper unrealised P&L is null (no mark feed in DB); not fabricated.
- Host maintenance restart of 2026-12-17T06:49Z remains an environmental risk disclosed in V19; no reboot and state persisted.
- No production deployment, no live exchange key/order, no real-money execution, no paid AI usage, no risk/config/strategy change.

## 8. Evidence index
- V20: `research/external_tech/evidence/v20/V20_PREREGISTRATION.md`, `c2_unseen_validation.json`, `c2_drawdown_investigation.json/.md`; tools `tools/v20_c2_unseen.py`, `tools/v20_c2_drawdown.py`; tests `tests/test_v20_research.py`.
- V16.7 PASS reports: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.7/20261217T1019Z-24h/` and `.../20261218T1019Z-24h/` (`REPORT.md`, `summary.json`, `raw_monitor.jsonl`); commits `8591454`, `bfbe9e1` on `ops/release-evidence`.
- Forward snapshot: `research/external_tech/evidence/v19/forward_status.json/.md`; monitor heartbeat `/home/ubuntu/edge-staging/evidence/v16-7/stability/monitor_heartbeat.json`; alerts `.../ALERTS.log`.
- Monitor fix branch: `/home/ubuntu/edge-v20-monitor-fix` (`fix/v20-monitor-heartbeat-zero` @ `217609c`, pushed); files `tools/staging_verify.py`, `tests/test_v20_monitor_heartbeat_zero.py`.
- Live states (read-only): `/home/ubuntu/c2-paper/state.json`, `/home/ubuntu/c2-ft-paper/state.json`, `/home/ubuntu/c2-short-paper/state.json`, `/home/ubuntu/vol-fund-paper/state.json`.
- Prior V19/V16.7 evidence remains under `research/external_tech/evidence/v19/` and `/home/ubuntu/edge-report-v16-1/`; no historical report or baseline was altered.
