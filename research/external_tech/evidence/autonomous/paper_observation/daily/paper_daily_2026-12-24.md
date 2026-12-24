# Paper observation daily report — 2026-12-24

Generated: 2026-12-24T03:55:02.469763+00:00
Observation window: 2026-12-24T03:54:35.913231+00:00 .. (day 1)
Mode: **autonomous_paper_observation** — paper only; live trading disabled; no new strategies; no parameter tuning.

**Verification:** **PASS** (financial_ok=True); services_active=True.

## Active research paper books

| Book | Strategy | Equity | Obs Δ | Period Δ | Closed (all) | Open | Period net | Period fees | Period funding | Max DD (obs) | Health |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| c2_original | c2_trend_pullback | 983.7042 | +0.0 | +0.0 | 20 | 2 | +0 | 0 | +0 | 0.0% | ok |
| c2_ft | funding_tailwind | 951.8634 | +0.0 | +0.0 | 9 | 1 | +0 | 0 | +0 | 0.0% | ok |
| c2_short | funding_short_only | 951.888 | +0.0 | +0.0 | 9 | 1 | +0 | 0 | +0 | 0.0% | ok |
| vol_funding | vol_funding | 973.1159 | +0.0 | +0.0 | 3 | 5 | +0 | 0 | +0 | 0.0% | ok |

Informational aggregate: equity 3860.5715 (observation Δ +0.0; period Δ +0.0), period net +0.0, period fees 0.0, period funding +0.0, closed net all-time -120.9127, fees all-time 6.3918, funding all-time +1.0549, open 9. Separate paper books; not a promoted portfolio.

## Staging paper books (testnet/smoke evidence only)

| Account | Strategy | Equity (realised) | Closed | Open | PnL | Fees | Funding |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | adaptive | 99.1109 | 11 | 0 | -0.9903 | 0.5046 | 0.1013 |
| 2 | gold_oil | 100.0376 | 0 | 1 | 0.0 | 0.0 | 0.0376 |
| 3 | gold_oil | 100.0376 | 0 | 1 | 0.0 | 0.0 | 0.0376 |
| 4 | adaptive | 100.0 | 0 | 0 | 0.0 | 0.0 | 0.0 |
| 5 | supply_demand | 100.0 | 0 | 0 | 0.0 | 0.0 | 0.0 |

## Verification checks

- PASS `all_c2_vol_books_verified`: {'c2_original': True, 'c2_ft': True, 'c2_short': True, 'vol_funding': True}
- PASS `staging_db_verified`: {'ok': True, 'checks': [{'name': 'staging_db.readable', 'ok': True, 'detail': {'books': 5}}, {'name': 'staging_db.funding_coverage_complete', 'ok': True, 'detail': {'gaps': 0}}]}
- PASS `all_books_readable`: {'c2_original': True, 'c2_ft': True, 'c2_short': True, 'vol_funding': True}
- PASS `services_active_at_report`: {'vizhi-staging-engine': 'active', 'vizhi-staging-web': 'active', 'vizhi-c2-paper': 'active', 'vizhi-c2-ft-paper': 'active', 'vizhi-c2-short-paper': 'active', 'vizhi-vol-fund-paper': 'active', 'vizhi-stability-monitor': 'active', 'vizhi-collector': 'active', 'vizhi-v16-1-report.timer': 'active'}

## Safety

Read-only observation; no real-money orders; no live trading enabled; no strategy/config/risk change; no strategy promotion.
