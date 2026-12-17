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

