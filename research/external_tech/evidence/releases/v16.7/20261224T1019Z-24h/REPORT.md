# VIZHI EDGE V16.7 - 24-HOUR RELEASE ACCEPTANCE

Release: `v16.7` · window `20261224T1019Z-24h`

Generated: 2026-12-25T18:08:44.730703+00:00

| Item | Value |
|---|---|
| Window | 2026-12-24T10:19:28.099497+00:00 → 2026-12-25T10:19:28.099497+00:00 |
| Expected samples | 97 |
| Collected samples | 97 |
| Matched slots | 93 |
| Missing slots | 4 |
| Failed samples | 10 |
| Duplicate-slot records | 4 |
| Observation duration complete | False |
| Verdict | **FAIL** |

## Acceptance failures

- observation duration incomplete
- missing samples: 4
- failed samples: 10
- monitoring gaps: 5
- monitor restarts: 5
- service identity: vizhi-c2-paper: pid changed; vizhi-c2-paper: invocation changed; vizhi-staging-engine: pid changed; vizhi-staging-engine: invocation changed; vizhi-staging-web: pid changed; vizhi-staging-web: invocation changed
- running commit differs from the baseline deployment
- collector continuity: baseline pids [1861415, 1861425], current [1141247, 1141279], log readable True, runs 5/4, bad 0, max gap 21600.590535
- runtime verification: runtime verification not ok
- C2 state reports an error

### Failed samples

| Timestamp | ok | critical | source |
|---|---|---|---|
| 2026-12-24T13:58:04.097984+00:00 | False | heartbeat, dashboard, checks_not_asserted | monitor.jsonl |
| 2026-12-24T14:10:57.546737+00:00 | False | errors_since_start | monitor.jsonl |
| 2026-12-24T19:41:49.224276+00:00 | False | dashboard, checks_not_asserted | monitor.jsonl |
| 2026-12-24T20:09:46.041619+00:00 | False | customer_heartbeat, heartbeat, service_restart, services | monitor.jsonl |
| 2026-12-24T20:11:04.009162+00:00 | False | funding_observability | monitor.jsonl |
| 2026-12-24T20:44:40.432489+00:00 | False | heartbeat, customer_heartbeat, funding_observability, dashboard, checks_not_asserted | monitor.jsonl |
| 2026-12-24T21:14:37.832170+00:00 | False | checks_not_asserted, customer_heartbeat, dashboard, errors_since_start, funding_observability, heartbeat, service_restart | monitor.jsonl |
| 2026-12-24T21:39:09.609504+00:00 | False | customer_heartbeat, funding_observability, heartbeat, service_restart | monitor.jsonl |
| 2026-12-25T06:16:28.180071+00:00 | False | monitor_restart, service_restart | monitor.jsonl |
| 2026-12-25T06:17:21.432056+00:00 | False | monitor_restart, service_restart | monitor.jsonl |

## Baseline

- Deployed commit: `cbf4dee8f5bff83804903d78f7953929930eb3d6`
- Baseline accepted at: 2026-12-17T10:19:41.791114+00:00
- Baseline window start: 2026-12-17T10:19:28.099497+00:00
- Service identity changes: [{'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: pid changed'}, {'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: invocation changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: pid changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: invocation changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: pid changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: invocation changed'}]
- Host reboot: False

## Monitoring audit

- Sources read: `monitor.jsonl`
- First/last sample: 2026-12-24T10:26:02.549611+00:00 / 2026-12-25T10:17:17.413028+00:00
- Gap events > interval+120 s: 5
- In-sample restarts: ['2026-12-24T20:09:46.041619+00:00', '2026-12-24T21:14:37.832170+00:00', '2026-12-24T21:39:09.609504+00:00', '2026-12-25T06:16:28.180071+00:00', '2026-12-25T06:17:21.432056+00:00']
- Numbering resets: none
- Collector: baseline pids [1861415, 1861425], current [1141247, 1141279], runs 5, bad 0

## Financial integrity

- Final runtime verification ok: False
- Failed checks: ['errors_since_start']
- Fingerprint changed fields: ['paper_funding_rows', 'paper_funding_rows_distinct', 'paper_funding_total']
- Funding ledger total: 0.182767901115

## Paper performance — fixed observation window

Measured from rows whose own timestamps fall inside the window.

```json
{
  "source": "rows timestamped inside the observation window",
  "window": {
    "start": "2026-12-24T10:19:28.099497+00:00",
    "end": "2026-12-25T10:19:28.099497+00:00"
  },
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "equity_at_window_open": 99.1109450915,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0,
      "equity_at_window_close": 99.1109450915,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 0
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0383877091,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0023612842,
      "equity_at_window_close": 100.0407489933,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0383877091,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0023612842,
      "equity_at_window_close": 100.0407489933,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    }
  ],
  "c2": {
    "equity_at_window_open": 979.7163,
    "equity_at_window_close": 975.8385,
    "change_in_window": -3.8778,
    "max_drawdown_in_window_pct": 0.396,
    "open_positions_at_window_close": 0,
    "snapshots_in_window": 280
  }
}
```

## Post-window cumulative snapshot (not the window)

Report-time cumulative state; kept separate so a window is never presented as lifetime performance.

```json
{
  "as_of": "2026-12-25T18:08:44.730703+00:00",
  "note": "cumulative snapshot at report time, not the window",
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "start_equity": 100.0,
      "closed_trades_cumulative": 11,
      "realised_pnl_cumulative": -0.9903248229,
      "fees_cumulative": 0.5045659914,
      "funding_cumulative": 0.1012699144,
      "equity_cumulative": 99.1109450915
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0407489933,
      "equity_cumulative": 100.0407489933
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0407489933,
      "equity_cumulative": 100.0407489933
    }
  ],
  "c2": {
    "cycles": 5505,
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
      "DOGE/USDT:USDT: fetch NetworkError"
    ]
  }
}
```

## Discipline

No deployment, service restart, collector interruption, financial record deletion or real-money order was performed by this report.

Raw evidence: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.7/20261224T1019Z-24h/raw_monitor.jsonl`
Summary: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.7/20261224T1019Z-24h/summary.json`
