<!-- mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00 -->
# Edgar MCP

@../../packages/mcp-architecture/ARCHITECTURE.md

This MCP keeps the architecture every Python MCP in this repo shares. Read
[`packages/mcp-architecture/ARCHITECTURE.md`](../../packages/mcp-architecture/ARCHITECTURE.md)
before you write code here: ruff, basedpyright and import-linter check most of it.

Its [Commands](../../packages/mcp-architecture/ARCHITECTURE.md#commands) install, check and
serve this MCP, with `edgar-mcp` for `<name>`.

## This MCP

Answers questions about US public companies from SEC EDGAR: who a company is, what it filed, its reported financials, what a filing says, and who owns it. Every record taken from a filing links to that filing on sec.gov.

- Upstream: the SEC's EDGAR APIs and archives (`www.sec.gov`, `data.sec.gov`, `efts.sec.gov`), through a client of our own in `upstream/client.py`. No API key; every request names the company and a contact in `SEC_USER_AGENT`. The SEC allows 10 requests a second for all of a company's machines together, so keep `SEC_REQUESTS_PER_SECOND` at 2 or less locally, and never let a test reach the network.
- Persistence: Postgres through SQLAlchemy. Models subclass `persistence.Base`; `uv run alembic revision --autogenerate -m '...'` writes a migration, which the chart's migration hook applies. `tests/test_postgres.py` runs the migrations against a real Postgres and checks they match the models.
- Auth: Zitadel, through `mcp_auth.zitadel.create_zitadel_oidc_proxy`, its state Fernet-encrypted in Postgres (`kv_store`).
- Tools: `MCP_TOOLS` lists the tools a deployment registers. A tool it leaves out is never listed, so each environment enables a tool once its checks pass there.
- Logs: never log a tool's arguments or a search query. A user may type a client's name into them.
