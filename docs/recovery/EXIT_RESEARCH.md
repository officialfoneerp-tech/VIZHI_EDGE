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
| M1 time-series | 19,322 | +0.1126 | 1.185 | 36 | **−17.10 %** | −18.32 % |
| M2 cross-sectional | 68 | −0.2483 | 0.730 | 16 | **−15.58 %** | −16.82 % |
| M3 rank + trend | 43 | −0.0349 | 0.922 | 43 | **−3.91 %** | −13.86 % |
| H4 range reversion | 185 | +0.0052 | 1.009 | 43 | **−3.06 %** | −16.89 % |
| H5 vol expansion | 631 | +0.0003 | 1.001 | 17 | **−15.04 %** | −15.51 % |
| Benchmark always-long | 136 | +0.3330 | 1.344 | 18 | **+14.19 %** | −20.52 % |
| Adaptive baseline | 30 | +0.8421 | 2.678 | 28 | **+67.05 %** | −11.13 % |

### Binance 8 pairs × 12,000 × 1h, 0.07 %/side + funding
| Strategy | Raw n | Raw exp R | Raw PF | Portfolio n | Port return | Port max DD |
|---|---:|---:|---:|---:|---:|---:|
| M1 time-series | 79,116 | −0.0224 | 0.965 | 18 | **−5.93 %** | −18.84 % |
| M2 cross-sectional | 284 | +0.0036 | 1.004 | 24 | **+14.42 %** | −17.22 % |
| M3 rank + trend | 176 | +0.1102 | 1.258 | 52 | **+7.37 %** | −17.27 % |
| H4 range reversion | 939 | −0.1171 | 0.805 | 60 | **−6.41 %** | −15.23 % |
| H5 vol expansion | 2,812 | −0.1464 | 0.761 | 15 | **−5.91 %** | −16.56 % |
| Benchmark always-long | 568 | −0.2974 | 0.669 | 12 | **−18.97 %** | −20.43 % |
| Adaptive baseline | 126 | +0.2045 | 1.293 | 7 | **−14.57 %** | −15.70 % |

Buy-and-hold equal-weight returns: Gate **−15.09 %**, Binance **−65.0 %**.

## 3. Interpretation
- Gate M1 has a positive raw expectancy but the portfolio is −17.10 % after
  shared ownership; the same rule is negative raw on Binance. It does not
  survive execution constraints or venue changes.
- M2 is positive portfolio-only on Binance, negative on Gate. M3 is negative
  on Gate, positive on Binance. H4/H5 are near zero raw and negative
  portfolio. Nothing is stable across independent datasets.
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
- Full suite after these changes: **1144 passed / 0 skipped / 0 failed /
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
  --bars 12000 --manifest /tmp/ve-extended/manifest.json \
  --json /tmp/ve/momentum_exit_binance_8x12000.json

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
