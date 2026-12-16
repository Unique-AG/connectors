# mcp-auth

User sign-in for a Python MCP. Zitadel is `mcp_auth.zitadel.create_zitadel_oidc_proxy`, built from
`ZitadelSettings` in `mcp-configs`. Another identity provider is a module next to `zitadel`.

[`guides/auth.md`](../mcp-architecture/guides/auth.md) says which scopes are required, how
`ZITADEL_ORG_ID` is checked, and where the proxy sits in an MCP. `scopes` and `extra_scopes`
change the scopes a client may register and the proxy asks for. They never change the required
identity scopes. `require_authorization_consent` is FastMCP's consent setting, `True` by default.
`encryption_salt` has no default: pass the service's salt, `<name>-sign-in`, or `None` for a store
that encrypts itself.

When `client_storage` is omitted, `create_zitadel_oidc_proxy` creates an in-memory `MemoryStore`
bounded by `max_store_entries` per collection (`DEFAULT_MAX_STORE_ENTRIES`, 10,000 by default) so
unauthenticated dynamic client registrations cannot exhaust a 256 Mi pod. Registered clients also
expire after `client_registration_ttl_seconds` (`DEFAULT_CLIENT_REGISTRATION_TTL_SECONDS`, 7 days
by default) unless renewed by a token exchange or refresh.

A client can send a URL as its client id (CIMD). FastMCP fetches that URL before the user signs in,
so the caller chooses where the pod sends a request. `mcp_auth.cimd` permits only the hosts in
`TRUSTED_CLIENT_METADATA_HOSTS`. The proxy refuses a URL on a different host and does not fetch it.
When you add a host, also permit it in the network policy of each MCP.

## Install

```toml
dependencies = ["mcp-auth==0.1.0"]

[tool.uv.sources]
mcp-auth = { path = "../../packages/mcp-auth" }
```

The service Dockerfile has to `COPY packages/mcp-auth` before `uv sync`. `mcp-scaffold --auth
zitadel` adds the package, the Dockerfile line and the wiring. In an MCP scaffolded without it,
add them when the MCP signs users in.
