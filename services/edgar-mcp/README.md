# EDGAR MCP

An MCP server that answers questions about US public companies from the SEC's EDGAR: who a
company is, what it filed, its reported financials, what a filing says, and who owns it. Every
answer links to the filing on sec.gov.

EDGAR data is public and needs no API key. The SEC asks every client to name itself in its
User-Agent and to stay under 10 requests a second, counted across every machine a company runs.

## Run it locally

```bash
cp .env.example .env   # set SEC_USER_AGENT, and DATABASE_URL to a local Postgres
uv sync
uv run alembic upgrade head
uv run edgar-mcp       # http://127.0.0.1:8000/mcp, without sign-in
```

Keep `SEC_REQUESTS_PER_SECOND` at 2 or less while developing.

## Settings

`.env.example` lists every variable. The ones particular to this server:

| Variable | Default | |
|---|---|---|
| `SEC_USER_AGENT` | none, required | `Company Name admin@company.com` |
| `SEC_REQUESTS_PER_SECOND` | `2` | This deployment's share of the SEC's 10 a second |
| `SEC_MAX_CONCURRENT_REQUESTS` | `4` | SEC requests in flight at once |
| `SEC_TOOL_WAIT_SECONDS` | `15` | How long a call waits for its turn before answering that the SEC is busy |
| `SEC_THROTTLE_PAUSE_SECONDS` | `600` | How long every request waits after the SEC answers 403 or 429 |
| `MCP_TOOLS` | the five core tools | The tools to register, comma-separated |
| `MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW` | `30` | Tool calls per user per window |

## Routes

| Path | |
|---|---|
| `/mcp` | MCP over streamable HTTP, behind Zitadel sign-in |
| `/ready` | 200 while Postgres answers, 503 otherwise |
| `/probe`, `/health`, `/metrics` | Liveness, health and Prometheus metrics |
