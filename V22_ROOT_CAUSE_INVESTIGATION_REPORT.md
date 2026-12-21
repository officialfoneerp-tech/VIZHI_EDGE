# VIZHI EDGE — V22 Root-Cause Investigation Report (V1–V21)

**Date:** 2026-12-21 (UTC) · **Branch:** `research/v22-root-cause` · **Worktree:** `/home/ubuntu/edge-v22`
**Base:** `a82c162eff838e3fdc16508b31aaa47abafcbe47` (V21 consolidated work)
**Scope:** evidence-driven root-cause investigation of V1–V21 and the live paper
books. **No strategy, risk, `config.yaml`, paper-state or service change was
made; production and real-money trading remain disabled.**

## 0. Verdict

| Question | Verdict | Strongest evidence |
|---|---|---|
| Is the forward paper underperformance caused by an engine/indicator/parity bug? | **NO** — exact parity on all closed C2/VOL trades. | `FORWARD_PARITY_V22.md`: c2_original 18/18, c2_ft 8/8, c2_short 8/8, vol_funding 3/3 indicator/signal/ATR/funding/exit matches; filtered funding events 11/11 recomputed and rejected. |
| Is it caused by execution artifacts (slippage, gap-through, intrabar ordering)? | **NO for the observed sample** — stop losses were genuine market touches. | `FORWARD_TRADE_REPLAY_V22.md`: 48 closed forward trades replayed, 0 errors; mainnet C2/VOL 28/28 stop losses touched stop first; 0 ambiguous 1m bars; 0 gap-through; 9 time exits never touched stop/target; median entry delay 128.5 s, median entry vs 1m open 0.006 R. |
| Is it caused by data gaps or funding accounting? | **NO** — Binance USD-M data complete; funding reconciles. | `DATA_QUALITY_AUDIT_V22.md`: 19/19 Binance pairs, 146,408 1m + 9,739 4h bars, 0 missing/duplicates/OHLC violations; 37 trades funding max abs diff 4.7e-05 USD, 0 >1e-4; all four books `funding_unresolved=0`. |
| What explains the losses? | **Adverse regime for short-only exposure plus small-sample noise.** | `ROOT_CAUSE_EVIDENCE_MATRIX_V22.md` MB-01/MB-02/SU-01–SU-03: broad crypto rally (BTC +8.93 %, ETH +17.61 %) while all 37 closed C2/VOL trades were SHORT; historical edge is short/regime-concentrated and selected through many trials. |
| Is there a confirmed defect? | **Yes, but staging-specific and monitoring-only.** | CD-01 staging uses Binance Futures testnet market data (11/11 testnet replay match, 10/11 mainnet; AVAX trade #2 flips TP→SL); CD-02 monitor `age_s=0.0` false alert (fix branch not deployed); CD-03 staging has no live mark feed (unrealised P&L null). |
| Are any strategies qualified? | **NO** — 100-closed-trade forward floor unmet for every crypto book (37 total closed across four books). | `forward_paper_snapshot.json`; `V22_MASTER_IMPROVEMENT_PLAN.md` §4. |

**One-line root cause:** the historical edge is real but modest,
regime-dependent and multiple-tested; the forward window was a broad rally
against all-short signals, and the 3–18-trade samples are far too small to
distinguish decay from normal variation. No engine or data defect explains the
forward paper losses. The only confirmed open defects affect staging evidence
quality and monitoring, not the frozen mainnet paper books.

## 1. Investigation scope and method

1. **Audit every prior strategy/experiment/rejection** before proposing
   anything. `tools/v22_audit_register.py` parsed 103 experiment/trial rows
   from the committed ledgers into **13 deduplicated families** and hashed
   **309 committed source files** (`AUDIT_REGISTER_V22.md`,
   `audit_register.json`). No new strategy version or trial was run.
2. **External research** (`EXTERNAL_RESEARCH_V22.md`, R1–R25) covering
   backtest overfitting/DSR/multiple testing, crypto momentum/carry/regimes,
   microstructure/execution/data quality, Binance/Gate fee and funding
   formulas, stops/risk/OSS engines, with URL, methodology, data, findings and
   limitations for each source.
3. **Fresh keyless public data** for all 19 forward-traded pairs: Binance
   USD-M 1m/4h/settled funding and Gate 1m/4h/funding where available
   (`tools/v22_download_market_data.py`; `data/dataset_manifest.json`,
   `data/trade_inventory.json`). Hashes recorded; raw caches stay in
   `/tmp/ve-v22` and are not committed.
4. **Read-only paper snapshot** of the four JSON books
   (`forward_paper_snapshot.json`): health, state, closed trades, equity
   history, events, processed bars. No state was modified.
5. **1m replay of every closed forward trade** (`tools/v22_replay_forward_trades.py`):
   first touch, gap-through, entry delay, MFE/MAE, exit vs stop.
6. **Exact parity check** (`tools/v22_parity_analysis.py`): reconstructed live
   signal bars with the exact frozen functions from
   `regime_framework`/`vol_funding_paper_engine` on fresh 4h data with 480-bar
   warm-up; compared live trades with the frozen next-open simulator and a
   live-entry-price simulator separately.
7. **Staging testnet audit** (`tools/v22_staging_testnet_audit.py`): replayed
   all 11 closed staging adaptive trades on testnet and mainnet 1m data.
8. **Data-quality audit** (`tools/v22_data_quality_audit.py`): coverage,
   gaps, zero-volume, OHLC integrity, cross-venue deviations, funding
   reconciliation.
9. **Root-cause evidence matrix** (`tools/v22_build_root_cause_matrix.py`):
   23 rows in five categories with exact metrics and evidence links.

## 2. Evidence inventory

| Artifact | Purpose | Key result |
|---|---|---|
| `research/external_tech/evidence/v22/AUDIT_REGISTER_V22.md/.json` | Deduplicated V1–V21 register | 103 rows → 13 families; 309 source hashes; rejected families and binding rejections recorded. |
| `research/external_tech/evidence/v22/EXTERNAL_RESEARCH_V22.md` | External literature/official docs | R1–R25; DSR/PBO/multiple-testing, regime/carry/momentum, execution/data-quality, fee/funding formulas, stops/risk/OSS. |
| `research/external_tech/evidence/v22/data/dataset_manifest.json` | Downloaded data manifest | 19/19 Binance pairs complete; Gate partial (12 pairs 1m / 17 pairs 4h); 10 Gate errors documented, no silent fallback. |
| `research/external_tech/evidence/v22/data/trade_inventory.json` | Forward trade inventory | 37 C2/VOL trades + 11 staging adaptive trades. |
| `research/external_tech/evidence/v22/DATA_QUALITY_AUDIT_V22.md/.json` | Data quality & reconciliation | Binance 0 missing/duplicates/OHLC violations; Gate zero-volume bars and 10k cap; cross-venue median abs close dev 0.56–20.39 bp; funding max diff 4.7e-05 USD. |
| `research/external_tech/evidence/v22/FORWARD_TRADE_REPLAY_V22.md/.json` | 1m replay | 48 trades, 0 errors; mainnet stops 28/28 first touch; 0 gap-through; 0 ambiguous bars; MFE 0.6797 R / MAE −1.1966 R. |
| `research/external_tech/evidence/v22/FORWARD_PARITY_V22.md/.json` | Live vs frozen parity | C2 18/18 + 8/8 + 8/8; VOL 3/3; filtered events 11/11. |
| `research/external_tech/evidence/v22/STAGING_TESTNET_AUDIT_V22.md/.json` | Staging feed audit | 11/11 testnet match; 10/11 mainnet match; AVAX #2 TP→SL; staging net −$0.9903, fees $0.5046. |
| `research/external_tech/evidence/v22/ROOT_CAUSE_EVIDENCE_MATRIX_V22.md/.json` | Root-cause matrix | 23 rows: 3 confirmed defects, 5 confirmed clean, 4 statistical uncertainty, 3 market behaviour, 8 unverified hypotheses. |
| `research/external_tech/evidence/v22/forward_paper_snapshot.json` | Read-only paper snapshot | All four books healthy, 0 open, `funding_unresolved=0`. |
| `research/external_tech/evidence/v19/forward_status.json/.md` | Refreshed read-only monitor | Snapshot 2026-12-21 05:49Z; all 8 services + report timer active; staging heartbeat fresh. |

## 3. Findings by category

### 3.1 Confirmed defects (staging/monitoring only)

- **CD-01 — Staging adaptive paper trades use Binance Futures testnet
  (sandbox) market data, not mainnet.** `/home/ubuntu/edge-staging/config.yaml`
  has `use_testnet: true` and no `demo_api_url`; CCXT `set_sandbox_mode(True)`
  is logged as `Enabled binance Sandbox / Testnet mode.` All 11 closed staging
  adaptive trades replay on testnet **11/11** and on mainnet **10/11**. Trade
  #2 AVAX is the clean proof: testnet fill-bar high 5.7170 < stop 5.72419 and
  testnet next-bar low 5.1000 hits TP 5.323907 (+2.55 R); mainnet fill-bar
  high 5.7280 ≥ stop stops it out (−1 R) and mainnet next-bar low 5.6040 never
  reaches TP. Staging paper P&L is an operations smoke-test only and must not
  be used as strategy evidence or compared with the mainnet C2/VOL books.
  This applies to all staging strategies (adaptive, supply_demand, gold_oil),
  not just adaptive.
- **CD-02 — Monitor heartbeat false alert.** `(d['age_s'] or 1e9) <= 180`
  treats a valid `age_s=0.0` as missing. Reproduced as the sole cause of the
  V16.7 `20261219T1019Z-24h` FAIL. Fix branch
  `fix/v20-monitor-heartbeat-zero` @ `217609c` adds `age_within()` plus 3
  regression tests (targeted suite 57 passed, 2 warnings). **Not deployed**;
  owner approval required.
- **CD-03 — Staging DB has no live mark feed.** Users 2/3 each hold one
  XAU/USDT SHORT open since 2026-12-10 20:00Z; staging unrealised P&L is
  reported `null` and XAU marks are unavailable. Do not treat staging
  unrealised P&L as a risk number; no mark was fabricated.

### 3.2 Confirmed clean / ruled out

- **CR-01 exact parity.** Live C2/VOL indicator values, signal bar/side, ATR
  stop distance, funding gate and exit reason/bar all match the frozen
  historical functions on fresh data. Filtered funding-headwind events (11 per
  C2 FT/short book) recompute exactly and are correctly rejected.
- **CR-02 execution model.** 1m replay: all 28 mainnet C2/VOL stop losses hit
  stop first; all 9 C2 time exits never touched stop/target; 0 ambiguous bars;
  0 gap-through-stop; median entry delay 128.5 s and median entry vs 1m open
  0.006 R. Entry/stop mechanics did not cause the losses.
- **CR-03 data/funding.** Binance USD-M is complete and reconciles; Gate has
  documented venue/API limits (4,167 1m + 8 4h zero-volume bars, 10 manifest
  errors, 10k-point recent 1m cap, thin-alt deviations up to 119 bp). Use
  Binance USD-M as primary evidence feed and never silently fall back across
  venues.
- **CR-04 healthy runtime.** Four mainnet JSON books healthy, 0 open,
  `funding_unresolved=0`; c2_original 4,232 cycles/18 closed, c2_ft 1,748/8,
  c2_short 1,747/8, vol_funding 1,429/3 at snapshot. No operational failure.
- **CR-05 prior defects closed.** D1–D18 (defect ledger) and RC-1..RC-5 (V16
  root-cause analysis) are fixed and tested; historical FAILs are preserved.

### 3.3 Statistical uncertainty

- **SU-01 insufficient sample.** 18 + 8 + 8 + 3 = 37 closed mainnet trades
  versus the 100-closed-trade qualification floor; no book is qualified.
  Staging adaptive 11 closed trades are testnet and excluded from mainnet
  evidence.
- **SU-02 selection/multiple-testing risk.** 103 recorded ledger entries across
  13 families; C2 730d +0.0634 R PF 1.101, C2 FT 730d +0.2647 R PF 1.456
  (post-hoc threshold), unseen +0.1137 R; C2 short 730d +0.3240 R PF 1.576,
  unseen +0.0736 R; VOL 730d +0.4483 R PF 1.978, unseen +0.1408 R; Adaptive
  730d +0.094 R PF 1.12, 3/4 folds negative, 6/22 months positive. DSR and
  multiple-testing corrections imply a high hurdle after this many trials.
- **SU-03 forward losses are small-sample variation.** c2_original −0.37 %
  (sumR −0.5185, PF 0.922, MTM maxDD 6.9446 %); c2_ft −4.07 % (sumR −8.2069,
  8/8 SL); c2_short −4.07 % (sumR −8.2068, 8/8 SL); vol_funding −1.54 %
  (sumR −3.0921, 3/3 SL). Historical 730d maxDD/streak: C2 −45.40 R/26,
  C2 FT −16.48 R/11, C2 short −13.94 R/10, VOL −15.75 R/7. No sequential
  degradation test triggered.
- **SU-04 costs secondary.** Gross price moves dominate: c2_ft gross
  −$39.7216 vs cost $1.2928 and funding +$0.2659; VOL gross −$14.9650 vs cost
  $0.4829. Funding/fee accounting is not the cause.

### 3.4 Market behaviour

- **MB-01 broad rally against all-short signals.** 2026-12-06 to 2026-12-21:
  BTC +8.93 % (max +18.68 %), ETH +17.61 % (max +19.65 %), SOL +5.76 %,
  BNB +6.51 %, XRP +7.16 %, DOGE +12.64 %, ADA +5.07 %. All 37 closed C2/VOL
  trades were SHORT. Early C2 original shorts (Dec 6–13) were time exits
  +0.5 to +1.5 R; Dec 15–19 entries stopped out; c2_ft/c2_short started Dec 15
  and went 0/8; VOL started Dec 16 and went 0/3.
- **MB-02 regime-concentrated historical edge.** C2 FT 730d LONG −0.290 R
  (31 trades) vs SHORT +0.324 R (290); VOL 730d LONG −0.0899 R vs SHORT
  +0.4941 R; Adaptive 365d +71.52 R with June 2026 +54.20 R (75.8 %); c2_ft
  vs c2_short daily-R correlation 0.963. Treat the edge as conditional and
  regime-dependent, not an unconditional return.
- **MB-03 paper execution followed rules.** Mainnet stop losses touched stop
  first; time exits never touched stop/target; staging SWARMS stop-on-fill-bar
  is the known conservative same-bar rule.

### 3.5 Unverified hypotheses (no rule change allowed)

UH-01 structural decay (unverified, n=37 vs 100 floor); UH-02 short-only/
funding-tailwind overfit to 2024–2026 short regime or 0.5 bp threshold;
UH-03 testnet divergence on other staging strategies (only adaptive audited);
UH-04 live execution latency/slippage/funding (no live evidence, live trading
prohibited); UH-05 cross-venue/data-vendor differences; UH-06 diversification
from Adaptive/Gold/Oil/portfolio controls (prior trials failed or small n);
UH-07 ledger may undercount actual trials; UH-08 4h historical simulations
cannot resolve intrabar stop/target ordering (1m validation available only for
recent forward trades).

## 4. Forward paper status (read-only snapshot)

| Book | Closed | Side split | Reasons | Sum R | Equity | Return % | MTM maxDD % | Gross / cost / funding / net USD |
|---|---:|---|---|---:|---:|---:|---:|---|
| c2_original | 18 | 18 SHORT | 9 Time / 9 SL | −0.5185 | 996.2974 | −0.3703 | 6.9446 | −1.6161 / 2.5818 / +0.4950 / −3.7025 |
| c2_funding_tailwind | 8 | 8 SHORT | 8 SL | −8.2069 | 959.2511 | −4.0749 | 4.6071 | −39.7216 / 1.2928 / +0.2659 / −40.7490 |
| c2_short_only | 8 | 8 SHORT | 8 SL | −8.2068 | 959.2575 | −4.0742 | 4.5948 | −39.7159 / 1.2923 / +0.2657 / −40.7426 |
| vol_funding_tailwind | 3 | 3 SHORT | 3 SL | −3.0921 | 984.5757 | −1.5424 | 1.7102 | −14.9650 / 0.4829 / +0.0236 / −15.4243 |

All four books: health ok, 0 open, `funding_unresolved=0`. Staging adaptive:
11 closed, 3 TP / 8 SL, net −$0.9903, fees $0.5046, heartbeat fresh
(2026-12-21 05:49Z); XAU users 2/3 still open, unrealised P&L null. All 8
services plus the report timer are active. No book is qualified.

## 5. Verification commands

```bash
cd /home/ubuntu/edge-v22
python3 tools/v22_audit_register.py
python3 tools/v22_download_market_data.py
python3 tools/v22_data_quality_audit.py
python3 tools/v22_replay_forward_trades.py
python3 tools/v22_parity_analysis.py
python3 tools/v22_staging_testnet_audit.py
python3 tools/v22_build_root_cause_matrix.py
/usr/bin/python3 tools/v19_forward_monitor.py \
  --json research/external_tech/evidence/v19/forward_status.json \
  --md research/external_tech/evidence/v19/forward_status.md
```

Raw data caches are in `/tmp/ve-v22` (not committed); committed manifests carry
file names, row counts and SHA-256 hashes. No paid API, model or credit was
used.

## 6. Limitations

1. Forward samples are tiny (3–18 closed trades per book); none is
   qualification evidence.
2. Historical 730d/unseen baselines use 4h bars with stop-first convention;
   intrabar ordering is only 1m-verified for recent forward trades.
3. The trial ledger may undercount exploratory runs; effective multiple-testing
   N is unknown.
4. Gate coverage is partial (unsupported symbols, 10k recent 1m cap,
   zero-volume bars); Binance USD-M is the primary evidence feed.
5. Staging adaptive trades are testnet and excluded from strategy evidence;
   other staging strategies have not yet been audited against testnet/mainnet.
6. No production deployment, no live/real-money order, no strategy/risk/
   `config.yaml`/paper-state change occurred.

**Related documents:** `V22_MASTER_IMPROVEMENT_PLAN.md` (proposed plan and
owner gates), `ROOT_CAUSE_EVIDENCE_MATRIX_V22.md` (full matrix),
`V21_CONSOLIDATED_REPORT.md`, `V20_CONSOLIDATED_REPORT.md`,
`V18_STRATEGY_MASTER_REPORT.md`.
