# VIZHI EDGE V16.7 - 24-HOUR RELEASE ACCEPTANCE

Release: `v16.7` · window `20261226T1019Z-24h`

Generated: 2026-12-27T18:05:53.281172+00:00

| Item | Value |
|---|---|
| Window | 2026-12-26T10:19:28.099497+00:00 → 2026-12-27T10:19:28.099497+00:00 |
| Expected samples | 97 |
| Collected samples | 88 |
| Matched slots | 88 |
| Missing slots | 9 |
| Failed samples | 2 |
| Duplicate-slot records | 0 |
| Observation duration complete | False |
| Verdict | **FAIL** |

## Acceptance failures

- observation duration incomplete
- missing samples: 9
- failed samples: 2
- monitor restarts: 1
- service identity: vizhi-c2-paper: pid changed; vizhi-c2-paper: invocation changed; vizhi-staging-engine: pid changed; vizhi-staging-engine: invocation changed; vizhi-staging-web: pid changed; vizhi-staging-web: invocation changed
- host reboot during/after the baseline
- running commit differs from the baseline deployment
- collector continuity: baseline pids [1861415, 1861425], current [1050, 1303], log readable True, runs 4/4, bad 0, max gap 21601.087532
- runtime verification: runtime verification not ok; checks not asserted
- C2 state reports an error

### Failed samples

| Timestamp | ok | critical | source |
|---|---|---|---|
| 2026-12-26T20:16:19.880366+00:00 | False | customer_heartbeat, heartbeat, host_reboot, monitor_restart, service_restart | monitor.jsonl |
| 2026-12-26T21:01:03.697893+00:00 | False | funding_financial | monitor.jsonl |

## Baseline

- Deployed commit: `cbf4dee8f5bff83804903d78f7953929930eb3d6`
- Baseline accepted at: 2026-12-17T10:19:41.791114+00:00
- Baseline window start: 2026-12-17T10:19:28.099497+00:00
- Service identity changes: [{'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: pid changed'}, {'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: invocation changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: pid changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: invocation changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: pid changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: invocation changed'}]
- Host reboot: True

## Monitoring audit

- Sources read: `monitor.jsonl`
- First/last sample: 2026-12-26T10:22:02.716388+00:00 / 2026-12-27T08:01:03.289561+00:00
- Gap events > interval+120 s: 0
- In-sample restarts: ['2026-12-26T20:16:19.880366+00:00']
- Numbering resets: none
- Collector: baseline pids [1861415, 1861425], current [1050, 1303], runs 4, bad 0

## Financial integrity

- Final runtime verification ok: False
- Failed checks: ['dashboard', 'errors_since_start', 'checks_not_asserted']
- Fingerprint changed fields: ['funding_coverage_rows', 'paper_fees', 'paper_funding_rows', 'paper_funding_rows_distinct', 'paper_funding_total', 'paper_realised_pnl', 'trades_rows']
- Funding ledger total: 0.164664482038

## Paper performance — fixed observation window

Measured from rows whose own timestamps fall inside the window.

```json
{
  "source": "rows timestamped inside the observation window",
  "window": {
    "start": "2026-12-26T10:19:28.099497+00:00",
    "end": "2026-12-27T10:19:28.099497+00:00"
  },
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "equity_at_window_open": 99.1109450915,
      "closed_trades_in_window": 1,
      "realised_pnl_in_window": -1.0540074466,
      "fees_in_window": 0.0628979957,
      "funding_in_window": -0.0031544329,
      "equity_at_window_close": 98.053783212,
      "max_drawdown_in_window_pct": 1.063,
      "open_positions_at_window_close": 1
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0407489933,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0,
      "equity_at_window_close": 100.0407489933,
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
      "funding_in_window": 0.0,
      "equity_at_window_close": 100.0407489933,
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
    "snapshots_in_window": 260
  }
}
```

## Post-window cumulative snapshot (not the window)

Report-time cumulative state; kept separate so a window is never presented as lifetime performance.

```json
{
  "as_of": "2026-12-27T18:05:53.281172+00:00",
  "note": "cumulative snapshot at report time, not the window",
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "start_equity": 100.0,
      "closed_trades_cumulative": 12,
      "realised_pnl_cumulative": -2.0443322695,
      "fees_cumulative": 0.567463987,
      "funding_cumulative": 0.0831664954,
      "equity_cumulative": 98.0388342258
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
    "cycles": 6001,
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

Raw evidence: `/home/ubuntu/edge/components/report-v16-1/research/external_tech/evidence/releases/v16.7/20261226T1019Z-24h/raw_monitor.jsonl`
Summary: `/home/ubuntu/edge/components/report-v16-1/research/external_tech/evidence/releases/v16.7/20261226T1019Z-24h/summary.json`
