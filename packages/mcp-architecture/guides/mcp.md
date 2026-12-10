# mcp

The FastMCP server, its HTTP serving and middleware, auth, tools and their inputs and responses.
[`ARCHITECTURE.md`](../ARCHITECTURE.md) holds the rules this guide works within.

- `server.py`: `create_server` builds the FastMCP app. Its lifespan opens the upstream and the
  persistence, and the tools receive them through `Depends(get_upstream)` and
  `Depends(get_persistence)` from `dependencies.py`.
- `http.py`: `run_server` serves the app over streamable HTTP at `/mcp`, stateless, and
  `http_app` serves the same app to the tests. `run_server` refuses to bind beyond loopback
  while the server has no auth provider, `FastMCP(auth=...)`, so an MCP without auth runs
  locally but never in a pod.
- `middleware.py`: `http_middleware` starts with `*observability_http_middleware()`: an id for
  every request, the request's bearer token redacted from every line logged while it is handled,
  and the HTTP metrics. Then the host and origin guard, then CORS, then the MCP's own HTTP
  middleware. The guard lets a
  request through only for the host of `MCP_BASE_URL` (`localhost`, `127.0.0.1` and `[::1]`
  alike when that is local) and, from a browser, an allowed origin. `/probe`, `/health` and `/metrics` skip it, since Kubernetes and Prometheus
  reach the pod by IP. MCP-level middleware, which sees tool calls rather than HTTP requests,
  goes on the server in `create_server`, in `FastMCP(middleware=[...])` after
  `*observability_mcp_middleware()`, which stays outermost. Use these two lists rather than
  listing their middleware one by one, and `mount_ops_routes(mcp)` for the routes.
- `auth/`, once the MCP has auth: what FastMCP does not provide itself, behind its own
  `__init__.py`. With `--auth credentials` it is the OAuth server the clients use and its
  `/sign-in` page (see [auth](auth.md)).
- `tools/`: `FileSystemProvider` discovers every `@tool` under it. A new tool file is picked up
  with no registration step. If one fails to import, the server refuses to start.

## Tools

- A tool starts as one file, `tools/get_price_performance.py`. It becomes a folder when its
  inputs or responses grow past about ten lines:

  ```
  mcp/tools/record_position/
  ├── __init__.py
  ├── record_position.py             the @tool
  ├── record_position_inputs.py      Annotated parameter types
  └── record_position_responses.py   only if the tool reshapes what the context returns
  ```

  The demo's `record_position` has no responses file, since it returns the context's
  `PortfolioValuation` as it is.

- An input or response several tools share goes in `mcp/inputs/<name>.py` or
  `mcp/responses/<name>.py`, as `Ticker` does in `mcp/inputs/ticker.py`.
- A tool is thin. It turns parameters into the context's input, calls one context function,
  and turns the context's errors into `ToolError`. It holds no business rule.
- Every parameter is `Annotated[..., Field(description=...)]`. The description and the
  docstring are what the model reads, so say when to call the tool and what its ids feed into.
- Every field of what a tool returns, and of a model a parameter takes, has a
  `Field(description=...)` too: the model reads the result as well. Say what the name cannot,
  such as a unit, which id it is, what null means or that a list was cut short.
- Set `ToolAnnotations` honestly. A tool that orders, pays or deletes is not read-only, and one
  that deletes or overwrites is destructive: the MCP spec keeps `destructiveHint=false` for a
  tool that only adds. `record_position` replaces a holding's quantity and cost basis, so it is
  destructive, and idempotent, since recording the same holding twice changes nothing more.
- Return the context's model unless the tool needs another shape.

## Tools that write

A tool that changes something upstream, or spends something there (`create_document_order` in
`kyckr-mcp` spends credits), is the riskiest thing an MCP serves. `uv run poe architecture`
holds two rules for it, and reads both from the server as a client lists it:

- Every tool sets `readOnlyHint`, `destructiveHint`, `idempotentHint` and `openWorldHint`
  explicitly, in `ToolAnnotations(...)`. A client falls back to the protocol default for a hint
  left out, and the default for a tool that is not read-only is destructive and not idempotent.
- A tool whose `readOnlyHint` is not true is named in `write-tools`, and nothing else is:

  ```toml
  [tool.mcp-architecture]
  write-tools = ["create_document_order"]
  ```

  The list is what a reviewer reads to see which tools can change something, so a new write tool
  is a diff in `pyproject.toml` as well as in `tests/tool_surface.generated.json`. When the check
  says a listed name is not a write tool, the tool reads only: set its `readOnlyHint` to true, or
  drop the name. A tool that charges for a read, as `get_lite_profile` in `kyckr-mcp` does,
  is not read-only: leave `readOnlyHint` false and list it.

`unset-hints` in the same table lists tools that still leave a hint to the default. It holds what
already did when the rule arrived and shrinks only: the check fails for a name there whose tool
sets all four, and for a tool that is not there. Never add a tool to it. A new MCP has none.

### Tools served from an OpenAPI spec

A tool FastMCP builds from an operation (`OpenAPITool`) is checked like any other, on what the
client lists, since a client reads the same hints from it. Its hints come from the provider's
`mcp_component_fn`, `set_tool_hints` in `mcp_openapi.openapi` by default: from the operation's
HTTP method it sets read-only for a GET, destructive for any other method, idempotent for GET,
HEAD, PUT and DELETE, and open-world. Every non-GET operation therefore lands in `write-tools`.
That is deliberate: the spec cannot say a POST only posts a query, so a person says it. When
the defaults misdescribe an operation, such as a POST that only posts a query, write an
`mcp_component_fn` of your own that sets the hints and says why. The tool leaves the list once
it is read-only.

### Asking the user first

Nothing enforces that a write tool asks before it writes, because there is no one mechanism a check
can see on the built server. What exists:

| Where | How a write tool asks | What a check could see |
|---|---|---|
| `packages/mcp-elicitation` (`backstop-mcp`, on its four delete tools only; `office-365-mcp` has a seam of its own) | `Elicitation.confirm(...)` in the tool, and `meta=ASKS_CONFIRMATION` on it | The `unique.app/mcp-server/asks-confirmation` key in the tool's `_meta`. It declares, and does not prove, that the tool calls `confirm` |
| `world-check-mcp` `mcp/approval.py` | Its own `ApprovalGate` around `ctx.elicit` and `InputRequiredResult`, in 2 of its 6 write tools (`resolve_result`, `verify_passport_check`) | Nothing: no meta key, and it is not shared |
| `kyckr-mcp`, `space-config-mcp`, the other four write tools of `world-check-mcp` | None. `create_document_order` relies on its description and system prompt telling the model to get the user's approval first | Nothing |

A rule that requires the `asks-confirmation` key would do harm: MCP Hub drops its own approval for
a tool that carries it, so a tool that carries the key without asking loses the one approval it had.
Proving that a tool asks needs a call to a write tool on the built server with a declining client,
which needs the fakes of each upstream. So the rule is a proposal, for the people who own these MCPs
to decide:

1. Move `world-check-mcp` onto `mcp-elicitation`, and give `create_document_order` and the
   `space-config-mcp` write tools `confirm`, each with `meta=ASKS_CONFIRMATION`.
2. Then require the key on every name in `write-tools`, except those listed with a reason in a
   `no-confirmation` list beside it, and a test per write tool that a declined question writes nothing.

