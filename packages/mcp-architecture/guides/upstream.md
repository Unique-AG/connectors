# upstream

The system the MCP fronts: its client, settings and, for OpenAPI, the spec and generated code.
[`ARCHITECTURE.md`](../ARCHITECTURE.md) holds the rules this guide works within, and the names
every `upstream/__init__.py` exports.

Empty when the MCP calls no system of its own: an `__init__.py` with an empty `__all__`, so the
layers contract still sees the layer. Otherwise what is inside depends on what the MCP talks to,
and `settings.py` reads the `UPSTREAM_` env variables either way. Adding an upstream later
means writing the client here, opening it in `server.py` and adding `get_upstream` to
`dependencies.py`.

## OpenAPI

The vendor's spec is vendored as `upstream/openapi.yml`. `upstream/client.py` reads it with
`load_spec`, so a key the spec writes as an unquoted number, such as a `200:` status code, stays
the text it is. An MCP scaffolded before that reads it with `yaml.safe_load`, which only works
while every key is text. An operation becomes a tool in one of two ways:

- **Served from the spec.** List its operationId in `EXPOSED` in `upstream/routes.py`.
  `upstream_tools` serves it with the name, arguments and output schema the spec gives
  (`getDailyMeta` becomes `get_daily_meta`), with no context and no code. It says what the
  spec says, so the description check skips it, and retries do not apply to it.
- **A tool of our own.** List the operationId under `operation-ids` in `[tool.mcp-openapi]`
  and run `uv run poe codegen`. It writes `vendor_responses.py`, `vendor_requests.py` and
  `operations.py` in `upstream/generated/`; never edit that package by hand. Every model names
  its fields in snake_case: a response validates the vendor's JSON into them, and a request is
  built with them and sent with the vendor's names. Keep that default rather than
  `snake-case-fields = false`. A component schema a request sends is named `<Name>Input`, so it
  does not clash with the response model of the same schema. Export the operation's constant and
  its request models from `upstream/__init__.py`, then write a context that calls it and a tool
  over it. `Upstream` is mcp-openapi's `OperationClient`, which parses each response into its
  generated model. On an error status it raises `UpstreamError` with the status, method and URL,
  followed by the first 200 characters of the error body, which reach the client. When the
  vendor reports some failures with a success status, such as a 200 whose body is an error,
  pass `open_upstream`'s `Upstream(..., response_check=...)` a function that raises an
  `UpstreamError` for them, rather than checking each response in the contexts.

  When the upstream limits concurrent requests, give the client `upstream_http` builds
  `limits=httpx2.Limits(max_connections=...)` rather than a `LockConfig`: the tools served from
  the spec send through that client too, and a lock on `Upstream` would not hold them back. A
  request that finds no free connection within the timeout fails with an `UpstreamError` that
  says so.

  Call an operation with `upstream.call(GET_X, GetXRequest(path=..., query=..., body=...))`.
  The type check verifies every path and query parameter and the body against the spec, so a
  missing or misspelt one fails before the code runs. Two fallbacks, each checked less:
  `upstream.call_untyped(GET_X, **arguments)` where the spec gets the operation's arguments
  wrong, with a comment saying what it gets wrong, and `upstream.call_raw(...)` for an endpoint
  the spec does not have.

  A write that needs headers of its own, such as a `Request-ID` that makes a retry safe or an
  `If-Match` with the `ETag` of a read, lists them under `header-parameters`, so its request
  model types them as `headers`. `upstream.call_response(...)` returns the status and
  headers of the response with its body, for the `ETag` of a read or the `Location` of a
  create. An operation whose success response may have no body, such as a 204, is typed
  `Model | None`, or `None` when it never has one. When only some of its success statuses have
  no body, the generated `Operation` names them in `empty_statuses`, and an empty or `null` body
  under another status, such as a 200 that lost its body, is an `UpstreamError`.

Generate before you write. Before writing an `Operation` or a response model by hand, list the
operationId under `operation-ids` and run `uv run poe codegen`. `codegen --check` sees only what
the codegen writes, so a hand-written operation drifts from the spec unnoticed when the vendor
changes it. Write a model by hand only where the generated one does not parse what the vendor
sends. Keep it in `upstream/`, and name in its docstring the field the spec gets wrong.

A new MCP starts with its spec's first JSON operation, a GET if there is one, in both lists:
served, and typed for when it is promoted. Serve more operations to grow the first version.
Promote one when its output needs trimming or renaming, or a business rule, or when several
operations make one tool, or when a chat client cannot cite what it returns: a record cites by a
title key (`title`, `name`, `subject`), with an http(s) link key when it has one, and price rows
or quotes have no title. Remove it from `EXPOSED` and write the tool, as the demo does for `get_daily_prices`
and `get_iex_top_of_book`, whose results are titled by what they cover. An operation may also
stay served while a tool of our own builds on it: the demo serves `get_daily_meta`, and
`record_position` calls the same `getDailyMeta` to check that Tiingo lists a ticker.
`upstream_http` builds the one client both kinds share, so they send the same auth: the
`UPSTREAM_API_KEY` bearer token, or with `--auth credentials` the caller's own credentials (see
[auth](auth.md)).

When the vendor changes the spec:

1. `uv run poe codegen --refresh-spec` fetches it again from `spec-source` in
   `[tool.mcp-openapi]`, writes it over `upstream/openapi.yml`, lists the operationIds added
   and removed, and regenerates. Set `spec-source` first if the MCP has none.
2. `uv run poe typecheck` names each context a changed response model breaks. Fix the
   mapping there, so the change stops at `contexts/`.
3. `uv run poe architecture` fails on `tests/tool_surface.generated.json` when a served tool's
   arguments or output changed. Read the diff, then accept it with `uv run poe surface`.

CI runs `uv run poe codegen --check`, which fails when the generated code is not what
the spec and the table generate.

A vendor that splits its API into several specs, or an MCP that calls two versions of one spec,
names each spec in a `[tool.mcp-openapi.specs.<name>]` table with the keys above, and vendors
and generates each into a package of its own, so operationIds and schema names that repeat
across specs do not clash. `--refresh-spec <name>` refreshes one of them. mcp-openapi's README
shows the table. The scaffold starts with one spec, so `upstream/client.py` adds the others
itself: each spec gets its own `load_spec`, its own `OperationClient` over an `httpx2` client
with that service's base URL, and its own served routes.

## Custom

`upstream/client.py` starts as a small HTTP client, ours to change: `Upstream` has one
`request(method, path, adapter, params=..., json=...)` for any method and path. It validates
every body with the `TypeAdapter` it is given, so a context only ever receives a pydantic model,
and raises `UpstreamError` on an error status, a transport error or a body that does not fit.
The error names the status, method and URL without its query, and the start of an error body
goes to the server log only.

It sends `UPSTREAM_API_KEY` as a bearer token on every request. With `--auth credentials` it
signs each request with the caller's credentials instead (see [auth](auth.md)).

It retries with mcp-openapi's `RetryAfterPolicy`, built from `RetrySettings`: a status in
`statuses` after its `Retry-After` or a backoff, within `max_wait_seconds`, any request on a 429
and only an idempotent one on another status. For a status or header of the upstream's own,
pass `Upstream` another `RetryPolicy`.

Put the response models in `upstream/` and export them from `upstream/__init__.py`. For another
protocol (SOAP, gRPC, a vendor SDK), replace the client behind the same four names. When the
upstream limits concurrent requests, hold a lock around each attempt and release it while a
retry waits, as mcp-openapi's `LockConfig` does.
