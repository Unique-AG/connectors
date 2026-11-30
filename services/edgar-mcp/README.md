# EDGAR MCP

An MCP server that answers questions about US public companies from the SEC's EDGAR: who a
company is, what it filed, its reported financials, what a filing says, and who owns it. Every
answer links to the filing on sec.gov.

EDGAR data is public and needs no API key. The SEC asks every client to name itself in its
User-Agent and to stay under 10 requests a second, counted across every machine a company runs.

## Who uses it, and for what

[`docs/how-firms-use-edgar.md`](docs/how-firms-use-edgar.md) describes how banks, hedge funds and
asset managers use EDGAR filings. [`docs/agent-use-cases.md`](docs/agent-use-cases.md) turns that
into questions an agent should answer with this server's tools, each with what a good answer
contains, so they double as a test plan.

## Run it locally

```bash
cp .env.example .env   # set SEC_USER_AGENT, and DATABASE_URL to a local Postgres
uv sync
uv run alembic upgrade head
uv run edgar-mcp       # http://127.0.0.1:8000/mcp, without sign-in
```

## Settings

`.env.example` lists every variable. The ones particular to this server:

| Variable | Default | |
|---|---|---|
| `SEC_USER_AGENT` | none, required | `Company Name admin@company.com` |
| `MCP_TOOLS` | the five core tools | The tools to register, comma-separated |
| `MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW` | `30` | Tool calls per user per window |

## Routes

| Path | |
|---|---|
| `/mcp` | MCP over streamable HTTP, behind Zitadel sign-in |
| `/ready` | 200 while Postgres answers, 503 otherwise |
| `/probe`, `/health`, `/metrics` | Liveness, health and Prometheus metrics |
