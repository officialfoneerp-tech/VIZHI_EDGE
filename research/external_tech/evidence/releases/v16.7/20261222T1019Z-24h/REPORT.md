# VIZHI EDGE V16.7 - 24-HOUR RELEASE ACCEPTANCE

Release: `v16.7` · window `20261222T1019Z-24h`

Generated: 2026-12-23T18:07:40.909044+00:00

| Item | Value |
|---|---|
| Window | 2026-12-22T10:19:28.099497+00:00 → 2026-12-23T10:19:28.099497+00:00 |
| Expected samples | 97 |
| Collected samples | 96 |
| Matched slots | 96 |
| Missing slots | 1 |
| Failed samples | 0 |
| Duplicate-slot records | 0 |
| Observation duration complete | False |
| Verdict | **FAIL** |

## Acceptance failures

- observation duration incomplete
- missing samples: 1
- running commit differs from the baseline deployment
- runtime verification: runtime verification not ok
- C2 state reports an error

## Baseline

- Deployed commit: `cbf4dee8f5bff83804903d78f7953929930eb3d6`
- Baseline accepted at: 2026-12-17T10:19:41.791114+00:00
- Baseline window start: 2026-12-17T10:19:28.099497+00:00
- Service identity changes: none
- Host reboot: False

## Monitoring audit

- Sources read: `monitor.jsonl`
- First/last sample: 2026-12-22T10:25:55.589639+00:00 / 2026-12-23T10:10:54.870475+00:00
- Gap events > interval+120 s: 0
- In-sample restarts: none
- Numbering resets: none
- Collector: baseline pids [1861415, 1861425], current [1861415, 1861425], runs 4, bad 0

## Financial integrity

- Final runtime verification ok: False
- Failed checks: ['errors_since_start']
- Fingerprint changed fields: ['paper_funding_rows', 'paper_funding_rows_distinct', 'paper_funding_total']
- Funding ledger total: 0.170941442293

## Paper performance — fixed observation window

Measured from rows whose own timestamps fall inside the window.

```json
{
  "source": "rows timestamped inside the observation window",
  "window": {
    "start": "2026-12-22T10:19:28.099497+00:00",
    "end": "2026-12-23T10:19:28.099497+00:00"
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
      "equity_at_window_open": 100.0219691143,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0092913566,
      "equity_at_window_close": 100.0312604709,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0219691143,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0092913566,
      "equity_at_window_close": 100.0312604709,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    }
  ],
  "c2": {
    "equity_at_window_open": 996.2974,
    "equity_at_window_close": 983.9615,
    "change_in_window": -12.3359,
    "max_drawdown_in_window_pct": 1.269,
    "open_positions_at_window_close": 2,
    "snapshots_in_window": 288
  }
}
```

## Post-window cumulative snapshot (not the window)

Report-time cumulative state; kept separate so a window is never presented as lifetime performance.

```json
{
  "as_of": "2026-12-23T18:07:40.909044+00:00",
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
      "funding_cumulative": 0.0348357639,
      "equity_cumulative": 100.0348357639
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0348357639,
      "equity_cumulative": 100.0348357639
    }
  ],
  "c2": {
    "cycles": 4957,
    "equity": 988.2084,
    "start_equity": 1000.0,
    "cash": 985.9475938513234,
    "open_positions": 2,
    "error": [
      "BTC/USDT:USDT: fetch NetworkError",
      "XRP/USDT:USDT: fetch NetworkError",
      "DOGE/USDT:USDT: fetch NetworkError",
      "ADA/USDT:USDT: fetch NetworkError"
    ]
  }
}
```

## Discipline

No deployment, service restart, collector interruption, financial record deletion or real-money order was performed by this report.

Raw evidence: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.7/20261222T1019Z-24h/raw_monitor.jsonl`
Summary: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.7/20261222T1019Z-24h/summary.json`
