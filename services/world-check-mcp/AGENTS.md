<!-- mcp-scaffold-version: 0.0.1, timestamp: 2026-10-22T06:27:45+00:00 -->
# World Check MCP

@../../packages/mcp-architecture/ARCHITECTURE.md

This MCP keeps the architecture every Python MCP in this repo shares. Read
[`packages/mcp-architecture/ARCHITECTURE.md`](../../packages/mcp-architecture/ARCHITECTURE.md)
before you write code here: ruff, basedpyright and import-linter check most of it.

Its [Commands](../../packages/mcp-architecture/ARCHITECTURE.md#commands) install, check and
serve this MCP, with `world-check-mcp` for `<name>`.

## This MCP

Screens people and organizations in LSEG World-Check One and returns sanctions, PEP, and adverse-media results for KYC and third-party due diligence.

- Upstream: OpenAPI, from the vendor's spec in `upstream/openapi.yml`. The client exchanges the LSEG service account (`UPSTREAM_API_KEY` and `UPSTREAM_API_SECRET`) for a bearer token at `UPSTREAM_TOKEN_URL`. `Authorization` and `Date` are not tool arguments. `upstream/routes.py` lists the operations served as tools straight from the spec, and `operation-ids` in `[tool.mcp-openapi]` the ones our tools call through `Upstream`.
- Links: a result carries a `url` to its page in the World-Check One web app at `UPSTREAM_WEB_URL` (`upstream/web_app.py`): a record, or a case's summary, matches or audit tab. The API returns no such link and LSEG documents the format only in developer-forum answers, so each route was checked by hand in a signed-in session. A page opens only for a user with a World-Check One login. Unique's chat cites a JSON result as one source when it has a title (`name`) or a `url` at the top, and otherwise cites each titled record of its lists, so `get_case_results` keeps its case name and matches page under other keys and each match is cited by its matched name. A record's `sourceReferenceLinks` are the public pages LSEG cites as evidence, not the record, so they go in `source_pages` and never in `url`.
- Persistence: Postgres as a key-value store (`py-key-value-aio`, its table made on first use, no migrations), as `Persistence.store`, for the single-use approval markers and the Zitadel sign-in state (`DATABASE_URL`). No screening records.
- Auth: Zitadel sign-in through `mcp_auth.zitadel`'s OIDC proxy, built in `mcp/auth/` and passed to `FastMCP(auth=...)`. Its clients and tokens sit encrypted in Postgres. `MCP_AUTH_MODE=none` turns sign-in off, and `run_server` then keeps the server on loopback. The LSEG service account is not that sign-in: every admitted caller shares it.

## Running locally with secretspec

[`secretspec.toml`](secretspec.toml) declares the two LSEG credentials, so they need not sit in your shell or a `.env` you pasted them into. Install [secretspec](https://secretspec.dev), then run from this folder:

```bash
# default profile: from 1Password, the "service account" section of the "LSEG World-Check One" item
secretspec run -- uv run world-check-mcp

# local profile: from UPSTREAM_API_KEY and UPSTREAM_API_SECRET in .env
secretspec run --profile local -- uv run world-check-mcp
```

The default profile reads the `Employee` vault through the 1Password app, which asks you to approve the access. `UPSTREAM_API_KEY` is the short service-account id and `UPSTREAM_API_SECRET` its UUID password, not the item's `api key` or `product key`. When an agent runs secretspec it must pass `--reason "<why>"`. `secretspec check` lists what resolves.
