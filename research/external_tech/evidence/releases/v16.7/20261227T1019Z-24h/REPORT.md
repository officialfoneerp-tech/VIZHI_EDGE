# VIZHI EDGE V16.7 - 24-HOUR RELEASE ACCEPTANCE

Release: `v16.7` · window `20261227T1019Z-24h`

Generated: 2026-12-28T18:09:04.005037+00:00

| Item | Value |
|---|---|
| Window | 2026-12-27T10:19:28.099497+00:00 → 2026-12-28T10:19:28.099497+00:00 |
| Expected samples | 97 |
| Collected samples | 80 |
| Matched slots | 80 |
| Missing slots | 17 |
| Failed samples | 76 |
| Duplicate-slot records | 0 |
| Observation duration complete | False |
| Verdict | **FAIL** |

## Acceptance failures

- observation duration incomplete
- missing samples: 17
- failed samples: 76
- monitor restarts: 2
- service identity: vizhi-c2-paper: pid changed; vizhi-c2-paper: invocation changed; vizhi-staging-engine: pid changed; vizhi-staging-engine: invocation changed; vizhi-staging-web: pid changed; vizhi-staging-web: invocation changed
- host reboot during/after the baseline
- running commit differs from the baseline deployment
- collector continuity: baseline pids [1861415, 1861425], current [1050, 1303], log readable True, runs 4/4, bad 0, max gap 21604.147948
- C2 state reports an error

### Failed samples

| Timestamp | ok | critical | source |
|---|---|---|---|
| 2026-12-27T14:34:44.686081+00:00 | False | customer_heartbeat, funding_financial, heartbeat, host_reboot, monitor_gap, monitor_restart, service_restart | monitor.jsonl |
| 2026-12-27T14:49:27.595106+00:00 | False | service_restart | monitor.jsonl |
| 2026-12-27T16:04:26.791399+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T16:19:26.769278+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T16:34:26.842526+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T16:49:26.772942+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T17:04:30.670097+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T17:19:26.769516+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T17:34:26.813403+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T17:49:26.796229+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T18:04:26.775862+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T18:19:30.538145+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T18:34:26.773273+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T18:49:26.786951+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T19:04:26.941184+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T19:19:26.789589+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T19:34:30.728382+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T19:49:26.773656+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T20:04:26.893871+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T20:19:26.769095+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T20:34:26.769880+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T20:49:30.774030+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T21:04:26.810969+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T21:19:26.769632+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-27T21:34:26.858240+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |

## Baseline

- Deployed commit: `cbf4dee8f5bff83804903d78f7953929930eb3d6`
- Baseline accepted at: 2026-12-17T10:19:41.791114+00:00
- Baseline window start: 2026-12-17T10:19:28.099497+00:00
- Service identity changes: [{'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: pid changed'}, {'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: invocation changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: pid changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: invocation changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: pid changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: invocation changed'}]
- Host reboot: True

## Monitoring audit

- Sources read: `monitor.jsonl`
- First/last sample: 2026-12-27T14:34:44.686081+00:00 / 2026-12-28T10:19:26.902203+00:00
- Gap events > interval+120 s: 0
- In-sample restarts: ['2026-12-27T14:34:44.686081+00:00', '2026-12-27T14:49:27.595106+00:00']
- Numbering resets: none
- Collector: baseline pids [1861415, 1861425], current [1050, 1303], runs 4, bad 0

## Financial integrity

- Final runtime verification ok: True
- Failed checks: none
- Fingerprint changed fields: ['funding_coverage_rows', 'paper_fees', 'paper_funding_rows', 'paper_funding_rows_distinct', 'paper_funding_total', 'paper_realised_pnl', 'trades_rows']
- Funding ledger total: 0.172051968307

## Paper performance — fixed observation window

Measured from rows whose own timestamps fall inside the window.

```json
{
  "source": "rows timestamped inside the observation window",
  "window": {
    "start": "2026-12-27T10:19:28.099497+00:00",
    "end": "2026-12-28T10:19:28.099497+00:00"
  },
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "equity_at_window_open": 98.053783212,
      "closed_trades_in_window": 3,
      "realised_pnl_in_window": -3.0772001987,
      "fees_in_window": 0.1565182145,
      "funding_in_window": -0.0228188286,
      "equity_at_window_close": 94.9537641848,
      "max_drawdown_in_window_pct": 3.138,
      "open_positions_at_window_close": 0
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0407489933,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0038901876,
      "equity_at_window_close": 100.044639181,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0407489933,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0038901876,
      "equity_at_window_close": 100.044639181,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    }
  ],
  "c2": {
    "equity_at_window_open": 975.8385,
    "equity_at_window_close": 975.8385,
    "change_in_window": 0.0,
    "max_drawdown_in_window_pct": 0.0,
    "open_positions_at_window_close": 0,
    "snapshots_in_window": 237
  }
}
```

## Post-window cumulative snapshot (not the window)

Report-time cumulative state; kept separate so a window is never presented as lifetime performance.

```json
{
  "as_of": "2026-12-28T18:09:04.005037+00:00",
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
      "funding_cumulative": 0.0483776577,
      "equity_cumulative": 100.0483776577
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0483776577,
      "equity_cumulative": 100.0483776577
    }
  ],
  "c2": {
    "cycles": 6289,
    "equity": 975.8385,
    "start_equity": 1000.0,
    "cash": 975.8384874107657,
    "open_positions": 0,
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

Raw evidence: `/home/ubuntu/edge/components/report-v16-1/research/external_tech/evidence/releases/v16.7/20261227T1019Z-24h/raw_monitor.jsonl`
Summary: `/home/ubuntu/edge/components/report-v16-1/research/external_tech/evidence/releases/v16.7/20261227T1019Z-24h/summary.json`
