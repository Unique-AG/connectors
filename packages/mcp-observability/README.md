# mcp-observability

What every Python MCP server reports, the same way: Pino-JSON logs, OpenTelemetry tracing,
Prometheus metrics, and the routes Kubernetes and Prometheus call. A scaffolded MCP calls it from
`main` and `mcp/`.

## The default setup

Every MCP sets it up the same way: one call before anything logs, two middleware lists, and the
routes.

```python
configure_observability(
    service_name="weather-mcp",
    own_loggers=("weather_mcp",),
    redaction=SecretRedaction(secrets=(settings.api_key.get_secret_value(),)),
)
mcp = FastMCP("Weather", middleware=[*observability_mcp_middleware(), RateLimitMiddleware(...)])
mount_ops_routes(mcp)
mcp.run(
    transport="streamable-http",
    middleware=[*observability_http_middleware(), ...],
    # `None`, not `{}`: uvicorn's default config writes its lines as plain text.
    uvicorn_config={"log_config": None},
)
```

- `configure_observability(service_name=..., own_loggers=(...), logging=..., tracing=...,
  redaction=..., service_version=...)`: `configure_tracing`, then `configure_logging`. Settings
  not given are read from the environment, and the version from the installed `service_name`
  package.
- `observability_mcp_middleware()`: `RedactToolCallSecretsMiddleware`,
  `ToolCallObservabilityMiddleware` and the call metrics, in that order. List them first, so the
  lines of every middleware after them are redacted and logged against the call.
- `observability_http_middleware()`: `TraceContextMiddleware`, `RequestIdMiddleware`,
  `RedactRequestSecretsMiddleware` and the HTTP metrics, in that order. List them first. FastMCP's built-in host guard and its auth
  middleware still run outside them. A guard of the MCP's own, such as the scaffold's, goes after
  them, so the metrics count the requests it refuses.
- `mount_ops_routes(mcp)`: `/probe`, `/health` and `/metrics`. A second call mounts nothing.

Each piece below is exported too, for an MCP that needs them in another order.

## What it gives

- `configure_logging(settings, own_loggers=(...))`: every log record on stderr as one Pino-JSON
  line, which Loki parses under the `pino-json` label, with the trace and span of the call and the
  fields passed in `extra`. `level` is pino's number, which the pipeline reads, and `log_level`
  its name (`debug`, `info`, `warn`, `error`, `fatal`). FastMCP and Python warnings join the same stream; run uvicorn with
  `log_config=None` so its lines do too. The access log lines of the ops routes, and of an MCP's
  own `/ready`, are dropped, and so is uvicorn's `color_message`, an ANSI copy of its message.
  - `LOG_FORMAT=pretty` writes each line readably instead when stderr is a terminal, such as
    `12:04:31.207 INFO  kb_mcp.search Search completed  duration_ms=41.2`, coloured unless
    `NO_COLOR` is set. Piped or captured output, such as a test's or a pod's, stays JSON. The line
    is read back from the redacted JSON line, so it shows nothing the JSON would not, and control
    characters in it are written as escapes such as `\n`. The `.env.example` files set it, and a
    deployment leaves it unset. The default is `json`.
  - `LOG_LEVEL` is the level of `own_loggers` (the MCP's package). `LIBRARY_LOG_LEVELS`, a JSON
    object such as `{"fastmcp": "WARNING"}`, sets libraries. A library not named logs at INFO.
  - The loggers that write payloads stay at WARNING or higher, with their child loggers such as
    `sse_starlette.sse`: `sse_starlette` (each event body, which is the tool result), `hpack`
    (each HTTP/2 header), `httpx`, `httpx2` and `httpcore` (each request URL with its query
    string) and `azure.core.pipeline.policies.http_logging_policy` (request URLs and headers).
    `LIBRARY_LOG_LEVELS` can raise them, not lower them: an entry below WARNING is held there, and
    a warning line names it.
  - A library line below INFO logged %-style keeps its template but not its values: `chunk: %s`
    is written as is, and a message that is an object is written as its type name. `own_loggers`
    and this package keep theirs. This covers only %-style arguments: an f-string message and
    `extra` fields still reach the line, so the floors are what keep payloads out.
  - `UNSAFE_LIBRARY_LOG_LEVELS`, the same JSON shape, is for emergencies where nothing else helps.
    It is the only way to set a payload logger below WARNING, and the loggers it names keep their
    values below INFO, so their lines hold tool results, headers and URLs. Naming a parent opens
    the payload loggers under it too: `{"azure": "DEBUG"}` reaches
    `azure.core.pipeline.policies.http_logging_policy`, unless either setting names that logger. No chart has a value of
    its own for it: set it in the chart's generic `env` map, in the deployment's values, and remove
    it once done. Each entry is logged at WARNING when the service starts, whatever `LOG_LEVEL` is.
  - A line logged with an exception names it in `error_type`. Below ERROR its stack is dropped; at
    ERROR, `err` keeps the frames and exception types but no message, which can quote a payload. A
    pydantic `ValidationError`, or one it was raised from, adds `failed_fields`: `path (error
    type, got input type)` per error, such as `data.3.title (string_type, got int)`, never the
    input itself. A tuple input is written `tuple(str, int)`, another container by the types it
    holds. At most ten are listed, and `failed_field_count` gives the total, since one broken
    field fails once per record. No line above DEBUG holds an exception's message, which can name
    a client: `ERROR_DETAILS_POLICY=disclose` keeps the message and full stack on a DEBUG line
    only, so it takes `LOG_LEVEL=debug` too.
  - `redaction=SecretRedaction(secrets=(...), patterns=(...))` replaces each secret, such as an
    API key from the settings, with `[Redacted]` in every JSON string of the line: the message,
    the error's message and stack, and nested `extra`. Empty and blank secrets are
    skipped, and one shorter than 8 characters is replaced only where it stands alone, so a
    password of `test` is redacted in `password is test` but not in `testserver`. Each is also matched as `encodeURIComponent`, `quote`, `quote_plus` and
    `URLSearchParams` encode it. `patterns` replace secret-shaped text, `DEFAULT_SECRET_PATTERNS`
    unless given: Bearer/Basic credentials, JWTs, `password=` and other `key=value` or quoted
    JSON credentials, URL userinfo, PEM private keys, and `sk-`, GitHub, Slack and AWS keys. They
    can also replace text that is not a secret; `patterns=()` turns them off. A pattern's `secret`
    group narrows what is replaced. A known secret inside a pattern's match does not stop the
    match: both are found in the original text, then replaced together.
  - While the line is built, a value is redacted by the name it is logged under, whatever the
    value. Each string first has its known secrets and secret shapes replaced, as above, so a
    name never replaces part of a known secret and leaves the rest unrecognisable. Then: an
    `extra` key, at any depth, an ASGI header pair such as `(b"cookie", b"…")`, and the value of
    a `key='value'`, `"key": "value"`, `key=value` or `Key: value` in any string, message and
    error included. An unquoted value runs to the next space, `,` or `;`, so `Cookie: a=1; b=2`
    keeps `b=2`, and after a scheme such as `Bearer` it is the credential. A sensitive value that
    opens a `{` or `[` is redacted up to its closing bracket. `key = value`, with spaces, is code
    and is kept.
    A name is sensitive when, lowercased and without separators, it contains `apikey`,
    `assertion`, `authorization`, `cookie`, `credential`, `loginhint`, `passwd`, `password`,
    `privatekey`, `secret` or `token`. `auth` alone is not one, since it matches `author`. Every
    value of a URL's query or fragment is redacted and its name kept, whatever the name, such as
    `$filter`, and percent-encoded too, as after `%3F`. The query ends at a space, so an unencoded
    space in a value ends it there. A parameter elsewhere, such as after a `;` or in a form body,
    is redacted when its name holds `token`, `secret`, `password`, `credential`, `assertion`,
    `oauth` or `authorization`, holds `auth` between separators (`auth`, `x_auth`, `auth-code`),
    is `code`, `state`, `login_hint` or `key`, or ends in a credential's key such as `api_key` or
    `subscription-key` (not `keyword` or `sort_key`). A name that is sensitive anywhere, as above,
    counts on its own too. The others count as a form body's first parameter only when an `&`
    follows its value, so `exit code=1` in prose is kept, and so is a body of one such parameter,
    as `state=abc123`. The second layer catches what has an
    innocent name, and this one what has no known value or shape.
  - An `extra` named like a field of the line (`level`, `log_level`, `time`, `msg`, `context`,
    `trace_id`, `span_id`, `trace_flags`, and the ids below) is written as `extra_<name>`. A
    value whose own `str` raises is written as `[Unprintable]`, and one nested deeper than ten
    levels, or inside itself, as `[Truncated]`.
  - `RedactRequestSecretsMiddleware` (ASGI, the request's bearer token unless `secrets_of` is
    given) and `RedactToolCallSecretsMiddleware` (FastMCP, the caller's access token unless given,
    listed before `ToolCallObservabilityMiddleware`) redact a request's secrets while it is
    handled. `with log_secrets(...)` does it for a block. `add_log_secrets(...)` adds a secret
    read partway through, such as a user's token loaded from the database, to the innermost of
    these scopes until it ends.
  - Logging never fails on redaction. A line that cannot be redacted is replaced by one that says
    so, keeping its level, logger, code location, trace ids and the message with its secrets
    replaced. Secrets that cannot be read name the error in `log_secrets_failed` on every line of
    their scope.
  - Every line has `correlation_id`, so a line without a span still groups with its request: the
    trace id when a span is active, else `mcp-<MCP request id>`, else the HTTP request id, else
    `boot-<id>`, one per process. Inside an MCP request a line also has `request_id`, inside an
    MCP session `session_id` (from the `mcp-session-id` header, so never one FastMCP made up), and
    inside an HTTP request `http_request_id`.
- `RequestIdMiddleware`: the ASGI middleware that sets `http_request_id`, the gateway's
  `x-request-id` cut to 128 characters, else `req-<uuid>`. It is not reset when the request ends,
  so uvicorn's access line, written after the app returns, carries it too. That line is written
  outside any span, so `http_request_id` is what joins it to the other lines of its request: its
  `correlation_id` is the HTTP request id, not the trace.
- `TraceContextMiddleware`: the ASGI middleware that continues the trace of a request's
  `traceparent` and `tracestate` headers, as a gateway sends them, so the spans and lines of its
  MCP calls join the caller's trace. FastMCP itself reads trace context only from a JSON-RPC
  request's `_meta`, and that wins: when `_meta` names another trace, the call's span and its
  `correlation_id` join that trace, with a link to the HTTP one.
- `configure_identifiable_values(settings, secret=...)` and `identifiable_value(value)`: a login,
  email or search term logged as `hmac-sha256:<hex>` keyed with `secret`, as plain `sha256:<hex>`
  at DEBUG, or as itself with `LOGS_DIAGNOSTICS_DATA_POLICY=disclose`. Derive `secret` from a key
  the MCP holds; never pass that key itself.
- `configure_tracing(settings, service_name=..., service_version=..., error_details_policy=...)`:
  the trace provider `mcp_configs.TracingSettings` asks for, off unless the environment turns it
  on, with W3C trace context and baggage propagation. With tracing on, every outbound httpx,
  httpx2 and requests call gets a client span, so a slow tool call shows which upstream it waited
  on, and carries `traceparent`. Every exported span, on a provider installed before this too,
  whatever the policy, loses the query, fragment and header attributes of its URL. An outbound
  call's span keeps only the URL's scheme and host, since its path can name a user or a file, and
  its error text loses any query it quotes. Unless `ERROR_DETAILS_POLICY=disclose`, which
  `configure_observability` passes on only with `LOG_LEVEL=debug`, every
  exported span also loses its exception messages and its status description: an `exception`
  event keeps `exception.type` and a stack of frames and exception types. FastMCP records every
  exception a tool raises on its span, message included.
- `@traced(arguments=..., identifying=..., result=...)` opens a child span named `Class.method`,
  or the function's name, with the declared arguments as `input.<name>` and the result as
  `result.<name>`. `@trace_arguments(...)` under
  a FastMCP `@tool` puts the declared arguments on the `tools/call <tool>` span as
  `tool.argument.<name>`. An argument is a name or a dotted path into a pydantic model, checked by
  `validate_trace_declarations()` at startup, or a lambda, which is not checked. `identifying`
  values are hashed. A value that cannot go on the span is skipped with one WARNING; tracing
  never fails the call.
- `ToolCallObservabilityMiddleware(packages=(...))`: the outermost FastMCP middleware. Logs
  `Tool call started` and one of `Tool call completed`, `failed` or `cancelled` per call, with the
  values `@trace_arguments` declared, a failure at its level (an exception class can declare one
  with `DeclaresFailureLevel`) with its `error_type` and, when it or its cause carries one, its
  HTTP `status_code`, and an invalid argument as `failed_fields`. A failure's message goes only on
  the `Tool call error details` DEBUG line after it, under `ERROR_DETAILS_POLICY=disclose`. It drops FastMCP's and
  `McpCallMetricsMiddleware`'s per-call lines for a tool, which repeat it and can quote the input. Creating it
  also makes FastMCP's `enduser.id` span attribute the token's `subject`, the value of the log
  line's `subject`, where FastMCP sets the OAuth client id.
- `McpCallMetricsMiddleware` counts, times and logs every tool, resource and prompt call
  (`mcp_calls_total`, `mcp_call_duration_seconds`), and `http_metrics_middleware()` every HTTP
  request (`python_http_requests_total`, `python_http_requests_in_progress`,
  `python_http_request_duration_seconds`) but those to `/probe`, `/health`, `/ready`, `/metrics`,
  `/` and `/favicon.ico`, which Kubernetes, Prometheus and browsers call all the time. The metric names are the ones the dashboards and
  alerts of every Python service read. The `path` label is the matched route template
  (`/items/{id}`), or `unmatched` when no route matches, and `method` is `OTHER` for a method the
  server does not serve, so scanner traffic cannot add series. For the same reason a call's
  `name` is what it resolved to on the server: the tool or prompt name, else `<unknown>`
  (`UNRESOLVED_NAME`). A resource read is labelled by the template it matched, such as
  `kiosk://orders/{order_id}`, else by its URI's scheme, such as `skill://`, and a failed one
  `<unknown>`: never by the URI, which can hold an id or a name, one series each. The templates
  are listed once per server every five minutes, since a proxy lists them upstream, and a call
  to a name the server reports it does not have is `<unknown>` without another lookup. The
  per-call line these metrics log uses the same name. For a tool, `ToolCallObservabilityMiddleware`
  drops that line, and its own lines name the tool as the client sent it, cut to 64 characters,
  so a call to a tool the server does not have can still be found by the name the client used.
- `DURATION_BUCKETS`: `prometheus_client`'s default buckets, which end at 10 s, then 30 s, 60 s,
  120 s and 5 min. The HTTP and call duration histograms use them; use them for a duration of the
  MCP's own too, so a dashboard can set it beside them.
- `MetricNamespace(prefix)`: a metric of the MCP's own, named `<prefix>_<name>` and served at
  `/metrics`.

## Install

```toml
[project]
dependencies = ["mcp-observability==0.1.0"]

[tool.uv.sources]
mcp-observability = { path = "../../packages/mcp-observability" }
```

## Checks

```sh
uv sync
uv run poe ci     # ruff format --check, ruff check, basedpyright, pytest
```
