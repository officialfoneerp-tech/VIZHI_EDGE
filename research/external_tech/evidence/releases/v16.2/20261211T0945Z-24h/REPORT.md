# VIZHI EDGE V16.2 - 24-HOUR RELEASE ACCEPTANCE

Release: `v16.2` · window `20261211T0945Z-24h`

Generated: 2026-12-12T11:02:19.698489+00:00

| Item | Value |
|---|---|
| Window | 2026-12-11T09:45:22.065099+00:00 → 2026-12-12T09:45:22.065099+00:00 |
| Expected samples | 97 |
| Collected samples | 97 |
| Matched slots | 97 |
| Missing slots | 0 |
| Failed samples | 6 |
| Duplicate-slot records | 0 |
| Observation duration complete | True |
| Verdict | **FAIL** |

## Acceptance failures

- failed samples: 6

### Failed samples

| Timestamp | ok | critical | source |
|---|---|---|---|
| 2026-12-11T12:00:16.765158+00:00 | False | funding_financial | monitor.jsonl |
| 2026-12-11T16:00:17.730049+00:00 | False | funding_financial | monitor.jsonl |
| 2026-12-11T20:00:16.344434+00:00 | False | funding_financial | monitor.jsonl |
| 2026-12-12T00:00:15.691833+00:00 | False | funding_financial | monitor.jsonl |
| 2026-12-12T04:00:15.916170+00:00 | False | funding_financial | monitor.jsonl |
| 2026-12-12T08:00:15.864161+00:00 | False | funding_financial | monitor.jsonl |

## Baseline

- Deployed commit: `1eac8ddda287021e432957a3aacf87abd5ac3b1a`
- Baseline accepted at: 2026-12-11T09:47:37.841393+00:00
- Baseline window start: 2026-12-11T09:45:22.065099+00:00
- Service identity changes: none
- Host reboot: False

## Monitoring audit

- Sources read: `monitor.jsonl`
- First/last sample: 2026-12-11T09:45:22.065099+00:00 / 2026-12-12T09:45:16.584288+00:00
- Gap events > interval+120 s: 0
- In-sample restarts: none
- Numbering resets: none
- Collector: baseline pids [719666], current [719666], runs 4, bad 0

## Financial integrity

- Final runtime verification ok: True
- Failed checks: none
- Fingerprint changed fields: ['paper_funding_rows', 'paper_funding_rows_distinct']
- Funding ledger total: 0.092945338575

## Paper performance — fixed observation window

Measured from rows whose own timestamps fall inside the window.

```json
{
  "source": "rows timestamped inside the observation window",
  "window": {
    "start": "2026-12-11T09:45:22.065099+00:00",
    "end": "2026-12-12T09:45:22.065099+00:00"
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
    "equity_at_window_open": 1019.4886,
    "equity_at_window_close": 1014.289,
    "change_in_window": -5.1996,
    "max_drawdown_in_window_pct": 0.525,
    "open_positions_at_window_close": 3,
    "snapshots_in_window": 288
  }
}
```

## Post-window cumulative snapshot (not the window)

Report-time cumulative state; kept separate so a window is never presented as lifetime performance.

```json
{
  "as_of": "2026-12-12T11:02:19.698489+00:00",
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
    "cycles": 1707,
    "equity": 1014.289,
    "start_equity": 1000.0,
    "cash": 1010.003541035352,
    "open_positions": 3,
    "error": null
  }
}
```

## Discipline

No deployment, service restart, collector interruption, financial record deletion or real-money order was performed by this report.

Raw evidence: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.2/20261211T0945Z-24h/raw_monitor.jsonl`
Summary: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.2/20261211T0945Z-24h/summary.json`
