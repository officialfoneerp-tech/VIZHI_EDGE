# STRATEGY VERIFICATION MATRIX — final evidence

Date: 2026-12-04 · Branch `recovery/production-v2` · Production untouched

The 3,000-bar figures below include **funding settlements** as well as
0.07 %/side. The 8-pair 5,000-bar extension is in `STRATEGY_ENGINEERING.md`
(V1 −0.211 R, V2 +0.025 R, Adaptive +0.983 R).

All crypto figures are **in R** (risk = |entry − original stop|), after
**0.07 % per side** (0.05 % Gate taker + 0.02 % slippage), with the shipped
fill-or-cancel rule, **stop checked before target inside a bar**, and
chronological break-even. The replay calls the **real** `check_entry()` code —
it is not a simplified copy. Data: Gate.io USDT perpetual 1h candles, 3,000
bars/pair, 2026-08-14 → 2026-12-02, 20 liquid pairs
(BTC ETH SOL XRP DOGE ADA BNB LTC AVAX LINK DOT BCH TRX NEAR APT ARB OP SUI
INJ ATOM). TON was requested but Gate.io does not list that perp; it was
replaced with ATOM rather than inventing data.

Reproduce:
```
.venv/bin/python tools/strategy_matrix.py --pairs 20 --bars 3000 --cached \
    --json /tmp/ve/matrix20_final.json
.venv/bin/python tools/adaptive_ab.py --pairs 8 --bars 3000 --cached
.venv/bin/python tools/gold_oil_lab.py --cached --sweep
```

## 1. Comparison table (required columns)

| Strategy | Baseline trades | Improved / shipped trades | Expectancy | Net P&L | PF | Max DD | Win rate | Max consecutive losses | Monthly performance | Regime performance | Out-of-sample (chronological halves) | Forward test | Final readiness |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|
| **S&D V1** (shipped, unchanged) | 177 | 177 | **−0.212 R** | **−37.5 R** | **0.73** | **−42.9 R** | **30.5 %** | **15** | Aug −7.6R, Sep −3.3R, Oct −10.4R, Nov −15.7R, Dec −0.4R | up −0.6R (37.1 %), down −25.3R (27.3 %), flat −11.5R (26.3 %) | first −5.0R / second −32.4R — **both negative** | S&D+Adaptive paper, 0 trades | **FAIL — paper only** |
| **S&D V2** (shipped, unchanged) | 59 | 59 | **−0.159 R** | **−9.4 R** | **0.77** | **−14.4 R** | **37.3 %** | **10** | Aug +2.7R, Sep +0.4R, Oct −6.3R, Nov −6.2R | up +2.3R (45.0 %), down −8.5R (37.5 %), flat −3.2R (14.3 %) | first +0.5R / second −9.9R — **unstable** | S&D+Adaptive paper, 0 trades | **REJECT — paper only** |
| **Adaptive** (mode filter on = shipped) | 39 (all modes, 8-pair A/B) | **30** | **+0.845 R** (A/B) · **+1.040 R** (20-pair, funding) | **+25.4 R** (A/B) · **+70.7 R** (20-pair) | **2.69** · **3.35** | **−4.35 R** · **−5.38 R** | **53.3 %** · **58.8 %** | **5** | Aug +27.3R, Sep +12.1R, Nov +31.7R (no Oct trades) | up +39.4R (70.4 %), down +31.7R (51.2 %) | first +39.0R / second +32.1R — **both positive** | S&D+Adaptive paper, 0 trades | **PAPER — positive replay, not forward-proven** |
| **Adaptive all modes** (control) | 39 | 39 | +0.555 R | +21.7 R | 1.93 | −4.89 R | 46.2 % | — | not separately bucketed (8-pair A/B) | — | — | — | **REJECT control** |
| **Gold XAU** (TP 6 shipped) | 19 (TP 10: +7.9R, 44.4 %) | 19 | +0.532 R | **+10.1 R** | 2.07 | −2.2 R | **52.6 %** | — | short sample, not bucketed | 4h breakout | 1,943 bars, single window | not forward-run | **PAPER only** (`paper_only: true`) |
| **Oil CL** (TP 6 shipped) | 21 (TP 10: +9.3R, 37.5 %) | 21 | +0.239 R | **+5.0 R** | 1.40 | −3.1 R | **42.9 %** | — | short sample, not bucketed | 4h breakout | 1,308 bars, single window | not forward-run | **PAPER only** (`paper_only: true`) |
| **Gold PAXG** (TP 6 shipped) | 80 (TP 10: +30.1R, 37.0 %) | 80 | +0.453 R | **+36.3 R** | 1.87 | −5.7 R | **50.0 %** | — | 2021 −5.2R, 2022 +3.6R, 2023 −3.0R, 2024 +2.4R, 2025 +17.8R, 2026 +14.6R | 4h breakout | 12,979 bars / 5.9 y — strongest sample | not forward-run | **PAPER only** |

“Improved” means the shipped configuration after the fixes in this recovery.
No rule or parameter was changed to make any row positive. Adaptive’s only
change is the already-shipped entry-mode filter; the all-modes row is the
control that shows why it is kept (expectancy +0.845R vs +0.555R, PF 2.69 vs
1.93, DD −4.35R vs −4.89R on the same 8 pairs and costs).

## 2. What the numbers say

- **Supply & Demand V1 is a confirmed negative-edge strategy after costs.**
  It loses in both chronological halves, in all three regimes, and in 7 of 20
  pairs; 15 consecutive losses is not a drawdown a real account should carry.
  No stop/target nudge can repair a 30.5 % win rate at 1.53:1. **Do not run
  this on real money.**
- **Supply & Demand V2 improves the win rate but not the expectancy** — still
  negative overall, with the second half much worse than the first. It is not
  a validated replacement.
- **Adaptive is the only crypto strategy with positive replay expectancy** in
  this window: positive in both halves, both regimes, and every month with
  trades in the 20-pair run. The mode filter is a measurable improvement, not
  a cosmetic change. This is still **replay evidence, not live evidence**; the
  sample is 68 trades and the forward book has not produced a trade yet.
- **Gold/PAXG look positive, oil is marginal.** TP 6 is the best total on gold
  and PAXG and second-best on oil; the perp sample is only 19–21 trades. All
  three remain `paper_only`.

## 3. Honest limitations

- No production trade exports/fills exist in this workspace, so the owner’s
  exact “+2 days, −30 days” history is **not reconstructed**. This matrix is
  independent substitute evidence, not a replay of those fills.
- Funding **is** now modelled per trade from Gate.io settled rates. It is
  small (aggregate +0.04 R over V1's 177 trades) but no longer omitted.
- The 20-pair window is ~3.5 months; the extension is 8 pairs × ~7 months.
  Both reject V1 and V2. Adaptive is positive in both, but neither is a live
  forward record.
- The forward paper runner has only a short elapsed wall-clock time (~53
  S&D cycles, ~3 Adaptive cycles) and no trades. That is **not** a long-term
  forward test.
- 8 authenticated testnet checks remain BLOCKED (no keys); MariaDB staging was
  installed and the real dump/restore round trip passed.

## 4. Verdict

| Question | Answer |
|---|---|
| Is V1 safe for real money? | **No — FAIL / paper only.** |
| Is V2 safe for real money? | **No — negative expectancy, reject.** |
| Is Adaptive worth forward testing? | **Yes — paper only until a positive forward record after costs.** |
| Are gold/oil validated for live? | **No — paper only; sample too short, oil marginal.** |
| Is the software release blocked? | **No — see `FINAL_REPORT.md`.** |


## Unified candidate (2026-12-04, 8 pairs × 5,000 bars, funded)
| Strategy | n | Win | Expectancy | PF | Max DD | 1st half | 2nd half | Doubled cost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Supply & Demand Unified (`supply_demand_unified`) | 45 | 46.7 % | **+0.0483 R** | 1.078 | −7.01 R | −0.0346 R | +0.1276 R | **−0.0866 R / PF 0.877** |

The unified candidate improves on V2 on the full window but **fails the
chronological-half and doubled-cost gates**. It is **REJECTED for live** and
not registered as a selectable strategy.


## Extended exits and independent validation (2026-12-04)
The `MOMENTUM_RESEARCH` / `EXTENDED_RESEARCH` tables above are superseded by
`EXIT_RESEARCH.md`, which adds real OHLC stop execution, strategy-specific
exits, strict completeness, funding audits and benchmark comparison. All five
momentum candidates remain **REJECTED**. Adaptive/Adaptive Pro is
**PAPER_ONLY** and venue-unstable; Gold/Oil is **PAPER_ONLY** with actual Gate
and Binance XAU/CL instruments.
