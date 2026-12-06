# STRATEGY QUALIFICATION — FINAL (feature freeze)

All verdicts are from pre-registered gates on independent replay data with
funding and realistic fees. No parameter was tuned after seeing a holdout, and
no strategy is promoted to live.

| Strategy | Evidence | Verdict |
|---|---|---|
| Supply & Demand V1/V2 | negative expectancy after costs; no variant positive in both halves | REJECTED / PAPER_ONLY |
| S&D Unified | Binance −0.355R PF 0.345; Gate −0.317R PF 0.409 | REJECTED |
| Adaptive / Adaptive Pro | positive replay, but Binance production profile −16.94%/DD 17.33% and fold 1 negative in walk-forward; venue-unstable | PAPER_ONLY |
| H8 4h Donchian crypto trend | DEV PF 1.111, VALIDATION PF 1.170, gate PF ≥ 1.5 | REJECTED |
| Gold & Oil | Gate XAU +10.1R PF 2.07 (19); Binance XAU +8.8R PF 1.60 (26); Gate CL +5.0R PF 1.40 (21); Binance CL +4.0R PF 1.29 (22); PAXG +21.6R PF 2.58 (31) | PAPER_ONLY |
| VIZHI AUTO | deterministic shadow recommendations, `executed=False` invariant | SHADOW ONLY |
| Any live strategy | lifecycle registry has no approved-for-live entry | NONE |

## Adaptive signal starvation

Paper-forward at the last check: 49 cycles, 0 open, 0 trades. Both Adaptive
books report `no_setup=16` and `bar_already_judged=376`. This is
**SIGNAL_STARVATION**: the rule found no qualifying leader-aligned setup in
the observed bars. No trade was forced and no threshold was changed to create
one. Qualification therefore remains PAPER_ONLY; more forward time and market
conditions are required, not a code change.

## Costs and data

The replay includes taker fees, slippage assumptions and venue funding.
Binance 1h and Gate 1h datasets have no gaps/duplicates and are bound by
SHA-256 manifests. Gold/Oil use actual perpetual instruments, not spot proxies;
funding and slippage remain unmodeled for those 5 results, which is why they
are not live-ready.
