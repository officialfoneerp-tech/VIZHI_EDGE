# V15 — 24-HOUR FINAL REPORT

Generated: 2026-12-11T06:28:39.915798+00:00

| Item | Value |
|---|---|
| Window | 2026-12-09T21:57:24+00:00 → 2026-12-10T21:57:24+00:00 |
| Expected samples | 97 |
| Collected samples | 98 |
| Matched slots | 97 |
| Missing slots | 0 |
| Failed samples | 17 |
| Missed samples reported | 0 |
| Verdict | **FAIL** |
| Strategy performance | OBSERVED (not a profitability qualification) |

## Acceptance failures

- failed samples: 17
- a sample reports a staging service down
- service PID changed: ['vizhi-c2-paper', 'vizhi-staging-engine', 'vizhi-staging-web']

### Failed samples

| Timestamp | ok | critical |
|---|---|---|
| 2026-12-09T22:12:23.225978+00:00 | False | funding_observability |
| 2026-12-09T22:27:22.583127+00:00 | False | funding_observability |
| 2026-12-09T22:42:22.747207+00:00 | False | funding_observability |
| 2026-12-09T22:57:22.611236+00:00 | False | funding_observability |
| 2026-12-09T23:12:23.805513+00:00 | False | funding_observability |
| 2026-12-09T23:27:23.705672+00:00 | False | funding_observability |
| 2026-12-09T23:42:22.855844+00:00 | False | funding_observability |
| 2026-12-09T23:57:22.497499+00:00 | False | funding_observability |
| 2026-12-10T06:27:46.665447+00:00 | False |  |
| 2026-12-10T20:12:39.742690+00:00 | False | funding_observability |
| 2026-12-10T20:27:38.260686+00:00 | False | funding_observability |
| 2026-12-10T20:42:38.173501+00:00 | False | funding_observability |
| 2026-12-10T20:57:38.445632+00:00 | False | funding_observability |
| 2026-12-10T21:12:38.160334+00:00 | False | funding_observability |
| 2026-12-10T21:27:40.105000+00:00 | False | funding_observability |
| 2026-12-10T21:42:38.107865+00:00 | False | funding_observability |
| 2026-12-10T21:57:38.643911+00:00 | False | funding_observability |

## Financial verification

- Final `staging_verify.ok`: **true**; `funding_financial.ok`: **true** for all three books.
- Final ledger: adaptive 21 rows **+0.0909309718**, gold_oil users 2/3 2 rows each **+0.0010071834**.
- Final missing / unexpected / unresolved: **0 / 0 / 0**; mark quality **exact**.
- 16 failed samples are coverage freshness/evidence failures: TUT/USDT and ZK/USDT (new listings, no settlement in the window) and XAU/USDT gold/oil (no settlement in the window). The ledger itself was reconciled at final review.
- 1 additional failed sample is the host-level service restart at 06:27Z, which also changed all staging/C2 PIDs.
- The 24-hour acceptance still **FAILS** because the window is required to have zero failed samples and zero service restarts; final reconciliation does not erase the earlier red samples.

## Monitoring audit

- Source files: 2 (including rotated `monitor.jsonl.1`)
- First/last sample: 2026-12-09T21:57:24.949386+00:00 / 2026-12-10T21:57:38.643911+00:00
- Gap events > interval+120 s: 0
- Service states: {'vizhi-staging-engine': {'MainPID': '1600702', 'NRestarts': '0', 'ActiveState': 'active', 'active': True}, 'vizhi-staging-web': {'MainPID': '1600933', 'NRestarts': '0', 'ActiveState': 'active', 'active': True}, 'vizhi-c2-paper': {'MainPID': '1600928', 'NRestarts': '0', 'ActiveState': 'active', 'active': True}}
- PID changes in samples: ['vizhi-staging-engine', 'vizhi-staging-web', 'vizhi-c2-paper']
- Collector: pids=[719666], runs=4, bad=0
- C2: cycles 1365, equity 1015.4394, cash 994.9068, open positions 5, funding -0.0062102, max DD 2.24%, error None

## Paper performance

```json
{
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "start_equity": 100.0,
      "closed_trades": 6,
      "realised_pnl": 4.389099153,
      "fees": 0.2621887822,
      "funding": 0.0909309718,
      "equity_realised": 104.4800301248,
      "max_drawdown_pct": 2.08
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades": 0,
      "realised_pnl": 0.0,
      "fees": 0.0,
      "funding": 0.0010071834,
      "equity_realised": 100.0010071834,
      "max_drawdown_pct": 0.0
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades": 0,
      "realised_pnl": 0.0,
      "fees": 0.0,
      "funding": 0.0010071834,
      "equity_realised": 100.0010071834,
      "max_drawdown_pct": 0.0
    }
  ],
  "c2": {
    "cycles": 1365,
    "equity": 1015.4394,
    "start_equity": 1000.0,
    "cash": 994.9067925196885,
    "open_positions": 5,
    "funding": -0.006210245501678237,
    "max_drawdown_pct": 2.24,
    "error": null
  }
}
```

## Deployment review

- Accepted deployed commit: `dbea66e7411fe8c6d8a5071aabd09eca91844314`.
- The first attempt at `77a664d` failed runtime acceptance because the funding worker used the default DB path; the automatic rollback could not checkout because a generated metadata cache was dirty. The worker was fixed, the cache was backed up and cleaned, and `dbea66e` passed.

## Automation recovery

- The scheduled oneshot started at 2026-12-10T22:00:10Z and failed at 22:00:15Z with `TypeError: Object of type datetime is not JSON serializable` while writing raw evidence.
- The monitor rotated the first 71 samples into `monitor.jsonl.1`; the remaining samples are in `monitor.jsonl`. The original files were preserved.
- This recovery read all monitor.jsonl* files, matched 97/97 expected slots and did not reset the observation window.
- The monitoring service was not restarted during recovery.

## Discipline

No deployment, service restart, C2/collector interruption, financial record deletion or real-money order was performed by this report job. The staging DB was opened read-only.

Raw sanitized evidence: `research/external_tech/evidence/funding_v14/v15_monitor_24h.jsonl`
Summary: `research/external_tech/evidence/funding_v14/v15_24h_summary.json`
