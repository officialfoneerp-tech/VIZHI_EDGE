# FORWARD PAPER TRADING STATUS — V18

**Purpose:** prospective evidence only. Trades are produced by the running
services in real time on public data; no trade is fabricated and the clock is
never accelerated. The historical simulations that motivated these books are in
`V18_STRATEGY_MASTER_REPORT.md`; they are not forward evidence.

## Books running

| Book | Service | State dir | Variant | Started | Risk / slots | Start equity |
|---|---|---|---|---|---:|---:|
| C2 original (preserved) | `vizhi-c2-paper.service` | `/home/ubuntu/c2-paper` | original (unchanged) | 2026-12-06 | 0.5 % / 5 | 1,000 |
| C2 Funding Tailwind | `vizhi-c2-ft-paper.service` | `/home/ubuntu/c2-ft-paper` | `funding_tailwind` | 2026-12-15T03:47Z | 0.5 % / 5 | 1,000 |
| C2 Short-only Funding Tailwind | `vizhi-c2-short-paper.service` | `/home/ubuntu/c2-short-paper` | `funding_short_only` | 2026-12-15T03:47Z | 0.5 % / 5 | 1,000 |

Preserved and untouched by this cycle: the staging Adaptive Pro book
(`1/adaptive`, 6 closed trades, +4.389 realised), the two gold/oil staging
books, the collector, the stability monitor and the staging engine/web
(`cbf4dee`). No production deployment, live key or real-money order exists.

## Isolation and safety (verified before start)

* Each C2 book has its own directory (mode 700), `state.json` (600), atomic
  writes, `flock` lock, and processed-bar keys.
* Units: `ProtectSystem=full`, `ProtectHome=read-only`, `PrivateTmp=true`,
  `NoNewPrivileges=true`, `ReadWritePaths=` only that book's directory.
* The engine has no exchange credentials or order functions; it reads public
  Binance USD-M 4 h candles, funding history and ticker only.
* Fail-closed filter: unreadable funding, empty history or no settlement before
  entry rejects the signal with a `filtered` event; filtered signals consume
  the bar and no slot.
* Implementation parity to the historical replay is exact (original 850/850,
  tailwind 321/321, short-only 290/290 trades) and the implementation audit
  returned ACCEPT before start.

## Current forward status

### Forward paper books (snapshot 2026-12-15 06:27Z)

| Book | Unit | Rule variant | Active | Start | Equity | Return % | Open | Closed | PF | Filtered signals | Cycles |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| c2_original | vizhi-c2-paper | original | yes | 1000.0 | 1042.7565 | 4.276 | 4 | 6 | 4.201 | 0 | 2517 |
| c2_funding_tailwind | vizhi-c2-ft-paper | funding_tailwind | yes | 1000.0 | 1000.0 | 0.0 | 0 | 0 | None | 0 | 33 |
| c2_short_only | vizhi-c2-short-paper | funding_short_only | yes | 1000.0 | 1000.0 | 0.0 | 0 | 0 | None | 0 | 32 |

Staging paper books: {"open": {"2/gold_oil": {"open": 1, "first_entry": "2026-12-10 20:00:07.144498"}, "3/gold_oil": {"open": 1, "first_entry": "2026-12-10 20:00:07.438224"}}, "closed": {"1/adaptive": {"closed": 6, "realised_pnl": 4.3891}}, "heartbeat": "2026-12-15T06:27:07.068278+00:00"}

Staging paper books: {"open": {"2/gold_oil": {"open": 1, "first_entry": "2026-12-10 20:00:07.144498"}, "3/gold_oil": {"open": 1, "first_entry": "2026-12-10 20:00:07.438224"}}, "closed": {"1/adaptive": {"closed": 6, "realised_pnl": 4.3891}}, "heartbeat": "2026-12-15T06:16:06.376560+00:00"}

## How this becomes a qualification

The pre-registered plan in `PAPER_TRADING_QUALIFICATION_PLAN.md` applies
unchanged: ≥ 100 closed forward trades per crypto book, net expectancy > +0.10
R, PF ≥ 1.3, bootstrap P(E≤0) ≤ 0.10, sequential degradation test, and no
month worse than −10 R at the book's risk. Until then every book is
**PROMISING_RESEARCH_CANDIDATE** with `forward trades: 0` or a handful — not
qualified. Golden Oil stays paper-only (INSUFFICIENT_EVIDENCE); Supply & Demand
stays retired (REJECTED); Volatility Expansion 4H is a candidate with **no**
forward book — creating one requires its own independent implementation audit
first.

---

## V19 update — 2026-12-16 (supersedes the V18 snapshot above)

The V18 snapshot above is historical. Current V19 status is in
`research/external_tech/evidence/v19/forward_status.md` / `.json` and
`V19_CONSOLIDATED_REPORT.md`. Summary at 06:25Z:
- `c2_original`: 2804 cycles, equity $1042.3407, realised +$16.2816, open
  unrealised +$25.9025, 5 open / 6 closed, PF 4.201, accepted 11 / rejected 65.
- `c2_funding_tailwind`: 320 cycles, equity $1000.1234, 1 open (ADA short) /
  0 closed, accepted 1 / rejected 1.
- `c2_short_only`: 320 cycles, equity $1000.0000, 1 open (ADA short) /
  0 closed, accepted 1 / rejected 1.
- **`vol_funding_tailwind` (new isolated research book):** `vizhi-vol-fund-paper`
  active, 2 cycles, equity $1000.0000, 0 open / 0 closed, accepted 0 /
  rejected 0; requires its own forward observation (100-trade floor).
- Staging paper books: Adaptive 6 closed +$4.3891 (6 accepted / 6 rejected),
  two Gold XAU shorts open (1 accepted each), heartbeat fresh; DB does not
  store a live mark so staging unrealised is reported null (not fabricated).
- All seven pre-existing services active/PIDs unchanged; V16.7 report window
  verification pending first 24h report at 18:07Z.

---

## V19 update — 2026-12-17T10:20Z

Authoritative live snapshot: `research/external_tech/evidence/v19/forward_status.json/.md`.

| Book | Unit | Cycles | Equity | Realised | Unrealised | Open | Closed | Accepted | Rejected |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| c2_original | vizhi-c2-paper | 3140 | 1035.7966 | +29.2955 | +6.4068 | 5 | 8 | 13 | 69 (max_open) |
| c2_funding_tailwind | vizhi-c2-ft-paper | 656 | 995.2469 | 0 | −4.7789 | 3 | 0 | 3 | 8 (funding headwind) |
| c2_short_only | vizhi-c2-short-paper | 655 | 994.9703 | 0 | −5.0555 | 3 | 0 | 3 | 8 (funding headwind) |
| vol_funding_tailwind | vizhi-vol-fund-paper | 336 | 997.1695 | −5.1563 | +2.3278 | 1 | 1 | 2 | 2 (funding headwind) |

- Vol book's first closed trade: BTC short stopped 2026-12-17T04:00Z after 3 bars, −1.031 R (−$5.1563); open LTC short +$2.3278; health ok, max DD 0.453%, funding_unresolved 0.
- Staging paper: Adaptive 11 closed −$0.9903 (3 wins), users 2/3 one Gold XAU short open each; heartbeat 10:19Z.
- All eight services active after host `unattended-upgrades`/needrestart restart at 2026-12-17T06:49:13–25Z (no reboot; state/cycles preserved).
- V16.7 `20261215T1757Z-24h` report FAIL (`baseline C2 continuity missing`; runtime green, baseline CLI defect fixed in `3737743`); recaptured window anchored 2026-12-17T10:19:28Z, first valid report due 2026-12-18T18:09Z.

---

## V20 update — 2026-12-20T14:34Z (supersedes prior snapshots)

Authoritative live snapshot: `research/external_tech/evidence/v19/forward_status.json/.md`
(refreshed 2026-12-20T14:34:41Z via `tools/v19_forward_monitor.py`); consolidated
report `V20_CONSOLIDATED_REPORT.md`.

| Book | Unit | Cycles | Equity | Return % | Realised | Unrealised | Open | Closed | PF | Accepted | Rejected |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| c2_original | vizhi-c2-paper | 4053 | 996.2974 | −0.3703 | −3.7025 | 0.0000 | 0 | 18 | 0.922 | 18 | 71 |
| c2_funding_tailwind | vizhi-c2-ft-paper | 1569 | 959.2511 | −4.0749 | −40.7490 | 0.0000 | 0 | 8 | 0.0 | 8 | 12 |
| c2_short_only | vizhi-c2-short-paper | 1568 | 959.2575 | −4.0742 | −40.7426 | 0.0000 | 0 | 8 | 0.0 | 8 | 12 |
| vol_funding_tailwind | vizhi-vol-fund-paper | 1250 | 984.5757 | −1.5424 | −15.4243 | −0.0000 | 0 | 3 | 0.0 | 3 | 2 |

- All eight services active (`vizhi-staging-engine`, `vizhi-staging-web`, `vizhi-c2-paper`, `vizhi-c2-ft-paper`, `vizhi-c2-short-paper`, `vizhi-vol-fund-paper`, `vizhi-stability-monitor`, `vizhi-collector`) and `vizhi-v16-1-report.timer` active (next elapse 2026-12-20 18:09:52Z). Monitor heartbeat 2026-12-20T14:34:27Z: ok, 468 samples, 0 critical, 0 missed, no restart.
- All four JSON books health ok, 0 open positions, no unresolved funding; `c2_funding_tailwind` and `c2_short_only` have 8 closed all SHORT stops; `vol_funding_tailwind` 3 closed all stops.
- Staging paper (read-only DB): Adaptive 11 closed −$0.9903 (3 wins, fees $0.5046), 11 accepted / 31 rejected `SAME_SIDE_CAP (2)`; Gold users 2/3 one XAU short open each, cumulative equity $100.0110 (funding +$0.0110 each); heartbeat 2026-12-20T14:34:06Z; pairs_meta eligible 500 / scanned 547. **Unrealised P&L is null** because staging DB stores no live mark feed (not fabricated).
- **VOL transient glitch:** one degraded cycle 2026-12-19T20:00:10Z (`ATOM/USDT:USDT: invalid OHLCV`), next cycle 20:05:11Z ok; no restart/state/trade loss, `funding_unresolved=0`; error retained in `state.errors`.
- **C2 drawdown:** mark-to-market peak $1070.6499 (2026-12-16T16:01Z) → trough $996.2974 (2026-12-19T04:03Z), −$74.3525 / −6.945%; 12 closed since peak (8 Stop Loss, 4 Time), all SHORT, realised −$19.9841 / −3.7882 R; balance is unrealised-gain giveback; max closed losing streak 4. Historical 730d baseline maxDD −46.45 R/streak 26; unseen maxDD −39.45 R/streak 29. No defect; no rule/filter/risk change.
- **V20 unseen C2 validation (pre-2024, 8 pairs):** E1 PASS n=1833 +0.0724 R PF 1.118; E2 PASS n=657 +0.1137 R PF 1.192; E3 PASS n=589 +0.0736 R PF 1.122; E4 FAIL n=567 +0.0651 R PF 1.106 (does not beat baseline). No strategy promoted; E4 rejected.
- **V16.7 windows:** `20261217T1019Z-24h` (`8591454`) and `20261218T1019Z-24h` (`bfbe9e1`) both **PASS**; third window `20261219T1019Z-24h` due 2026-12-20 18:09:52Z — pending.
- **Monitor false-alert fix:** `fix/v20-monitor-heartbeat-zero` @ `217609c` (pushed, **not deployed**); targeted tests 57 passed.
- **No strategy qualified** — 100-closed-trade forward floor unmet for every crypto book; no production/live/real-money/config/risk change; no paid model/credit.

---

## V21 update — 2026-12-20T19:43Z (supersedes prior snapshots)

Authoritative live snapshot: `research/external_tech/evidence/v19/forward_status.json/.md`
(refreshed 2026-12-20T19:43:11Z via `tools/v19_forward_monitor.py`); consolidated
report `V21_CONSOLIDATED_REPORT.md`.

| Book | Unit | Cycles | Equity | Return % | Realised | Unrealised | Open | Closed | PF | Accepted | Rejected |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| c2_original | vizhi-c2-paper | 4115 | 996.2974 | −0.3703 | −3.7025 | 0.0000 | 0 | 18 | 0.922 | 18 | 71 (`max_open`) |
| c2_funding_tailwind | vizhi-c2-ft-paper | 1631 | 959.2511 | −4.0749 | −40.7490 | 0.0000 | 0 | 8 | 0.0 | 8 | 12 (11 funding, 1 max_open) |
| c2_short_only | vizhi-c2-short-paper | 1630 | 959.2575 | −4.0742 | −40.7426 | 0.0000 | 0 | 8 | 0.0 | 8 | 12 (11 funding, 1 max_open) |
| vol_funding_tailwind | vizhi-vol-fund-paper | 1312 | 984.5757 | −1.5424 | −15.4243 | −0.0000 | 0 | 3 | 0.0 | 3 | 2 (funding headwind) |

- All eight services active (`vizhi-staging-engine`, `vizhi-staging-web`, `vizhi-c2-paper`, `vizhi-c2-ft-paper`, `vizhi-c2-short-paper`, `vizhi-vol-fund-paper`, `vizhi-stability-monitor`, `vizhi-collector`) and `vizhi-v16-1-report.timer` active. Monitor heartbeat `2026-12-20T19:34:27Z`: ok, 488 samples, 0 critical, 0 missed, no restart; `ALERTS.log` last entry remains the historical `2026-12-19T16:49:26Z` `customer_heartbeat` false alert (known defect fixed on branch, not deployed).
- All four JSON books health ok, 0 open positions, `funding_unresolved=0`; `c2_original` 50 % wins PF 0.922; FT/short each 8 closed all SHORT stops (0/8 wins); VOL 3 closed all stops (0/3 wins).
- Staging paper (read-only DB): Adaptive 11 closed −$0.9903 (3 wins, fees $0.5046), 11 accepted / 31 rejected `SAME_SIDE_CAP (2)`; Gold users 2/3 one XAU short open each; heartbeat `2026-12-20T19:43:08Z`; pairs_meta eligible 500 / scanned 547. **Unrealised P&L is null** because staging DB stores no live mark feed (not fabricated).
- **V21 research:** pre-registered four trials all **REJECTED_AT_DEV** (T1 C2-BREADTH, T2 VOL-FUND-BREADTH, T3 PORTFOLIO-CORR, T4 PORTFOLIO-SAMESIDE); holdout/unseen not evaluated per pre-registration; no rescue tuning; no strategy promoted. Details `V21_CONSOLIDATED_REPORT.md` and `research/external_tech/evidence/v21/`.
- **V16.7 windows:** `20261217T1019Z-24h` (`8591454`) and `20261218T1019Z-24h` (`bfbe9e1`) PASS; third window `20261219T1019Z-24h` **FAIL** solely from the known one-sample `customer_heartbeat` alert (`ec1983b` on `ops/release-evidence`, history kept).
- **Monitor fix staging proposal:** `V20_MONITOR_FIX_STAGING_PROPOSAL.md` — owner approval required; **not deployed**, no service restart, no DB write.
- **No strategy qualified** — 100-closed-trade forward floor unmet for every crypto book; no production/live/real-money/config/risk/strategy/paper-state change; no paid model/credit.

---

## V22 update — 2026-12-21T05:49Z (supersedes prior snapshots)

Authoritative live snapshot: `research/external_tech/evidence/v19/forward_status.json/.md`
(refreshed 2026-12-21T05:49Z via `tools/v19_forward_monitor.py`); consolidated
investigation `V22_ROOT_CAUSE_INVESTIGATION_REPORT.md`; plan
`V22_MASTER_IMPROVEMENT_PLAN.md`; matrix
`research/external_tech/evidence/v22/ROOT_CAUSE_EVIDENCE_MATRIX_V22.md`.

| Book | Unit | Cycles | Equity | Return % | Realised | Unrealised | Open | Closed | PF | Accepted | Rejected |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| c2_original | vizhi-c2-paper | 4236 | 996.2974 | −0.3703 | −3.7025 | 0.0000 | 0 | 18 | 0.922 | 18 | 71 (`max_open`) |
| c2_funding_tailwind | vizhi-c2-ft-paper | 1752 | 959.2511 | −4.0749 | −40.7490 | 0.0000 | 0 | 8 | 0.0 | 8 | 12 (11 funding, 1 max_open) |
| c2_short_only | vizhi-c2-short-paper | 1751 | 959.2575 | −4.0742 | −40.7426 | 0.0000 | 0 | 8 | 0.0 | 8 | 12 (11 funding, 1 max_open) |
| vol_funding_tailwind | vizhi-vol-fund-paper | 1433 | 984.5757 | −1.5424 | −15.4243 | −0.0000 | 0 | 3 | 0.0 | 3 | 2 (funding headwind) |

- All eight services active (`vizhi-staging-engine`, `vizhi-staging-web`, `vizhi-c2-paper`, `vizhi-c2-ft-paper`, `vizhi-c2-short-paper`, `vizhi-vol-fund-paper`, `vizhi-stability-monitor`, `vizhi-collector`) and `vizhi-v16-1-report.timer` active. Monitor heartbeat fresh; no new trade since the prior snapshot (only cycle counters advanced).
- All four JSON books health ok, 0 open positions, `funding_unresolved=0`. Closed C2/VOL trades total 37 (all SHORT: 18/18, 8/8, 8/8, 3/3); sumR −0.5185 / −8.2069 / −8.2068 / −3.0921; net −$3.7025 / −$40.7490 / −$40.7426 / −$15.4243. Costs are secondary to gross price moves.
- **V22 investigation:** exact live-vs-frozen parity on all 34 C2 + 3 VOL closed trades and 11/11 filtered funding events; 48-trade 1m replay 0 errors, 28/28 mainnet stops touched first, 0 gap-through, 0 ambiguous bars; Binance USD-M 19/19 complete (146,408 1m + 9,739 4h bars, 0 missing/duplicates/OHLC violations), funding reconciliation max diff 4.7e-05 USD. Root cause: broad crypto rally against all-short exposure plus small-sample variation on a modest, regime-concentrated, multiple-tested edge. No engine/data defect; no book qualified (37 vs 100-trade floor); no decay proven.
- **Staging testnet finding (CD-01):** staging config `use_testnet: true` without `demo_api_url` uses Binance Futures testnet market data; 11/11 closed staging adaptive exits match testnet 1m replay, 10/11 match mainnet; AVAX #2 flips TP (+2.55 R testnet) → SL (−1 R mainnet). Staging net −$0.9903 / fees $0.5046 (3 TP / 8 SL); **staging P&L is operations/smoke-test evidence only**, not strategy evidence. Gold users 2/3 XAU open, unrealised null (CD-03 no mark feed).
- **Owner decisions requested:** D-V22-01 adopt master plan; D-V22-02 deploy monitor fix per `V20_MONITOR_FIX_STAGING_PROPOSAL.md`; D-V22-03 staging testnet policy (recommended: declare ops/testnet-only and exclude from strategy evidence); D-V22-04 staging mark handling. **No implementation done; no production/live/real-money/config/risk/strategy/paper-state change; no paid model/credit.**



---

## V22 P0/P1 implementation update — 2026-12-21T06:24Z

- **Owner decisions executed:** D-V22-01 plan adopted; D-V22-02 monitor fix
  `217609c` deployed 06:10:53Z (monitoring-only; only
  `vizhi-stability-monitor` restarted); D-V22-03 Option A staging declared
  `staging_ops_testnet_only` and excluded from strategy evidence; D-V22-04
  staging unrealised P&L explicitly labelled `unavailable` with per-position
  reasons (never fabricated, never treated as zero/complete).
- **Paper books unchanged:** all four mainnet JSON books and staging books
  continue; no strategy/risk/config/paper-state change. Current read-only
  refresh: `research/external_tech/evidence/v22/forward_refresh_status.json/.md`
  and `research/external_tech/evidence/v19/forward_status.json/.md`
  (c2_original 18 closed / 996.2974; c2_ft 8 / 959.2511; c2_short 8 /
  959.2575; vol_funding 3 / 984.5757; all health ok, 0 open,
  funding_unresolved 0; 37 closed vs 100-trade floor — no book qualified).
- **Staging all-books audit:** 11 closed adaptive trades classified testnet
  11/11 / mainnet 10/11; `supply_demand` 0 trades/0 signals; `gold_oil` two
  open XAU/USDT shorts with no stored mark, unrealised explicitly unavailable
  (`staging_all_books_audit.md`).
- **Monitoring fix:** post-restart `staging_verify.py` ok; expected one-sample
  `monitor_restart` at 06:10:58Z (gap 386.4 s, missed_samples 0, service
  restarts none), recovery sample pending/verified in
  `P0_4_MONITOR_FIX_DEPLOYMENT.md`. Historical V16.7 FAILs preserved.
- **Verification:** full pytest **1859 passed, 16 skipped, 31 subtests passed**; new V22 tests 14 passed; separate read-only audit **46/46 PASS**; `v22_forward_refresh.py --replay` 5 commands rc=0 (37/37 parity/replay); `observability_check` ok. See `V22_P0_P1_IMPLEMENTATION_REPORT.md` and `INDEPENDENT_AUDIT_V22_P0P1.md`.
- **Infrastructure delivered:** data-quality gate, statistical validation
  (DSR/PSR/BH-FDR/PBO), pre-registration template and trial-register check,
  refreshable read-only forward refresh, observability/drift check, ported
  portfolio/risk tools, market-condition descriptive study, continuation
  external research R26–R32. No production/live/real-money/config/risk/
  strategy/paper-state change; no paid model/credit.

---

## P2-3 investigation update — 2026-12-21

- **Scope:** owner approved P2-3 investigation only; no strategy/risk/config/paper-state/service change; corrections NOT implemented. Existing four mainnet paper books continue unchanged: read-only snapshot at 2026-12-21T07:58:25Z (`evidence/p23/forward_snapshot_p23.json`) shows all four healthy, 37 closed trades (all SHORT), 0 open positions, equities c2_original 996.2974 / c2_ft 959.2511 / c2_short 959.2575 / vol_funding 984.5757; current V22 monitor status unchanged. Staging Adaptive 11 closed testnet + Gold/Oil 2 open XAU short remain operations-only, excluded from strategy evidence (D-V22-03).
- **Data/research:** pre-registered at `2665185`; unified verified 20-pair panel 2019-09..2026-12 (1,063,442 bars, 133,082 funding events, 0 gaps/OHLC/duplicate errors; exact C2/VOL parity). Investigation conclusion: SHORT dominance is mechanical from trend rules + funding gate (C2 gate 88.1% SHORT, VOL gate 92.8% SHORT; Adaptive committed balanced); historical profitability has statistically significant causal regime associations (5/16 primary BH q=0.10 tests), C2 baseline/Adaptive overall CIs include 0, and giveback/exit-path weakness is documented; current forward all-short episode −0.541R (37 trades) remains small-sample/regime-driven, no execution defect.
- **External/research deliverables:** `EXTERNAL_RESEARCH_P23.md` R33–R71, `COMPARISON_MATRIX_P23.md`, `CONFIRMED_WEAKNESSES_VS_UNCERTAINTY.md`, `P23_CORRECTION_PLAN.md` (recommendations only), `P23_FINAL_REPORT.md`, `oss_metadata_p23.json`; tests `tests/test_p23_investigation.py` 8 passed; targeted combined 22 passed; full suite **1867 passed, 16 skipped, 31 subtests passed in 372.28s**, exit 0. V22 descriptive study lookahead defect recorded/superseded (P23-CD1).
- **Next:** accept P2-3 evidence; keep freeze/paper books; any correction requires separate owner approval + pre-registration + fresh OOS/forward validation. P2-1/P2-2/P2-4..P2-7 deferred. No live/real-money.

---

## V23 autonomous mode enablement — 2026-12-21

- **P2-3 accepted; T0/V22 lookahead correction implemented:** V22 descriptive study regenerated with causal bar alignment; original preserved; docs/ledger consistent; no strategy/paper-state change.
- **FreePI native CLI verified** (no API/keys/custom endpoints/OpenCode API): `free-pi-cli` 0.6.41 native CLI, signed-in Free Unlimited DeepSeek V4.1 Flash 1214 (primary) and GLM 5.3 Flash (reviewer); native `/usage` credit/bonus/free credits unchanged across controlled probes (credit 0, bonus 1,000, free 4,000/4,000); evidence under `research/external_tech/evidence/autonomous/`.
- **Continuous runner enabled:** `vizhi-autonomous-research.service` runs `tools/vizhi_autonomous_runner.py` with isolated worktrees/sandboxes, pre-registration/GLM review before fresh data/analysis, auto-rejection of failed gates, checkpoints/GitHub pushes/alerts, and monitoring-mode fallback; paper services monitored read-only and left running unchanged. T1–T4 investigation queue active; candidate requires owner approval before any promotion. No strategy/risk/config/paper-state/live/real-money change.

### V24-T1 autonomous pre-registration + fresh data — 2026-12-21 16:00 UTC
- T1 pre-registration `871954f` (GLM PASS, no required changes) committed before any fetch; fresh manifest `ac2c25a5…babd`: 8/8 unseen pairs, 467,313 1h bars, 63,076 funding rows, BTC 4h context 15,926 bars, fail-closed data gate clean. Research-only; no strategy/config/risk/paper-state/service/live change; paper books active/monitored; T1 implementation → independent review → auto-reject or candidate pending owner approval; T2–T4 queued.

### V24-T1 research outcome — 2026-12-21 16:27 UTC
- T1 guard on fresh unseen data auto-rejected (VOL arm positive net +0.0838R/PF 1.155 vs baseline +0.0406/1.073 and lower DD 32.59 vs 47.98R, but fails pre-registered multiplicity BH adj p=0.3188/DSR 0.0151; C2 arm fails return/risk gates). No promotion/tuning; T2–T4 continue; paper books unchanged/active.

### CREDIT GUARD PAUSE — 2026-12-21 19:05 UTC
- AI research **paused** after native CLI free credits dropped 4,000→3,885 (−115) during T3 implementation (credit 0/bonus 1,000 unchanged; evidence `autonomous/CREDIT_DROP_INVESTIGATION_20261221.json`). T3 pre-reg `84cb921` + fresh data `884aa03b…fcaf`; implementation interrupted, sandbox preserved, not committed/reviewed; T4 not started. Paper services/books remain active/monitored; no strategy/config/risk/paper-state/live change. Owner verification required before AI research resumes.
