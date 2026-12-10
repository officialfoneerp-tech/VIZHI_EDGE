# VIZHI EDGE — Intelligence MCP Final Implementation Report

Branch: `research/intelligence-mcp-v1`
Worktree: `/home/ubuntu/edge-intel-mcp`
Status: **research implementation complete; not exposed, not deployed, not merged**

---

## 1. Delivered

| File | Purpose |
|---|---|
| `intelligence_mcp/server.py` | stdio MCP JSON-RPC server, 16 read-only tools, auth, tenancy, redaction, caching, rate limits, bounds |
| `intelligence_mcp/__init__.py` | package exports |
| `tests/test_intelligence_mcp.py` | 9 security/functional tests |
| `INTELLIGENCE_MCP_ARCHITECTURE.md` | architecture and security model |
| `INTELLIGENCE_MCP_CONNECTION.md` | local stdio instructions and verified ChatGPT requirements |
| `INTELLIGENCE_MCP_REPORT.md` | this report |

Reused modules: `core.entry_diagnostics`, `core.market_intelligence`,
`core.funding_summary`/`paper_funding`, `database.db_handler`,
`tools.daily_paper_report`, `tools.strategy_replay`, `tools.staging_verify`,
`systemctl`, public ccxt Binance/Gate endpoints. No duplicate strategy or
intelligence engine was introduced.

---

## 2. Capabilities

Engine/monitor health, paper performance, open/closed positions, signal and
rejection diagnostics, funding reconciliation, Binance/Gate public OHLCV,
tickers, open interest, funding rates, liquidity/order book, taker order flow,
causal market regime, cached historical strategy replay, resource usage and git
release identity.

Every successful response includes `source`, `exchange`, `timestamp` and
`freshness`; market responses identify the venue and cache age.

---

## 3. Security controls

- Mandatory `MCP_OWNER_TOKEN`; server refuses to start without it.
- Optional per-call `_meta.owner_token` is checked with constant-time compare.
- `MCP_ALLOWED_USER_IDS` tenant allow-list; other ids are rejected.
- Staging DB opened `read_only=True`; no migrations or writes.
- No SQL/shell/order/withdrawal/account tools; fixed queries and fixed
  subprocess commands only.
- Recursive redaction of credential-shaped keys and long opaque values.
- 60 calls/min/tool rate limit; TTL cache for DB (10 s), market (30 s) and HTTP
  JSON (30 s).
- Bounded candles/rows/trades/replay pairs/bars and a 200 kB response cap.
- Public market data only; no credentials are attached.

---

## 4. Verification

```bash
cd /home/ubuntu/edge-intel-mcp
PYTHONPATH=.:tests /home/ubuntu/edge-v14/.venv/bin/python \
  -m pytest tests/test_intelligence_mcp.py -q
```

**9 passed** — initialize/tools, read-only annotations, auth failure, tenant
isolation, paper/funding provenance, market/regime with a fake market,
cached-only replay, rate limit, unknown tool, redaction/bounds and read-only DB.

Local demo verified:

```bash
MCP_OWNER_TOKEN='demo-owner-token' \
MCP_STAGING_DB=/home/ubuntu/edge-staging/data/staging.db \
MCP_ALLOWED_USER_IDS=1 \
/home/ubuntu/edge-v14/.venv/bin/python -m intelligence_mcp.server --demo
```

It returned `initialize`, `tools/list`, live `engine_health` and
`paper_performance` with provenance. Read-only public-data calls to Binance and
Gate ticker/order-book/open-interest/funding/order-flow endpoints also returned
successfully; no order or account endpoint was used.

---

## 5. ChatGPT compatibility

Official OpenAI documentation reviewed on 2026-12-10 states that ChatGPT custom
MCP servers require a public HTTPS Streamable HTTP/SSE endpoint or a Secure MCP
Tunnel, with OAuth/no-auth (not a pasted static API key). ChatGPT web does not
reach localhost.

This server implements **stdio MCP** only and has **not** been connected to a
ChatGPT workspace. Therefore:

- **Verified:** local stdio MCP protocol, tools, security controls and demo.
- **Not verified / not claimed:** direct ChatGPT web compatibility.
- A future remote bridge needs Streamable HTTP/OAuth or a Secure MCP Tunnel,
  TLS, security review and owner approval.

Details: `INTELLIGENCE_MCP_CONNECTION.md`.

---

## 6. Limitations

- stdio only; no HTTP/OAuth transport in this branch.
- `historical_replay` defaults to `cached_only=true` and returns
  `DATA_NOT_CACHED` when no local cache exists.
- Public venues can be rate-limited or unavailable; the response says so rather
  than substituting another exchange.
- Performance output is descriptive; it is not a profitability qualification.
- No deployment, no running-service change, no strategy/risk change.

---

## 7. Git

Implementation and tests are committed on `research/intelligence-mcp-v1` at
`ad3015ed9528c04c488915aa420a0b34ff33b475` and pushed to `origin`. The exact
implementation commit SHA is also recorded in the final response and git log.
No merge into the V15 release branch was made.
