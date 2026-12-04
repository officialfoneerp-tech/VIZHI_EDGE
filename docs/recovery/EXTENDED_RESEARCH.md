# EXTENDED MOMENTUM / REGIME RESEARCH

Date: 2026-12-04 · research only · no strategy registered or routed

## Why this run exists
The first momentum lab had three integrity gaps: position size used ATR from
the **future entry candle**, raw signals ignored capital/position ownership,
and an unavailable funding endpoint could silently contribute zero cost. This
run fixes all three and repeats the bounded hypotheses on independent venues
and longer windows.

## Integrity fixes
- **Signal-time sizing:** risk is `ATR(signal close) × 1.5`; the next bar open
  is used only for fill price. Regression:
  `test_position_size_uses_signal_bar_atr_not_future_entry_candle`.
- **Portfolio ownership:** raw signals are passed through
  `tools/portfolio_sim.py` with shared equity, max open positions, per-pair
  ownership, stop-risk budget, margin cap, exposure cap, daily-loss hold and
  peak-drawdown hold. MTM uses candle **open_time + 1h**, never a forming bar.
- **Funding:** unavailable funding is no longer treated as zero. A missing
  dataset sets `funding_valid=False`, `validation_ok=False` and `data_errors`;
  the CLI exits **2** unless explicitly allowed for inspection only.
- **Independent data builder:** `tools/extended_dataset.py` writes compressed
  candles outside git and records coverage, duplicates, gaps, open-time
  convention and SHA-256 in a manifest. It is survivorship-biased by design
  (current liquid list, not historical listing membership).

## Datasets
| Venue | Instruments | Bars | Window (UTC) | Gaps | Dups | Funding |
|---|---:|---:|---|---:|---:|---|
| Binance USDT perps | 20 | 12,005 × 20 | 2025-07-22 → 2026-12-04 | 0 | 0 | complete |
| Gate.io USDT perps | 20 | 9,005 × 20 | 2025-11-24 → 2026-12-04 | 0 | 0 | only last 180 days |
| Gate.io validation window | 8 | 3,000 × 8 | 2026-08-06 → 2026-12-04 | 0 | 0 | complete |

Gate.io's public funding endpoint refuses requests older than 180 days. The
9,000-bar Gate run is therefore **not validated** (`funding_valid=False`); it
is retained only as an inspection artifact. The 3,000-bar Gate run and the
12,000-bar Binance run have complete funding and are the evidence rows below.

## Results (0.07 %/side + funding, 24-bar hold, next-bar-open entry)
Raw = all signals. Portfolio = shared-capital/ownership-filtered.

| Dataset | Hypothesis | Raw n | Raw exp R | Raw PF | Portfolio n | Portfolio exp R | Portfolio PF |
|---|---|---:|---:|---:|---:|---:|---:|
| Binance 12k | M1 time-series momentum | 78,920 | −0.0886 | 0.906 | 26 | −0.0656 | 0.936 |
| Binance 12k | M2 cross-sectional | 1,960 | −0.0908 | 0.903 | 28 | −0.2055 | 0.820 |
| Binance 12k | M3 rank + own trend | 1,216 | −0.0301 | 0.967 | 19 | −0.2587 | 0.809 |
| Binance 12k | H4 range mean reversion | 939 | −0.2045 | 0.791 | 21 | +0.2699 | 1.328 |
| Binance 12k | H5 volatility expansion | 2,812 | −0.1694 | 0.857 | 6 | −0.5043 | 0.668 |
| Gate 3k | M1 time-series momentum | 19,128 | −0.0303 | 0.968 | 64 | +0.5002 | 1.453 |
| Gate 3k | M2 cross-sectional | 460 | −0.1298 | 0.875 | 44 | +0.2673 | 1.183 |
| Gate 3k | M3 rank + own trend | 270 | −0.1556 | 0.855 | 47 | +0.5207 | 1.467 |
| Gate 3k | H4 range mean reversion | 185 | +0.3454 | 1.377 | 7 | −5.1577 | 0.121 |
| Gate 3k | H5 volatility expansion | 627 | −0.3740 | 0.722 | 20 | −0.2216 | 0.770 |

Neither venue nor raw/portfolio treatment produces a consistent positive
result. H4 flips sign between venues and between raw/portfolio; H5 is negative
everywhere. The small portfolio samples are not evidence of an edge.

## Decision
- **M1, M2, M3:** REJECTED again after the ATR/sizing and ownership fixes.
- **H4 range mean reversion:** REJECTED — not positive in both venues and not
  positive in both raw and portfolio views.
- **H5 volatility expansion:** REJECTED — negative on both venues.
- Nothing registered, nothing routed, no paper promotion, no live approval.
- The experiment list is frozen. The next step is **not** another parameter
  sweep of these rules; a new hypothesis needs a different economic reason and
  a new pre-registered trial.

## Residual limits
- Current liquid instrument list only (survivorship bias); no historical
  listing/delisting membership.
- 1h bars only; no order-book, queue or slippage model beyond costs.
- Gate funding history cannot cover more than 180 days through the public
  endpoint; Binance is the long-window independent venue.
- No parameter search was performed to improve any row.
