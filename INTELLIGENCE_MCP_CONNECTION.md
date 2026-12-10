# VIZHI EDGE — Intelligence MCP Connection Instructions

Status: **local/stdio verified; ChatGPT remote connection NOT verified and NOT
claimed.** The server is not deployed or exposed.

---

## 1. Local stdio (verified)

Requirements: the V15 Python environment, read access to the staging DB, an
owner token, and the reporting checkout.

```bash
cd /home/ubuntu/edge-intel-mcp
export MCP_OWNER_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export MCP_STAGING_DB=/home/ubuntu/edge-staging/data/staging.db
export MCP_ALLOWED_USER_IDS=1
/home/ubuntu/edge-v14/.venv/bin/python -m intelligence_mcp.server --transport stdio
```

The process speaks newline-delimited JSON-RPC 2.0 on stdin/stdout. It refuses
to start if `MCP_OWNER_TOKEN` is absent. The staging DB is opened read-only.

### One-command demonstration

```bash
cd /home/ubuntu/edge-intel-mcp
MCP_OWNER_TOKEN='demo-owner-token' \
MCP_STAGING_DB=/home/ubuntu/edge-staging/data/staging.db \
MCP_ALLOWED_USER_IDS=1 \
/home/ubuntu/edge-v14/.venv/bin/python -m intelligence_mcp.server --demo
```

Verified output includes `initialize`, `tools/list`, `engine_health` and
`paper_performance`, with `source`, `exchange`, `timestamp` and `freshness`.

### MCP Inspector (local)

```bash
cd /home/ubuntu/edge-intel-mcp
npx @modelcontextprotocol/inspector@latest
```

In the Inspector, choose **stdio**, command:
`/home/ubuntu/edge-v14/.venv/bin/python`, arguments:
`-m intelligence_mcp.server --transport stdio`, and set the three environment
variables above. The server's stdio protocol was exercised by the functional
tests; MCP Inspector itself was not run in this session. This path does not
imply ChatGPT compatibility.

---

## 2. ChatGPT compatibility — what the official documentation says

Reviewed 2026-12-10 from OpenAI’s official pages:

- <https://developers.openai.com/api/docs/guides/custom-mcp-server>
- <https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt>
- <https://developers.openai.com/plugins/deploy/connect-chatgpt>
- MCP specification 2025-06-18: <https://modelcontextprotocol.io/specification/2025-06-18>

Documented requirements:

1. **ChatGPT web**, with Business or Enterprise/Edu workspace permissions for
   custom MCP servers. Availability and admin controls apply.
2. A **public HTTPS MCP endpoint** (typically `/mcp`) speaking **Streamable
   HTTP** or **SSE**, or an OpenAI **Secure MCP Tunnel** for a private/stdio
   server.
3. Authentication is **OAuth**, **No authentication**, or **OAuth or no
   authentication**. ChatGPT does **not** accept a pasted static API key or a
   custom Authorization header as its connector auth.
4. OAuth requires discovery metadata, `S256` PKCE support and, for persistent
   access, refresh tokens (`offline_access`).
5. `initialize`, `tools/list` and `tools/call` follow MCP JSON-RPC 2.0.
   Read-only tools should set `annotations.readOnlyHint = true`; tools without
   it are treated as write actions.
6. Localhost is not reachable by ChatGPT web; a private server needs a tunnel
   or a public endpoint.

### Our server vs those requirements

| Requirement | This V1 server |
|---|---|
| MCP JSON-RPC 2.0, protocol 2025-06-18 | **implemented and locally tested** |
| Tools with readOnlyHint | **implemented** |
| stdio transport | **implemented and locally tested** |
| Public HTTPS Streamable HTTP/SSE | **not implemented** |
| OAuth discovery / CIMD / DCR | **not implemented** |
| Secure MCP Tunnel | **not configured** |
| Exposed/deployed | **no** |

**Conclusion:** this is a verified local stdio MCP server. It is **not**
directly connectable to ChatGPT web in its current form, and no ChatGPT
connection has been tested. A future connection would need a reviewed remote
Streamable HTTP bridge with OAuth (or a Secure MCP Tunnel) plus explicit owner
approval; that is outside this research branch.

---

## 3. Authentication and tenant isolation

- `MCP_OWNER_TOKEN` is mandatory at startup.
- If a client supplies `params._meta.owner_token`, it must match exactly.
- `MCP_ALLOWED_USER_IDS` is a comma-separated allow-list. User-scoped tools
  reject any other id with a tenant error.
- The default tenant is the lowest allowed id.
- Do not put the token in shell history; use a protected environment file or
  `read -s`.
- The token is not written to logs, reports or responses.

---

## 4. Read-only guarantees

- `DBHandler(..., read_only=True)`; SQLite is opened with `PRAGMA query_only`.
- No migration or `create_all` on the staging DB.
- No tool accepts SQL, a shell command, an order, a withdrawal or an account
  change.
- `historical_replay` defaults to `cached_only=true` and returns
  `DATA_NOT_CACHED` rather than silently fetching.
- Public market tools use keyless Binance/Gate endpoints only.

---

## 5. Response contract

Every tool response contains:

```json
{
  "source": "ccxt:binance:fetch_ohlcv",
  "exchange": "binance",
  "timestamp": "2026-12-10T...Z",
  "freshness": {"as_of": "...", "age_s": 12.3},
  "data": {}
}
```

DB-derived responses have `exchange: null` and a current request timestamp;
public-data responses identify the venue and cache age.

---

## 6. What must happen before any remote exposure

1. Owner approval and a separate deployment task (not this research branch).
2. Add a reviewed Streamable HTTP/OAuth transport, or use Secure MCP Tunnel.
3. TLS, token/OAuth secret storage, request logging/redaction review.
4. Independent security review of the MCP bridge and rate limits.
5. A live ChatGPT workspace connection test; until then, the compatibility
   status remains **NOT VERIFIED**.
