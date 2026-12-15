# PAPER TRADING QUALIFICATION PLAN — V17

What happens after this research cycle, in plain terms. Nothing here is
executed automatically; every step is paper-only, uses the existing paper
infrastructure, and changes no risk limit, `config.yaml` value or running
service.

## Ground rules

- **Paper only.** No real-money order, no live key, no production deployment.
  The staging engine keeps `dry_run`/paper mode as deployed.
- **No promotion by report.** A strategy enters a paper book only through the
  existing roster/flag mechanism and manual review; this document proposes, it
  does not switch anything on.
- **Strategies are frozen during the forward test.** Any change to an entry,
  exit or filter restarts the sample (the trade clock resets).
- **Costs are the same as the research:** 0.07 %/side plus settled funding; the
  paper book already books real funding from the venue.
- **Evidence over narrative:** each book's forward record is read from the
  staging database, not from this document.

## Books to run forward

| Book | Candidate | Status entering the forward test | What would qualify it |
|---|---|---|---|
| C2-FT | C2 trend pullback + funding-tailwind filter | `PROMISING_RESEARCH_CANDIDATE` (365 d +0.334 R, PF 1.61, holdout +0.715 R, P(E≤0) 1.8 %, full-history folds positive, 3 of 4 in-window quarters positive) | ≥ 100 closed forward trades, expectancy > +0.10 R after costs, PF ≥ 1.3, bootstrap P(E≤0) ≤ 0.10, no month worse than −10 R at the book's risk |
| ADP | Adaptive Pro (unchanged) | `INSUFFICIENT_EVIDENCE` after the completed 730-day baseline (730 d +0.094 R, PF 1.12, P(E≤0) 39.8 %, 1/4 folds positive; 365 d +0.737 R was one crash month) | Preserved as an observation book; a new qualification path requires a new window that justifies it (≥ 100 closed forward trades with positive expectancy and PF ≥ 1.3; current book has 6) |
| GOLD | Golden Oil (XAU/CL perps, TP 6 %) | `INSUFFICIENT_EVIDENCE` (n=20–27 per instrument-year, all positive after funding and doubled costs) | ≥ 40 closed trades per instrument with funding charged, PF ≥ 1.3, and a positive quarter-through-quarter record |
| SD | Supply & Demand V1/V2/Unified | `REJECTED` (negative in every window and both halves, no feature filter rescues it) | Nothing in this cycle; a future attempt must change the *mechanism*, not add another filter |

C2-FT needs the filter implemented in the C2 paper engine before it can be
observed. That is a **research-repository change** (`edge-research-v4`), not a
change to the deployed engine, and it must not touch the existing C2 book's
history: a new paper book with a new id, starting from the same equity, is the
correct shape. Until that exists, C2-FT stays a replay result.

## Sample-size and stopping rules (fixed now)

1. **Minimum sample:** 100 closed trades for crypto books, 40 per instrument
   for gold/oil. Below that, report `INSUFFICIENT_EVIDENCE` — do not read a
   ratio.
2. **Primary metric:** net expectancy in R after fees and funding.
3. **Risk gates (existing, unchanged):** per-trade risk, same-side cap, total
   open stop risk and the portfolio drawdown brake stay exactly as deployed.
   A forward book cannot raise them; if a book needs more risk to look good, it
   fails.
4. **Degradation test:** sequential SPRT/CUSUM against the research expectancy
   (`tools/edge_monitor.py`), false-alarm rate 5 %. A run of losses is only
   evidence when the sequential test says so.
5. **Stop the book** if `P(drawdown ≥ limit)` from the portfolio bootstrap
   exceeds 25 % at the book's risk, or if the sequential test rejects the
   research expectancy with 95 % confidence.
6. **Review cadence:** weekly read of closed trades, monthly full re-run of the
   qualification harness on the same windows. The holdout is *not* re-used for
   tuning; a new candidate needs a new reserved window.

## Monitoring (already running, untouched)

- stability monitor every 15 min (services, heartbeat, funding coverage,
  collector continuity) with the existing alert rules;
- seven-day collector and the daily report timer;
- funding settlement worker (15 s normal / 30 s warm-up, 60 s deferred retry).

Research runs in separate worktrees and never stops these services; the
deployment of `cbf4dee` was the only service event of this cycle.

## What the owner must decide

1. Whether to create the C2-FT paper book in `edge-research-v4` (engineering
   work, paper only).
2. Whether to continue the Adaptive paper book as-is (no change needed).
3. Whether any strategy may ever be promoted to live — out of scope here, and
   none is proposed.

---

## V18 update (2026-12-15)

* **Running now:** `vizhi-c2-ft-paper` (C2 Funding Tailwind) and
  `vizhi-c2-short-paper` (C2 Short-only Funding Tailwind), started
  2026-12-15T03:47Z, each 1,000 start equity, 0.5 %/trade, 5 slots, isolated
  directory and systemd unit. The original `vizhi-c2-paper` book is preserved.
  Their first trade is forward evidence; nothing is backfilled.
* **Candidate without a book:** Volatility Expansion 4H (see V18 master report
  §6). Before a book is created it needs its own implementation (a new engine
  or a paper runner), exact parity with its replay, and an independent
  implementation audit — the same gate the C2 variants passed.
* **No rule changes:** the pre-registered monthly profit lock for Adaptive is
  **not supported** (realised-R-on-exit version: no threshold meets the gate)
  and Adaptive's book is unchanged. The completed 730-day baseline downgrades
  Adaptive to INSUFFICIENT_EVIDENCE (two-year expectancy +0.094 R, P(E≤0)
  39.8 %); its book stays as an observation, not a qualification path unless a
  new window justifies it. Golden Oil stays paper-only; Supply & Demand stays
  retired.
* Forward evidence is collected naturally by the services; the qualification
  floors (100 closed crypto trades; 40 per gold instrument) and the sequential
  degradation test are unchanged.
