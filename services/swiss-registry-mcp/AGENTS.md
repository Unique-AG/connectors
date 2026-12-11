<!-- mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T10:07:08+00:00 -->
# Swiss Registry MCP

@../../packages/mcp-architecture/ARCHITECTURE.md

This MCP keeps the architecture every Python MCP in this repo shares. Read
[`packages/mcp-architecture/ARCHITECTURE.md`](../../packages/mcp-architecture/ARCHITECTURE.md)
before you write code here: ruff, basedpyright and import-linter check most of it.

Its [Commands](../../packages/mcp-architecture/ARCHITECTURE.md#commands) install, check and
serve this MCP, with `swiss-registry-mcp` for `<name>`.

## This MCP

Searches and reads the Swiss commercial register (Zefix): companies, their branches and legal forms, and a company's notices in the Swiss Official Gazette of Commerce (SHAB).

- Upstream: two public APIs that take no credentials. `upstream/client.py` holds `Upstream`, whose `.zefix` and `.shab` are the two clients, and `open_upstream`, which opens one `httpx2` client for each; `upstream/http.py` holds what they share (the bounded, retried fetch and `UpstreamError`), and `upstream/settings.py` reads `ZEFIX_*` and `SHAB_*`.
  - Zefix (`https://www.zefix.ch/ZefixREST/api/v1`), which the zefix.ch website calls. `upstream/zefix.py` calls three routes: `POST /firm/search.json`, `GET /firm/{ehraid}/withoutShabPub.json` and `GET /legalForm`, the last fetched once per process. The API is undocumented, so `README.md` lists what it does that a reader would not guess. `contexts/companies` and `contexts/legal_forms` call it.
  - SHAB (`https://amtsblattportal.ch/api/v1`). `upstream/shab.py` calls `GET /publications` and `GET /publications/{id}/xml`, parsed with `defusedxml`. `contexts/publications` calls it.
- Persistence: None.
- Auth: Each user signs in with Zitadel. `mcp/auth/zitadel.py` builds the provider with `mcp_auth.zitadel.create_zitadel_oidc_proxy` from `ZitadelSettings` (`ZITADEL_*`), and `main.py` passes it to `create_server`, so `run_server` serves beyond loopback. `MCP_AUTH_MODE=none` builds no provider and needs no `ZITADEL_*` variable, for running locally: `run_server` then stays on loopback. The sign-ins are kept in memory, so every user signs in again after each restart: a demo setup, until the MCP has Postgres to keep them in. The upstream never sees how the user signed in. [`guides/auth.md`](../../packages/mcp-architecture/guides/auth.md) says which scopes are required and how `ZITADEL_ORG_ID` is checked.
