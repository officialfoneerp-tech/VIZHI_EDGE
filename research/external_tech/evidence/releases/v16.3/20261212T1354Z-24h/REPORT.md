# VIZHI EDGE V16.3 - 24-HOUR RELEASE ACCEPTANCE

Release: `v16.3` · window `20261212T1354Z-24h`

Generated: 2026-12-13T14:06:00.255667+00:00

| Item | Value |
|---|---|
| Window | 2026-12-12T13:54:53.399947+00:00 → 2026-12-13T13:54:53.399947+00:00 |
| Expected samples | 97 |
| Collected samples | 99 |
| Matched slots | 97 |
| Missing slots | 0 |
| Failed samples | 5 |
| Duplicate-slot records | 2 |
| Observation duration complete | True |
| Verdict | **FAIL** |

## Acceptance failures

- failed samples: 5
- monitor restarts: 3
- service identity: vizhi-c2-paper: pid changed; vizhi-c2-paper: invocation changed; vizhi-staging-engine: pid changed; vizhi-staging-engine: invocation changed; vizhi-staging-web: pid changed; vizhi-staging-web: invocation changed
- host reboot during/after the baseline
- collector continuity: baseline pids [719666], current [], log readable True, runs 1/4, bad 0, max gap None

### Failed samples

| Timestamp | ok | critical | source |
|---|---|---|---|
| 2026-12-12T13:54:53.399947+00:00 | False | funding_observability | monitor.jsonl |
| 2026-12-12T18:31:07.416978+00:00 | False | host_reboot, monitor_restart, service_restart | monitor.jsonl |
| 2026-12-12T18:33:46.442395+00:00 | False | funding_observability, monitor_restart, service_restart, services | monitor.jsonl |
| 2026-12-12T18:35:06.980518+00:00 | False | funding_observability, host_reboot, monitor_restart, service_restart | monitor.jsonl |
| 2026-12-13T02:04:55.838962+00:00 | False | funding_observability | monitor.jsonl |

## Baseline

- Deployed commit: `937f4b971440927fa1868052bd280884e4b3da7a`
- Baseline accepted at: 2026-12-12T13:55:27.860270+00:00
- Baseline window start: 2026-12-12T13:54:53.399947+00:00
- Service identity changes: [{'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: pid changed'}, {'unit': 'vizhi-c2-paper', 'reason': 'vizhi-c2-paper: invocation changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: pid changed'}, {'unit': 'vizhi-staging-engine', 'reason': 'vizhi-staging-engine: invocation changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: pid changed'}, {'unit': 'vizhi-staging-web', 'reason': 'vizhi-staging-web: invocation changed'}]
- Host reboot: True

## Monitoring audit

- Sources read: `monitor.jsonl`
- First/last sample: 2026-12-12T13:54:53.399947+00:00 / 2026-12-13T13:49:54.463999+00:00
- Gap events > interval+120 s: 0
- In-sample restarts: ['2026-12-12T18:31:07.416978+00:00', '2026-12-12T18:33:46.442395+00:00', '2026-12-12T18:35:06.980518+00:00']
- Numbering resets: none
- Collector: baseline pids [719666], current [], runs 1, bad 0

## Financial integrity

- Final runtime verification ok: True
- Failed checks: none
- Fingerprint changed fields: ['funding_coverage_unresolved', 'paper_funding_rows', 'paper_funding_rows_distinct']
- Funding ledger total: 0.092945338575

## Paper performance — fixed observation window

Measured from rows whose own timestamps fall inside the window.

```json
{
  "source": "rows timestamped inside the observation window",
  "window": {
    "start": "2026-12-12T13:54:53.399947+00:00",
    "end": "2026-12-13T13:54:53.399947+00:00"
  },
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "equity_at_window_open": 104.4800301248,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0,
      "equity_at_window_close": 104.4800301248,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 0
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0010071834,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0,
      "equity_at_window_close": 100.0010071834,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0010071834,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0,
      "equity_at_window_close": 100.0010071834,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    }
  ],
  "c2": {
    "equity_at_window_open": 1013.6787,
    "equity_at_window_close": 1013.8308,
    "change_in_window": 0.1521,
    "max_drawdown_in_window_pct": 1.199,
    "open_positions_at_window_close": 5,
    "snapshots_in_window": 289
  }
}
```

## Post-window cumulative snapshot (not the window)

Report-time cumulative state; kept separate so a window is never presented as lifetime performance.

```json
{
  "as_of": "2026-12-13T14:06:00.255667+00:00",
  "note": "cumulative snapshot at report time, not the window",
  "staging_books": [
    {
      "user_id": 1,
      "strategy": "adaptive",
      "start_equity": 100.0,
      "closed_trades_cumulative": 6,
      "realised_pnl_cumulative": 4.389099153,
      "fees_cumulative": 0.2621887822,
      "funding_cumulative": 0.0909309718,
      "equity_cumulative": 104.4800301248
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0010071834,
      "equity_cumulative": 100.0010071834
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0010071834,
      "equity_cumulative": 100.0010071834
    }
  ],
  "c2": {
    "cycles": 2033,
    "equity": 1013.8308,
    "start_equity": 1000.0,
    "cash": 1010.0452965192043,
    "open_positions": 5,
    "error": null
  }
}
```

## Discipline

No deployment, service restart, collector interruption, financial record deletion or real-money order was performed by this report.

Raw evidence: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.3/20261212T1354Z-24h/raw_monitor.jsonl`
Summary: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.3/20261212T1354Z-24h/summary.json`
