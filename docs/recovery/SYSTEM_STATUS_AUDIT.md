# SYSTEM STATUS AUDIT

Date: 2026-12-04 · UI, API, DB and runtime

## 1. Status contract
| Surface | What it actually means | Verified |
|---|---|---|
| `/api/bot_health.status` | `RUNNING` only when a heartbeat row exists; `UNKNOWN` otherwise | yes |
| `dry_run` | platform exchange-mode flag, not an account's paper switch | yes |
| per-account `paper_mode` | that account's simulated book | yes, scoped |
| `bot_enabled` | account Start/Pause | yes |
| `health_status` | `SAFE` latches until `/resume`; otherwise READY | yes |
| stale-engine banner | heartbeat older than the threshold | yes, seeded stale test |
| signals | detected/rejected/accepted with `signal_status` and reason | yes, Admin Lab |
| trades | `PENDING`/`OPEN`/`CLOSED` with strategy attribution | yes |
| stop/TP protection | verified before a live position is considered protected | yes |
| reconciliation | orphan/ambiguity → SAFE; unreadable account → entries held, not SAFE | yes |
| risk holds | daily loss / peak drawdown / losing streak / slot / margin / same-side | yes |
| quote feed | 503 without an exchange connection; UI shows "Live price unavailable" | expected, isolated |

## 2. Distinctions the UI must keep
- Process alive ≠ healthy: heartbeat drives `RUNNING`; `SAFE` and stale data
  still show as blockers.
- Running but waiting for a signal ≠ stopped: `can_enter` plus no signal is a
  valid flat state. The current Adaptive book is exactly this (ADX 32.9 < 35).
- Blocked by risk ≠ error: daily loss, drawdown, slots, margin and same-side
  holds are explicit and do not latch SAFE.
- Paper ≠ live: every balance, P&L and trade query is scoped by `is_paper`.

## 3. Findings
| ID | Finding | Severity | Status |
|---|---|---|---|
| S1 | `RUNNING` is heartbeat-based, not profitability-based | Info | documented; not a defect |
| S2 | No persisted strategy lifecycle/approval state table | Medium | **BLOCKED** owner/architecture decision; registry is config gates today |
| S3 | Empty Adaptive forward book can look like a stalled engine | Medium | documented: leader ADX blocker is surfaced; no false "trading" label |
| S4 | Quote feed 503 when no exchange is connected | Low | expected; honest degradation |
| S5 | Pixel-level visual review unavailable (vision API 403) | Evidence gap | **PARTIAL** |

## 4. Verdict
**Status semantics: PASS** for the exercised paths; **lifecycle persistence:
BLOCKED** as an owner/architecture decision. No stale success status was found
in the tested seeded states.
