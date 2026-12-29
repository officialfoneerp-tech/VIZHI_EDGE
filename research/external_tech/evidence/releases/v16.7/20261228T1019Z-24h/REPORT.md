# VIZHI EDGE V16.7 - 24-HOUR RELEASE ACCEPTANCE

Release: `v16.7` · window `20261228T1019Z-24h`

Generated: 2026-12-29T18:09:00.184982+00:00

| Item | Value |
|---|---|
| Window | 2026-12-28T10:19:28.099497+00:00 → 2026-12-29T10:19:28.099497+00:00 |
| Expected samples | 97 |
| Collected samples | 97 |
| Matched slots | 97 |
| Missing slots | 0 |
| Failed samples | 14 |
| Duplicate-slot records | 0 |
| Observation duration complete | True |
| Verdict | **FAIL** |

## Acceptance failures

- failed samples: 14
- service identity: vizhi-c2-paper: pid changed; vizhi-c2-paper: invocation changed; vizhi-staging-engine: pid changed; vizhi-staging-engine: invocation changed; vizhi-staging-web: pid changed; vizhi-staging-web: invocation changed
- host reboot during/after the baseline
- running commit differs from the baseline deployment
- collector continuity: baseline pids [1861415, 1861425], current [1050, 1303], log readable True, runs 4/4, bad 0, max gap 21601.430244
- C2 state reports an error

### Failed samples

| Timestamp | ok | critical | source |
|---|---|---|---|
| 2026-12-28T10:19:26.902203+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T10:34:31.947697+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T10:49:26.878530+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T11:04:26.843226+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T11:19:26.819303+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T11:34:26.827271+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T11:49:31.528830+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T12:04:26.959424+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T12:19:26.884931+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T12:34:26.829189+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T12:49:26.815355+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T13:04:36.619407+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T13:19:26.852992+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |
| 2026-12-28T13:34:26.827762+00:00 | False | dashboard, errors_since_start, checks_not_asserted | monitor.jsonl |

## Baseline

- Deployed commit: `cbf4dee8f5bff83804903d78f7953929930eb3d6`
- Baseline accepted at: 2026-12-17T10:19:41.791114+00:00
- Baseline window start: 2026-12-17T10:19:28.099497+00:00
- Service identity changes: [{'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: pid changed'}, {'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: invocation changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: pid changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: invocation changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: pid changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: invocation changed'}]
- Host reboot: True

## Monitoring audit

- Sources read: `monitor.jsonl`
- First/last sample: 2026-12-28T10:19:26.902203+00:00 / 2026-12-29T10:19:34.547258+00:00
- Gap events > interval+120 s: 0
- In-sample restarts: none
- Numbering resets: none
- Collector: baseline pids [1861415, 1861425], current [1050, 1303], runs 4, bad 0

## Financial integrity

- Final runtime verification ok: True
- Failed checks: none
- Fingerprint changed fields: ['funding_coverage_rows', 'paper_fees', 'paper_funding_rows', 'paper_funding_rows_distinct', 'paper_funding_total', 'paper_realised_pnl', 'trades_rows']
- Funding ledger total: 0.191045162837

## Paper performance — fixed observation window

Measured from rows whose own timestamps fall inside the window.

```json
{
  "source": "rows timestamped inside the observation window",
  "window": {
    "start": "2026-12-28T10:19:28.099497+00:00",
    "end": "2026-12-29T10:19:28.099497+00:00"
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
      "equity_at_window_open": 100.044639181,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.007541588,
      "equity_at_window_close": 100.0521807689,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.044639181,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.007541588,
      "equity_at_window_close": 100.0521807689,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    }
  ],
  "c2": {
    "equity_at_window_open": 975.8385,
    "equity_at_window_close": 978.8766,
    "change_in_window": 3.0381,
    "max_drawdown_in_window_pct": 0.0,
    "open_positions_at_window_close": 1,
    "snapshots_in_window": 288
  }
}
```

## Post-window cumulative snapshot (not the window)

Report-time cumulative state; kept separate so a window is never presented as lifetime performance.

```json
{
  "as_of": "2026-12-29T18:09:00.184982+00:00",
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
      "funding_cumulative": 0.0578742549,
      "equity_cumulative": 100.0578742549
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0578742549,
      "equity_cumulative": 100.0578742549
    }
  ],
  "c2": {
    "cycles": 6576,
    "equity": 979.8006,
    "start_equity": 1000.0,
    "cash": 975.8554087523836,
    "open_positions": 1,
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

Raw evidence: `/home/ubuntu/edge/components/report-v16-1/research/external_tech/evidence/releases/v16.7/20261228T1019Z-24h/raw_monitor.jsonl`
Summary: `/home/ubuntu/edge/components/report-v16-1/research/external_tech/evidence/releases/v16.7/20261228T1019Z-24h/summary.json`
