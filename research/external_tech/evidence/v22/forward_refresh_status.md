# V22 Forward Refresh Status (P0-8)

Generated: 2026-12-21T06:30:44.971566+00:00

- Read-only refresh: True
- Commands run: 5; failed: 0
- Snapshot: `research/external_tech/evidence/v22/forward_paper_snapshot.json` (sha256 `8da8475449cba632343b1b1f884bfd1526a27bd374439fcc651d2a8e870f46f7`)

| Book | Health | Equity | Cycles | Closed | Open | Funding unresolved | Parity covered | Replay covered |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| c2_original | ok | 996.2974 | 4244 | 18 | 0 | 0 | 18/18 | 18/18 |
| c2_ft | ok | 959.2511 | 1760 | 8 | 0 | 0 | 8/8 | 8/8 |
| c2_short | ok | 959.2575 | 1759 | 8 | 0 | 0 | 8/8 | 8/8 |
| vol_funding | ok | 984.5757 | 1441 | 3 | 0 | 0 | 3/3 | 3/3 |

New closed trades without refreshed parity/replay evidence are
flagged for the next refresh; no book is promoted and the
100-closed-trade qualification floor is unchanged.

## Commands

- `/home/ubuntu/edge/.venv/bin/python tools/v19_forward_monitor.py --json /home/ubuntu/edge-v22/research/external_tech/evidence/v19/forward_status.json --md /home/ubuntu/edge-v22/research/external_tech/evidence/v19/forward_status.md` rc=0 (0.18s)
- `/home/ubuntu/edge/.venv/bin/python tools/v22_replay_forward_trades.py` rc=0 (5.91s)
- `/home/ubuntu/edge/.venv/bin/python tools/v22_parity_analysis.py` rc=0 (1.66s)
- `/home/ubuntu/edge/.venv/bin/python tools/v22_data_quality_audit.py` rc=0 (0.76s)
- `/home/ubuntu/edge/.venv/bin/python tools/v22_staging_books_audit.py` rc=0 (0.73s)
