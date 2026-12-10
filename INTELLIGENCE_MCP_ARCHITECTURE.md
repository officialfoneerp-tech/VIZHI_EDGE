# VIZHI EDGE — Intelligence MCP Architecture (V1)

Branch: `research/intelligence-mcp-v1`
Worktree: `/home/ubuntu/edge-intel-mcp`
Status: **development only — not exposed, not deployed, not merged**

---

## 1. Purpose and non-goals

Owner-side, read-only research and independent-audit interface over the
existing VIZHI EDGE intelligence, paper books, funding ledger, market data and
replay tools.

**Non-goals / hard refusals**

- No order placement, cancellation or modification.
- No withdrawal, transfer, API-key or account change.
- No arbitrary SQL.
- No shell execution tool.
- No write to the staging database.
- No real-money or production path.
- No exposure of credentials, encrypted keys, session material or secrets.

---

## 2. Components

```
intelligence_mcp/
  __init__.py
  server.py        stdio MCP JSON-RPC 2.0 server + all tools
tests/test_intelligence_mcp.py
```

Reused existing functionality:

| Need | Existing module |
|---|---|
| Engine/runtime health | `systemctl`, `bot_state.last_heartbeat`, `tools/staging_verify.age_s` |
| Monitor health | `research/external_tech/evidence/stability_v14/monitor*.json*` |
| Paper performance | `database.db_handler`, `tools.daily_paper_report.start_equity_map` |
| Positions | `trades` table (read-only) |
| Signal/rejection diagnosis | `core.entry_diagnostics.diagnose` |
| Funding | `paper_funding`, `funding_coverage`, `paper_momentum_equity` |
| Public market data | `ccxt` Binance/Gate public endpoints (no keys) |
| Regime | `core.market_intelligence.analyze_market` |
| Historical replay | `tools.strategy_replay` (`load_cached`, `simulate_pair`, `metrics`) |
| Release identity | fixed `git rev-parse` / `git status` calls |
| Resources | `/proc`, `shutil.disk_usage`, `systemctl show` |

No strategy, risk, qualification, funding or execution logic was changed.

---

## 3. MCP protocol

- JSON-RPC 2.0 over stdio.
- Protocol version: `2025-06-18`.
- Methods: `initialize`, `notifications/initialized`, `ping`, `tools/list`,
  `tools/call`.
- Every tool declares `annotations.readOnlyHint = true`,
  `destructiveHint = false`, `idempotentHint = true`.
- Tool errors are returned as `CallToolResult.isError = true` with a
  provenance envelope; protocol errors are reserved for malformed requests,
  unknown methods and auth failure.

---

## 4. Tools

| Tool | Returns |
|---|---|
| `engine_health` | engine/web/C2/monitor state, heartbeat age, paper-only |
| `monitoring_health` | monitor heartbeat, sample count, latest sample, timer, collector PIDs |
| `resource_usage` | memory, disk, service RSS |
| `git_release` | HEAD, describe, dirty state, changed files |
| `paper_performance` | per-book equity, realised P&L, fees, funding, drawdown |
| `positions` | open/closed paper positions for one allowed tenant |
| `signal_diagnostics` | stage blocks, signal counts, rejection reasons, verdict |
| `funding_reconciliation` | ledger rows, coverage, gaps, total |
| `market_data` | public OHLCV |
| `market_ticker` | public last/bid/ask/quote volume |
| `liquidity` | order-book spread and top depth |
| `order_flow` | public taker buy/sell volume and imbalance |
| `open_interest` | public venue open interest |
| `funding_rates` | public current/recent funding |
| `market_regime` | causal regime/trend/volatility/liquidity/structure |
| `historical_replay` | existing S&D replay on cached candles (bounded) |

Every successful response is:

```json
{
  "source": "staging_db:trades+paper_funding",
  "exchange": null,
  "timestamp": "2026-12-10T...Z",
  "freshness": {"as_of": "...", "age_s": 0.0},
  "data": {...}
}
```

Market tools identify the venue (`binance`, `gateio`) and include the
public endpoint source and cache age.

---

## 5. Security model

| Control | Implementation |
|---|---|
| Owner authentication | `MCP_OWNER_TOKEN` is mandatory; the server refuses to start without it. Optional `_meta.owner_token` is checked when supplied. |
| Tenant isolation | `MCP_ALLOWED_USER_IDS` allow-list; every user-scoped tool rejects other IDs. |
| Read-only DB | `DBHandler(..., read_only=True)`; SQLite `PRAGMA query_only`; no migration, no writes. |
| No arbitrary SQL | Fixed queries only; no SQL parameter in any tool schema. |
| No shell tool | Fixed `systemctl`/`git`/`ps` subprocess calls only; no user-controlled argv. |
| Secret redaction | Recursive key/value redaction for API/secret/token/password/authorization/cookie/session/credential; Fernet-like and very long values redacted. |
| Rate limit | 60 calls/min per tool, in-memory. |
| Caching | TTL cache: public market 30 s, DB-derived responses 10 s, HTTP JSON 30 s. |
| Bounded resources | max 500 candles, 200 rows, 500 trades, 3 replay pairs, 2000 replay bars, 200 kB response cap. |
| Network | Only keyless public Binance/Gate endpoints and ccxt public data; no credentials are attached. |
| Logging | No tokens, keys or full request bodies are logged. |

The process boundary is the owner authentication for stdio: launch it only from
an owner-controlled account with a protected token file/environment.

---

## 6. Testing

`tests/test_intelligence_mcp.py` (9 tests):

- initialize + tool discovery;
- read-only annotations and absence of SQL/shell/trade tools;
- wrong owner token rejected;
- tenant isolation;
- paper performance/funding provenance and values;
- market/regime tools with an injected fake market;
- cached-only replay never fetches network;
- rate limit and unknown tool;
- redaction and byte-bounded output;
- read-only DB flag.

Run:

```bash
cd /home/ubuntu/edge-intel-mcp
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python \
  -m pytest tests/test_intelligence_mcp.py -q
```

Result: **9 passed**.

---

## 7. Known limitations

- The server is **stdio only**. ChatGPT web does not connect to localhost or
  stdio directly; see `INTELLIGENCE_MCP_CONNECTION.md`.
- `historical_replay` defaults to `cached_only=true`; it returns
  `DATA_NOT_CACHED` rather than fetching during an audit unless explicitly
  allowed.
- Public-data endpoints can be rate-limited or unavailable; the response says
  so rather than substituting another venue.
- This is not a strategy profitability validator; performance output is
  descriptive and does not qualify a strategy.
