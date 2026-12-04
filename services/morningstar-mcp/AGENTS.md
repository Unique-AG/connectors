<!-- mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00 -->
# Morningstar MCP

@../../packages/mcp-architecture/ARCHITECTURE.md

This MCP keeps the architecture every Python MCP in this repo shares. Read
[`packages/mcp-architecture/ARCHITECTURE.md`](../../packages/mcp-architecture/ARCHITECTURE.md)
before you write code here: ruff, basedpyright and import-linter check most of it.

Its [Commands](../../packages/mcp-architecture/ARCHITECTURE.md#commands) install, check and
serve this MCP, with `morningstar-mcp` for `<name>`.

## This MCP

@ARCHITECTURE.md

[`ARCHITECTURE.md`](ARCHITECTURE.md) shows the sign-in and request flows and what to be careful
about. Keep it in step with a change to either flow.

Gives each user Morningstar's MCP tools, signed in with their own Morningstar account.

- Upstream: Morningstar, in `upstream/client.py`. `fetch_token` swaps a user's username and password for a bearer token at `POST /token/oauth` on the region's API host (`UPSTREAM_API_URL`), taken to last the 60 minutes Morningstar documents. `has_mcp_access` checks a token against Morningstar's MCP server, since MCP access is turned on per account, and `mcp_client` opens a client of that server acting as the token's user.
- Tools: none of its own. `_MorningstarProxy`, a `ProxyProvider` in `mcp/server.py`, serves Morningstar's MCP tools, resources, resource templates and prompts, each request on a fresh session that carries the caller's Morningstar token and none of their headers. `CallerTokenMiddleware` resolves that token before every call, read, prompt and list, so an ended sign-in says to sign in again rather than that something is unknown. Lists are cached for five minutes across users; every call, read and prompt carries only its caller's token. Only tool calls are rate limited, and the shared telemetry logs the URI a caller reads. `MCP_STATEFUL_HTTP` (`SessionSettings` in `mcp/http.py`) switches to sessions kept in memory, which an elicitation from Morningstar needs; the chart then refuses more than one replica. A token Morningstar refuses is renewed with the kept password and the request retried once; the user is signed out when no password is kept or Morningstar refuses the renewed token too. A list Morningstar fails reaches the client as an error in our own words.
- Persistence: Postgres through SQLAlchemy, as `Persistence.database`. Models subclass `persistence.Base`; `uv run alembic revision --autogenerate -m '...'` writes a migration, which the chart's migration hook applies. Every test of the stores runs on SQLite and on Postgres, in a container `tests/postgres.py` starts, or on the server `TEST_DB_URL` names.
- Auth: Each user signs in at `/sign-in` with their Morningstar username and password, which Morningstar swaps for a token there and then; an account without MCP access is told so. `persistence/auth/` keeps the username, token and, with `MCP_AUTH_STORE_PASSWORD=true`, the password in one blob encrypted with `MCP_AUTH_ENCRYPTION_KEY` (from an External Secrets generator or `deploy/terraform/azure/morningstar-mcp-secrets`), found by a keyed hash of the username. A purge at startup and every five minutes deletes it once no live token or code of the user needs it, and signs out users another key sealed or, with passwords no longer kept, whose password was kept. Clients may only register callbacks on loopback or the allowlist in `mcp/auth/redirects.py`, plus `MCP_AUTH_EXTRA_REDIRECT_HOSTS`, and `get_client` drops a callback taken off it since. With the password kept, `UpstreamTokens` in `mcp/auth/tokens.py` fetches the next token when one ends, once per user at a time, for a tool call and for a refresh, and users stay signed in on refresh tokens; when it cannot, the user is signed out, so a refresh fails with `invalid_grant` and the client's next request gets a 401. Without it, the MCP's own access token ends a minute before Morningstar's, with no refresh token, so the client's next call gets a 401 and the user signs in again. `shared/contracts/auth.py` is what the layers agree on.
