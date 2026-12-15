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

<!-- STATUS_TABLE -->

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
