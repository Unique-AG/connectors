# mcp-auth

User sign-in for a Python MCP. Zitadel is `mcp_auth.zitadel.create_zitadel_oidc_proxy`, built from
`ZitadelSettings` in `mcp-configs`. Another identity provider is a module next to `zitadel`.

[`guides/auth.md`](../mcp-architecture/guides/auth.md) says which scopes are required, how
`ZITADEL_ORG_ID` is checked, and where the proxy sits in an MCP. `scopes` and `extra_scopes`
change the scopes a client may register and the proxy asks for. They never change the required
identity scopes. `require_authorization_consent` is FastMCP's consent setting, `True` by default.
`encryption_salt` has no default: pass the service's salt, `<name>-sign-in`, or `None` for a store
that encrypts itself.

## Install

```toml
dependencies = ["mcp-auth==0.1.0"]

[tool.uv.sources]
mcp-auth = { path = "../../packages/mcp-auth" }
```

The service Dockerfile has to `COPY packages/mcp-auth` before `uv sync`. `mcp-scaffold --auth
zitadel` adds the package, the Dockerfile line and the wiring. In an MCP scaffolded without it,
add them when the MCP signs users in.
