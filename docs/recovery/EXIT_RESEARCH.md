# EXIT RESEARCH — REAL STOPS, STRATEGY-SPECIFIC EXITS, BENCHMARKS

Date: 2026-12-04 · branch `recovery/production-v2` · research only

## 1. What changed
The previous momentum lab used a universal 24-hour hold and normalized risk
without ever executing a stop. This run fixes that:

- **Real stop execution:** intrabar `high`/`low` is checked against the stop;
  a gap through the stop fills at the bar open, never at a better synthetic
  price; the stop is checked before any target on the same bar.
- **Signal-time sizing:** `risk0 = ATR(signal close) × stop_atr`; the next bar
  open is only the fill price.
- **Strategy-specific exits, pre-registered before results:** M1 time-series
  uses a 3 ATR Chandelier trail and 168-bar cap; M2 cross-sectional uses a
  168-bar rebalance exit; M3 uses a 2.5 ATR trail and 168-bar cap; H4 range
  reversion exits at EMA20 or 72 bars; H5 volatility expansion uses a 2 ATR
  trail and 120 bars.
- **Strict ownership:** all raw signals pass shared equity, 5 slots,
  same-side cap, pair ownership, margin, stop-risk, daily-loss and
  peak-drawdown constraints before a portfolio result is reported.
- **Strict completeness:** `portfolio_sim(..., require_complete_data=True)` is
  the default; missing or gapped candles make `validation_ok=False`.
- **Funding audit:** every pair's settlements must cover the trade span, show
  a 4–8h median interval with no gap > 12h, and carry finite plausible rates.
  Empty funding is never zero-cost validated evidence.
- **Benchmarks:** equal-weight buy-and-hold, an always-long 7-day benchmark,
  and the real frozen `AdaptiveStrategy` on the same candles.

## 2. Result tables

### Gate.io 8 pairs × 3,000 × 1h, 0.07 %/side + funding
| Strategy | Raw n | Raw exp R | Raw PF | Portfolio n | Port return | Port max DD |
|---|---:|---:|---:|---:|---:|---:|
| M1 time-series | 19,322 | +0.1128 | 1.185 | 54 | **−12.90 %** | −15.86 % |
| M2 cross-sectional | 68 | −0.2485 | 0.730 | 15 | **−14.04 %** | −15.29 % |
| M3 rank + trend | 43 | −0.0351 | 0.922 | 43 | **−3.93 %** | −13.60 % |
| H4 range reversion | 185 | +0.0053 | 1.009 | 40 | **−5.32 %** | −16.24 % |
| H5 vol expansion | 631 | +0.0001 | 1.000 | 16 | **−13.19 %** | −15.02 % |
| Benchmark always-long | 136 | +0.3324 | 1.343 | 16 | **+14.43 %** | −15.56 % |
| Adaptive baseline | 30 | +0.8426 | 2.681 | 28 | **+67.06 %** | −11.12 % |

### Binance 8 pairs × 3,000 × 1h, 0.07 %/side + funding
| Strategy | Raw n | Raw exp R | Raw PF | Portfolio n | Port return | Port max DD |
|---|---:|---:|---:|---:|---:|---:|
| M1 time-series | 19,328 | +0.1211 | 1.200 | 54 | **−11.73 %** | −17.25 % |
| M2 cross-sectional | 68 | −0.4889 | 0.472 | 14 | **−16.51 %** | −17.97 % |
| M3 rank + trend | 44 | −0.1427 | 0.690 | 22 | **−14.10 %** | −15.38 % |
| H4 range reversion | 175 | +0.0009 | 1.002 | 36 | **+3.99 %** | −16.39 % |
| H5 vol expansion | 591 | −0.0008 | 0.999 | 15 | **−15.99 %** | −16.30 % |
| Benchmark always-long | 136 | −0.5287 | 0.473 | 14 | **+53.51 %** | −19.95 % |
| Adaptive baseline | 40 | +0.3526 | 1.538 | 35 | **+43.65 %** | −14.68 % |

Buy-and-hold equal-weight returns: Gate **−15.09 %**, Binance **−16.59 %**.

## 3. Interpretation
- M1 has a positive raw expectancy on both venues but both portfolios are
  negative under shared ownership. The raw signal is not executable at the
  measured risk budget.
- M2 and M3 are negative raw on both identical windows. H4 is barely positive
  raw and only positive portfolio on Binance. H5 is negative. Nothing is
  stable across independent datasets.
- The benchmark and Adaptive lines show that a simple long/short book can
  outperform these candidates; no candidate beats the benchmark consistently.
  The benchmark is not a promotion recommendation.
- The always-long benchmark is not a strategy recommendation; it shows how
  much of any apparent edge could be beta. M1/M2/M3/H4/H5 do not beat a robust
  baseline consistently.
- The Adaptive baseline is positive on Gate and negative on Binance after the
  same drawdown guard. It remains paper-only.

## 4. Verification
- Funding audits: **0 errors** on both datasets; median settlement interval
  **8.0h**, maximum gap **≤8.001h**.
- Portfolio completeness: **validation_ok=True** on both runs; no missing or
  gapped candle spans.
- Actual-stop regressions: gap fill at open, stop-before-target, time exit,
  signal-time ATR, funding missing/gap audit.
- Full suite after these changes: **1147 passed / 0 skipped / 0 failed /
  31 subtests**.

## 5. Decision
**M1, M2, M3, H4 and H5 remain REJECTED.** No candidate is registered, routed,
paper-promoted or live-approved. The next research step must be a genuinely
different hypothesis, not another exit-parameter sweep.

## 6. Reproduce
```bash
# Build / refresh the independent manifest outside git
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python \
  tools/extended_dataset.py --pairs 20 --bars 12000

# Point-in-time onboarding metadata and survivorship disclosure
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python \
  tools/universe_audit.py --manifest docs/recovery/extended_dataset_manifest.json

# Gate validation window / Binance long window
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python \
  tools/momentum_lab.py --pairs 8 --bars 3000 --cached \
  --json /tmp/ve/momentum_exit_gate_8x3000.json
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python \
  tools/momentum_lab.py --pairs 8 --source extended --exchange binance \
  --bars 3000 --manifest /tmp/ve-extended/manifest.json \
  --json /tmp/ve/momentum_exit_binance_8x3000.json

# Adaptive / Adaptive-Pro family
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python \
  tools/adaptive_validate.py --exchange binance --bars 12000 --pairs 8
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python \
  tools/adaptive_validate.py --exchange gate --bars 3000 --pairs 8

# Gold/Oil actual instruments
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python \
  tools/gold_oil_lab.py --sl 0.03 --tp 0.06 --cached \
  --json /tmp/ve/gold_oil_independent.json

# Unified failure / down-regime redesign
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python \
  tools/sd_unified_extended.py --exchange binance --bars 3000 --pairs 8
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python \
  tools/sd_unified_extended.py --exchange gate --bars 3000 --pairs 8
```

Raw candles stay outside git; compact metrics and SHA-256 evidence are in
`exit_research_summary.json` and `research_artifact_hashes.txt`.
