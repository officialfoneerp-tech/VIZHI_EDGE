# VIZHI EDGE V16.7 - 24-HOUR RELEASE ACCEPTANCE

Release: `v16.7` · window `20261230T1019Z-24h`

Generated: 2026-12-31T18:05:37.122663+00:00

| Item | Value |
|---|---|
| Window | 2026-12-30T10:19:28.099497+00:00 → 2026-12-31T10:19:28.099497+00:00 |
| Expected samples | 97 |
| Collected samples | 97 |
| Matched slots | 96 |
| Missing slots | 1 |
| Failed samples | 2 |
| Duplicate-slot records | 1 |
| Observation duration complete | False |
| Verdict | **FAIL** |

## Acceptance failures

- observation duration incomplete
- missing samples: 1
- failed samples: 2
- monitor restarts: 2
- service identity: vizhi-c2-paper: pid changed; vizhi-c2-paper: invocation changed; vizhi-staging-engine: pid changed; vizhi-staging-engine: invocation changed; vizhi-staging-web: pid changed; vizhi-staging-web: invocation changed
- host reboot during/after the baseline
- running commit differs from the baseline deployment
- collector continuity: baseline pids [1861415, 1861425], current [1050, 1303], log readable True, runs 4/4, bad 0, max gap 21602.402608
- C2 state reports an error

### Failed samples

| Timestamp | ok | critical | source |
|---|---|---|---|
| 2026-12-31T06:24:47.978519+00:00 | False | checks_not_asserted, dashboard, monitor_restart, service_restart, services | monitor.jsonl |
| 2026-12-31T06:39:38.937333+00:00 | False | service_restart | monitor.jsonl |

## Baseline

- Deployed commit: `cbf4dee8f5bff83804903d78f7953929930eb3d6`
- Baseline accepted at: 2026-12-17T10:19:41.791114+00:00
- Baseline window start: 2026-12-17T10:19:28.099497+00:00
- Service identity changes: [{'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: pid changed'}, {'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: invocation changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: pid changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: invocation changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: pid changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: invocation changed'}]
- Host reboot: True

## Monitoring audit

- Sources read: `monitor.jsonl`
- First/last sample: 2026-12-30T10:17:42.789413+00:00 / 2026-12-31T10:09:42.622816+00:00
- Gap events > interval+120 s: 0
- In-sample restarts: ['2026-12-31T06:24:47.978519+00:00', '2026-12-31T06:39:38.937333+00:00']
- Numbering resets: none
- Collector: baseline pids [1861415, 1861425], current [1050, 1303], runs 4, bad 0

## Financial integrity

- Final runtime verification ok: True
- Failed checks: none
- Fingerprint changed fields: ['funding_coverage_rows', 'paper_fees', 'paper_funding_rows', 'paper_funding_rows_distinct', 'paper_funding_total', 'paper_realised_pnl', 'trades_rows']
- Funding ledger total: 0.24762756742

## Paper performance — fixed observation window

Measured from rows whose own timestamps fall inside the window.

```json
{
  "source": "rows timestamped inside the observation window",
  "window": {
    "start": "2026-12-30T10:19:28.099497+00:00",
    "end": "2026-12-31T10:19:28.099497+00:00"
  },
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "equity_at_window_open": 94.9537641848,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0,
      "equity_at_window_close": 94.9537641848,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 0
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0718393568,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0135651923,
      "equity_at_window_close": 100.0854045491,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0718393568,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0135651923,
      "equity_at_window_close": 100.0854045491,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    }
  ],
  "c2": {
    "equity_at_window_open": 977.4464,
    "equity_at_window_close": 960.0111,
    "change_in_window": -17.4353,
    "max_drawdown_in_window_pct": 1.985,
    "open_positions_at_window_close": 3,
    "snapshots_in_window": 288
  }
}
```

## Post-window cumulative snapshot (not the window)

Report-time cumulative state; kept separate so a window is never presented as lifetime performance.

```json
{
  "as_of": "2026-12-31T18:05:37.122663+00:00",
  "note": "cumulative snapshot at report time, not the window",
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "start_equity": 100.0,
      "closed_trades_cumulative": 15,
      "realised_pnl_cumulative": -5.1215324682,
      "fees_cumulative": 0.7239822015,
      "funding_cumulative": 0.075296653,
      "equity_cumulative": 94.9537641848
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0861654572,
      "equity_cumulative": 100.0861654572
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0861654572,
      "equity_cumulative": 100.0861654572
    }
  ],
  "c2": {
    "cycles": 7151,
    "equity": 976.0409,
    "start_equity": 1000.0,
    "cash": 965.8073660465284,
    "open_positions": 3,
    "error": [
      "BTC/USDT:USDT: fetch NetworkError",
      "XRP/USDT:USDT: fetch NetworkError",
      "DOGE/USDT:USDT: fetch NetworkError",
      "ADA/USDT:USDT: fetch NetworkError",
      "BTC/USDT:USDT: fetch NetworkError",
      "BTC/USDT:USDT: fetch NetworkError",
      "XRP/USDT:USDT: fetch NetworkError",
      "DOGE/USDT:USDT: fetch NetworkError",
      "ADA/USDT:USDT: fetch NetworkError",
      "BNB/USDT:USDT: fetch NetworkError",
      "LTC/USDT:USDT: fetch NetworkError",
      "BTC/USDT:USDT: fetch NetworkError",
      "BTC/USDT:USDT: fetch NetworkError",
      "ETH/USDT:USDT: fetch NetworkError",
      "XRP/USDT:USDT: fetch NetworkError",
      "DOGE/USDT:USDT: fetch NetworkError",
      "ADA/USDT:USDT: fetch NetworkError",
      "BNB/USDT:USDT: fetch NetworkError",
      "LTC/USDT:USDT: fetch NetworkError",
      "BTC/USDT:USDT: fetch NetworkError",
      "ETH/USDT:USDT: fetch NetworkError",
      "SOL/USDT:USDT: fetch NetworkError",
      "XRP/USDT:USDT: fetch NetworkError",
      "DOGE/USDT:USDT: fetch NetworkError",
      "ADA/USDT:USDT: fetch NetworkError",
      "BTC/USDT:USDT: fetch NetworkError",
      "ETH/USDT:USDT: fetch NetworkError",
      "SOL/USDT:USDT: fetch NetworkError",
      "BTC/USDT:USDT: fetch NetworkError",
      "BTC/USDT:USDT: fetch NetworkError",
      "ETH/USDT:USDT: fetch NetworkError",
      "SOL/USDT:USDT: fetch NetworkError",
      "XRP/USDT:USDT: fetch NetworkError",
      "DOGE/USDT:USDT: fetch NetworkError",
      "BTC/USDT:USDT: fetch NetworkError"
    ]
  }
}
```

## Discipline

No deployment, service restart, collector interruption, financial record deletion or real-money order was performed by this report.

Raw evidence: `/home/ubuntu/edge/components/report-v16-1/research/external_tech/evidence/releases/v16.7/20261230T1019Z-24h/raw_monitor.jsonl`
Summary: `/home/ubuntu/edge/components/report-v16-1/research/external_tech/evidence/releases/v16.7/20261230T1019Z-24h/summary.json`
