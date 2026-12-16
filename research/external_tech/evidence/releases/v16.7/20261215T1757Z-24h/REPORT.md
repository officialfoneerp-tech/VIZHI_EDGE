# VIZHI EDGE V16.7 - 24-HOUR RELEASE ACCEPTANCE

Release: `v16.7` · window `20261215T1757Z-24h`

Generated: 2026-12-16T18:09:36.155021+00:00

| Item | Value |
|---|---|
| Window | 2026-12-15T17:57:25.319926+00:00 → 2026-12-16T17:57:25.319926+00:00 |
| Expected samples | 97 |
| Collected samples | 97 |
| Matched slots | 97 |
| Missing slots | 0 |
| Failed samples | 0 |
| Duplicate-slot records | 0 |
| Observation duration complete | True |
| Verdict | **FAIL** |

## Acceptance failures

- baseline C2 continuity missing

## Baseline

- Deployed commit: `cbf4dee8f5bff83804903d78f7953929930eb3d6`
- Baseline accepted at: 2026-12-15T17:57:30.603959+00:00
- Baseline window start: 2026-12-15T17:57:25.319926+00:00
- Service identity changes: none
- Host reboot: False

## Monitoring audit

- Sources read: `monitor.jsonl`
- First/last sample: 2026-12-15T17:57:25.319926+00:00 / 2026-12-16T17:57:18.659569+00:00
- Gap events > interval+120 s: 0
- In-sample restarts: none
- Numbering resets: none
- Collector: baseline pids [1172088, 1172103], current [1172088, 1172103], runs 4, bad 0

## Financial integrity

- Final runtime verification ok: True
- Failed checks: none
- Fingerprint changed fields: ['funding_coverage_rows', 'paper_funding_rows', 'paper_funding_rows_distinct', 'paper_funding_total', 'trades_rows']
- Funding ledger total: 0.10089815492

## Paper performance — fixed observation window

Measured from rows whose own timestamps fall inside the window.

```json
{
  "source": "rows timestamped inside the observation window",
  "window": {
    "start": "2026-12-15T17:57:25.319926+00:00",
    "end": "2026-12-16T17:57:25.319926+00:00"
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
      "open_positions_at_window_close": 2
    },
    {
      "user_id": 2,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0037336853,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0012499063,
      "equity_at_window_close": 100.0049835916,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "equity_at_window_open": 100.0037336853,
      "closed_trades_in_window": 0,
      "realised_pnl_in_window": 0,
      "fees_in_window": 0,
      "funding_in_window": 0.0012499063,
      "equity_at_window_close": 100.0049835916,
      "max_drawdown_in_window_pct": 0.0,
      "open_positions_at_window_close": 1
    }
  ],
  "c2": {
    "equity_at_window_open": 1045.6977,
    "equity_at_window_close": 1070.6499,
    "change_in_window": 24.9522,
    "max_drawdown_in_window_pct": 0.906,
    "open_positions_at_window_close": 5,
    "snapshots_in_window": 288
  }
}
```

## Post-window cumulative snapshot (not the window)

Report-time cumulative state; kept separate so a window is never presented as lifetime performance.

```json
{
  "as_of": "2026-12-16T18:09:36.155021+00:00",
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
      "funding_cumulative": 0.0049835916,
      "equity_cumulative": 100.0049835916
    },
    {
      "user_id": 3,
      "strategy": "gold_oil",
      "start_equity": 100.0,
      "closed_trades_cumulative": 0,
      "realised_pnl_cumulative": 0.0,
      "fees_cumulative": 0.0,
      "funding_cumulative": 0.0049835916,
      "equity_cumulative": 100.0049835916
    }
  ],
  "c2": {
    "cycles": 2945,
    "equity": 1070.6499,
    "start_equity": 1000.0,
    "cash": 1016.4925540848512,
    "open_positions": 5,
    "error": null
  }
}
```

## Discipline

No deployment, service restart, collector interruption, financial record deletion or real-money order was performed by this report.

Raw evidence: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.7/20261215T1757Z-24h/raw_monitor.jsonl`
Summary: `/home/ubuntu/edge-report-v16-1/research/external_tech/evidence/releases/v16.7/20261215T1757Z-24h/summary.json`
