# MARKET-REGIME RESEARCH

Date: 2026-12-04 · joined to executed trades, causal ATR/volume only

Tool: `tools/regime_research.py`. For each executed trade it reads the entry
bar's causal ATR percentile over the prior 200 bars and relative volume
(bar / prior 20-bar average). It does not invent trades.

| Strategy | Bucket | n | Expectancy | 1st half | 2nd half |
|---|---|---:|---:|---:|---:|
| Adaptive | ATR high | 50 | **+1.294 R** | +1.942 | +0.647 |
| Adaptive | ATR mid | 12 | +0.133 R | −0.477 | +0.744 |
| Adaptive | ATR low | 6 | +0.737 R | +0.130 | +1.344 |
| Adaptive | rvol high ≥ 1.0 | 31 | +0.882 R | — | — |
| Adaptive | rvol low < 1.0 | 37 | +1.172 R | — | — |
| S&D V1 | ATR high | 47 | +0.045 R | −0.019 | +0.107 |
| S&D V1 | ATR mid | 58 | −0.260 R | −0.542 | +0.021 |
| S&D V1 | ATR low | 72 | −0.341 R | −0.241 | −0.440 |
| S&D V1 | rvol high ≥ 1.0 | 112 | −0.342 R | — | — |
| S&D V1 | rvol low < 1.0 | 65 | +0.012 R | — | — |
| S&D V2 | ATR high | 18 | −0.039 R | −0.473 | +0.394 |
| S&D V2 | ATR mid | 20 | −0.378 R | −0.165 | −0.591 |
| S&D V2 | ATR low | 21 | −0.055 R | +0.649 | −0.695 |

## Finding
- Adaptive's edge is strongest in **high ATR** and survives both halves
  (+1.942 / +0.647). The low/mid buckets are too small (6/12) to support a
  routing rule.
- V1's high-ATR bucket is ~flat, not positive; no volatility filter repairs it.
- V2 has no stable bucket: every bucket wins in one half and loses in the other.

## Decision
**No regime filter was adopted.** The Adaptive high-ATR result is promising but
adds a selection dimension on 50 trades; testing it as a live filter now would
be overfitting. It is recorded as a forward-research hypothesis, not a rule.
