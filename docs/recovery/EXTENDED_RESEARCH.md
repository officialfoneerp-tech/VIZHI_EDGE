# EXTENDED MOMENTUM / REGIME RESEARCH

Date: 2026-12-04 · research only · no strategy registered or routed

> **Superseded by `EXIT_RESEARCH.md`.** The first extended run still used a
> universal 24-bar hold and normalized risk without an executed stop. It also
> exposed a millisecond timestamp bug in the funding span request, so its
> funding audit was not complete. Do not use the old table as evidence. The
> corrected engine, actual-stop execution, strategy-specific exits, funding
> audit, benchmark comparison and final rejection are in `EXIT_RESEARCH.md`.

## What the corrected run covers
- Real OHLC stop execution with gap fills and stop-before-target.
- Signal-time ATR sizing.
- Strategy-specific exits instead of a universal 24-hour hold.
- Shared-capital portfolio ownership with strict candle completeness.
- Funding coverage, interval, rate and calculation audit.
- Buy-and-hold, always-long and frozen Adaptive benchmarks.
- Independent Binance and Gate.io windows.

## Final result
**M1, M2, M3, H4 and H5 remain REJECTED.** No candidate is registered, routed,
paper-promoted or live-approved. The corrected evidence is in
`EXIT_RESEARCH.md`; the artifact hashes are in
`exit_research_summary.json` and `research_artifact_hashes.txt`.

## Residual limits
- Current liquid instrument list only; delisted-contract membership is not
  recoverable from the public API (recorded in the dataset manifest).
- Gate.io public funding only covers the last 180 days; the 9,000-bar Gate run
  is inspection-only. The 3,000-bar Gate and 12,000-bar Binance runs are the
  validated evidence rows.
- 1h bars only; no order-book/queue model beyond fees and funding.
- No parameter search was performed to improve any row.
