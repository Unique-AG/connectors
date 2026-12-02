# office-365-mcp

For what this service offers, and how permissions and deployment work, read `docs/README.md`.

## Layout

```
src/office_365_mcp/
  app.py                 Compose the app.
  config.py              Configuration classes.
  auth.py                Entra auth setup.
  logging.py metrics.py  Cross-cutting utilities.
  graph_client/          Microsoft Graph transport (official SDK).
  shared/                Code that two or more tools must share.
  tools/                 One file per tool, plus the registry that selects and unions them.
  server/                /ready, /manifest and /admin/consent endpoints (not tools).
```

This service owns no database schema and no migrations. The OAuth store creates the service's
only table, `oauth_kv`.

**A tool is one file.** For example, `tools/get_me.py` owns:

- the tool name
- the description
- the Graph permissions
- the arguments
- the output shape
- the Graph request
- the error messages

A new tool needs one file and two lines in the registry: its import and its place in
`_TOOL_MODULES`. A tool needs no base class and no decorator. A tool module publishes the names
that the `ToolModule` protocol in `tools/__init__.py` requires: `TOOL_NAME`, `PRESETS`,
`GRAPH_PERMISSIONS`, `GRAPH_CALL_EXAMPLE`, and `register`. `PRESETS` names the presets that hold
the tool. The registry builds the map from each preset to its tools from these names.
`GRAPH_CALL_EXAMPLE` gives the arguments for one example call, which the tests use to call each
tool against a stub of Microsoft Graph.

A new tool also changes the generated Terraform registry. From the service directory, run
`uv run python scripts/render-terraform-registry.py` and commit the generated file with the tool.

The file `tools/__init__.py` is the central registry. Its function `resolve()` reads an operator's
selection and returns two things:

- the tool modules to register
- the union of their `GRAPH_PERMISSIONS`, as the scope list that sign-in asks for

The tool modules derive both lists. No person writes them by hand.

Entra must receive every Graph permission at startup. A forgotten permission cannot be obtained
later. For this reason, `create_app` resolves the selection once, then hands the same `Selection`
object to `build_auth` and to `register_tools`.

The test file `tests/test_app.py` reads the tool files from disk. It does this to make sure that
every registered tool's permissions reach the consent screen.

The test file `tests/test_mcp_tools.py` reads the input schema of each tool from `list_tools()`. At
the root of each input schema, it makes sure that `type` is `object`. It also makes sure that the
root has no `anyOf`, `oneOf`, `allOf`, `not`, `enum` or `const` key. If one input schema has a
different root, Azure OpenAI rejects the complete tool list, and every chat fails.

**The `shared/` package is what a file-per-tool design costs.** Two tool files can otherwise
disagree about a shared fact. The `shared/` package lists every fact they must not disagree about:

- `handles.py` owns the `teams:///` grammar:
  - every shape this connector mints
  - the parser for each shape
  - the writer for each shape
  - the permission that each Teams surface reads under
- `teams/messages.py` owns what a Teams message is:
  - the shape a message is answered in
  - the sender, normalized out of every identity shape Graph answers with
  - the test for "did a person write this"

  One function normalizes this type. So the same message, found by one tool and read by another
  tool, is one type, not two types that must separately agree.
- `teams/meetings.py` owns how a meeting is reached:
  - a join URL, resolved to the meeting it identifies
  - which occurrence of a series a time window means
  - how far "newest first" holds
- `identity.py` owns who the signed-in user is. The tool `get_me` reports this identity, and every
  other answer is correlated against it. This file stops two tools from giving two different
  answers to "who am I".
- `seam/` owns the Graph client a tool receives, with its per-tool On-Behalf-Of token inside it,
  and the mapping from a Graph failure to advice. A model reads every refusal on this server as one
  voice, so this mapping must live in one place. The package has one module for each concern, and
  a tool imports the names from the package, not from its modules.

A fact belongs in `shared/` under one condition. Two tools each need their own copy of the fact,
and a difference between the two copies is a bug a caller can see. Examples are:

- a handle that one tool mints, which another tool answers with a 404 error
- two different answers to "who am I"
- a refusal that sounds like it comes from a different server

When only one tool owns a fact, that fact does not belong in `shared/`. Examples are:

- a description
- an argument
- an answer shape
- a request
- a refusal

**`handles.py` writes one URL segment for each handle family. Some families use two or more
segments instead of one.**

Each `outlook:///` mail family names a single id. An attachment handle is the exception, because
every Graph route to an attachment goes through its message or its event. So a mail attachment
handle names two ids, and an event attachment handle names three. A calendar handle also names a
single id. Microsoft states that a container type has no immutable id, because its regular ids
"were already constant". A contact handle, `outlook:///contacts/{contact}`, also names a single
id.

An event handle is `outlook:///events/{calendar}/{event}`, two segments. An event id is meaningful
only next to the calendar it was read from. Graph answers a different id for the same meeting in a
delegated copy. The read request needs both halves: `/me/calendars/{calendar}/events/{event}`.
`teams:///transcripts/{a}/{b}` uses the same two-segment shape, for the same reason.

A calendar-share handle is `outlook:///calendarpermissions/{calendar}/{permission}`, two segments.
A permission id means something only under its calendar, so the handle names both. The tools
`outlook_list_calendar_shares` and `outlook_share_calendar` mint it. The tool
`outlook_unshare_calendar` parses it.

A OneNote handle starts with `onenote:///groups/{group}/` when Graph addresses its item under
`/groups/{id}/onenote`. Graph documents that root for a notebook that a Microsoft 365 group owns.
A team id is a group id. A handle of an item under `/me/onenote` has no group segment. The group
segment is not a handle family. It comes before one of the five OneNote families.

A OneNote handle starts with `onenote:///sites/{site}/` when Graph addresses its item under
`/sites/{id}/onenote`. Graph documents that root for a notebook that a SharePoint site owns. Graph
documents no copy from or into a site notebook. As a result, the three copy tools refuse a site
handle before they send a request to Graph.

This layout follows eight layering rules:

1. `shared/` imports no tool module. Only `shared/seam/` imports FastMCP. This keeps the
   framework out of the handle grammar and the rest of the shared vocabulary.
2. `graph_client/` imports nothing from this application. It uses its own frozen `GraphSettings`
   object, instead of reading the configuration.
3. `tools/` imports only `shared/`, `graph_client/`, and FastMCP, and nothing else from this
   package, not even `server/`. A tool file that imports `server/` is a tool file in name only.
4. No tool module imports another tool module. This is what makes each tool independent, and it is
   the reason this layout exists.
5. Only `create_app` constructs a configuration object. Nothing downstream can read the environment
   again on its own and disagree with the app it runs in.
6. `shared/handles.py` is the only module that builds or parses a `teams:///`, `outlook:///`,
   `sharepoint:///`, or `onenote:///` URI. Showing the shape of a URI to a model, in a description,
   an `examples=` field, or a refusal message, is prose. It is not building or parsing a URI.
7. A package is entered through its `__init__` file. The packages `graph_client/`, `server/`,
   `shared/seam/`, and `tools/` each publish an `__all__` list. The `shared/` package deliberately does not. It is a
   grouping whose modules are the real units. Each consumer states which module it depends on, at
   the import line.
8. A tool imports the neutral modules directly under `shared/` and the package of its own surface,
   such as `shared/teams/` for a Teams tool. It never imports another surface's package, such as
   `shared/outlook/`. The tool's `TOOL_NAME` prefix names its surface.

The test file `tests/test_layering.py` enforces every rule above, and each rule has its own guard.
When a rule has nothing real behind it, the rule has gone vacuous, and its guard fails. Examples of
a vacuous rule are:

- an empty file tree to walk
- a missing file that the rule forbids reaching past
- a framework that nothing imports any more
- a second tool module that no longer exists, so "another tool module" names nothing
- a package that publishes no `__all__` list

One more rule stops any module from addressing a single meeting recording. Both ways to reach one
recording are defects. Its content is a video that can run thirty hours, and its
`recordingContentUrl` is a Graph URL that only this connector's own token opens. The tool
`tools/teams_list_meeting_recordings.py` returns metadata and availability only, never the recording
itself, and `tests/test_layering.py` enforces this as a failing test.

## Code generation

The Python tool registry, `office_365_mcp.tools`, is the one source of truth for this service. Two
scripts generate files from it, so no person writes those files by hand.

The script `scripts/render-terraform-registry.py` generates
`deploy/terraform/azure/office-365-mcp-entra-application/registry.generated.tf.json`. It imports
the tool modules, the always-on tool, and the presets from `office_365_mcp.tools`. It also imports
the admin-consent table from `office_365_mcp.server.manifest`, and the requestable-permission list
from `office_365_mcp.shared.seam.permissions`. Run it with `--check` to find drift between the Python source
and the generated Terraform file. CI uses this mode.

The repo-root script `scripts/render-values-schema.sh` generates this chart's
`deploy/helm-charts/office-365-mcp/values.schema.json`. It merges a shared base Helm schema with
this chart's own `values.additional.schema.json`. It also has a `--check` mode. CI runs this mode
across every chart in the repository, not only this one.

Two tables are the exception. Developers keep them by hand, and no script generates them. This is
the real, bounded risk of drift.

- `NEEDS_ADMIN_CONSENT`, in `server/manifest.py`. When the manifest renders, a runtime assertion
  makes sure that every permission has an entry. No build-time check exists for it.
- `REQUESTABLE_PERMISSIONS`, in `shared/seam/permissions.py`. Convention and tests keep it correct, not
  generation.

The function `_stale_promises()`, in `server/manifest.py`, reads every selected tool's description.
When a description names a tool that the current deployment does not expose, `_stale_promises()`
warns about it, and does not fail the build. This is a deliberate design choice, not a gap. Read the
docstring near that function for why.

## Logs

Every log line is one pino-json object, on **stderr**. An operator sets the level with the
`LOG_LEVEL` variable (default `info`). This matches what the chart's pod label,
`logging.unique.app/format: pino-json`, promises the log pipeline.

`LOG_LEVEL` applies to all loggers, including those of FastMCP, the MCP SDK and uvicorn. A debug
line of a library shows only its message template, without the values. These values can contain a
request body, a tool argument, or a tool result. A debug line of this service shows its values.

Nothing goes to stdout. By default, three other sources write outside this contract: uvicorn's
access lines, FastMCP's own lines, and Python warnings. This service routes all three through the
same handler instead, onto stderr as pino-json. The file `src/office_365_mcp/logging.py` states how
and why, for each of the three.

Every line carries a `correlation_id` field, so a reader can always group a line with its related
lines. The value comes from the first of these that exists:

1. the trace id of the active span
2. else, the MCP request id of the message this line is about
3. else, the id of the HTTP request
4. else, the id of this process's own boot

When the service knows `trace_id`, `request_id`, `session_id`, or `http_request_id`, these fields
appear beside `correlation_id`. This service uses an `x-request-id` header from a gateway as-is.

Each failed Microsoft Graph call writes one `graph call failed` line. The line has these fields:
`graph_operation`, `graph_step`, `graph_remedy`, `graph_status`, `graph_code`, `graph_inner_code`,
`graph_request_id`, and `graph_reason`. A field that Graph did not send is absent. `graph_reason` is
the message of Graph, cut to 300 characters. The level is `warning`, or `info` for a 401, 403, or 404.
The active span carries the same fields as attributes, except `graph_reason`: a message of Graph
can name a person or a search term, and no filter covers a span. To find a fault on the side of Microsoft,
search for `graph_reason`. To report it to Microsoft, give them `graph_request_id`. A metric label
does not carry these values, because `graph_code` and `graph_reason` have no fixed set.

`outlook_search_mail` also sets the span attribute `search_mail.arguments`. It lists the names of
the arguments of the call that have a value, and never the values. It does not list `mailbox`.

No secret reaches a log line. Two independent nets remove secrets, because a credential with an
innocent-sounding field name, and an innocent-looking credential value, are two different failures:

- **By field name.** A field can have a name similar to a credential name. Examples are
  `Authorization`, `x-api-key`, and `client_secret`, in any spelling. This service replaces that
  field's value with `[Redacted]`. This also applies inside an `extra=` mapping.
- **By value shape.** A value can have the shape of a credential. Examples are a bearer token, a
  JWT, a password in a URL, and a credential in a query string. This service replaces that value
  with `[Redacted]` wherever it appears, including inside an exception's stack trace.

A configuration error at startup occurs before logging starts, so neither net sees it. For this
reason, the error gives the field and the problem, but it does not print the input that the
configuration class read. Only a validator message can show a value, for example the tenant id.

A Microsoft Graph URL can contain user data, for example, search words, mailbox addresses, and chat
ids. Three loggers write the URL of each outbound request: `httpx`, `httpx2`, and
`azure.core.pipeline.policies.http_logging_policy`. Three other loggers write customer data at
`debug`. `sse_starlette` writes each SSE event, which is the full tool result. `hpack` and
`httpcore` write request headers and paths. The headers can include the `Authorization` header.
This service sets these six loggers to `warning` at every `LOG_LEVEL`. As a result, these loggers
write only warnings and errors.

The text of an exception can contain a tool argument. For this reason, the line for a failed tool
call keeps only the exception types, the stack frames, and the names of the fields that failed
validation. It does not keep the exception messages.

## Run locally

```bash
cd services/office-365-mcp
cp .env.example .env   # fill DB_* and ENTRA_*
uv sync
uv run office-365-mcp
```

This service needs no migration. The database needs an empty schema, and the app user must have
CREATE rights in it. The OAuth store creates its table the first time the service uses it.

Once the service runs, it exposes these endpoints:

- **MCP endpoint**, `http://localhost:9544/mcp`. HTTP, authenticated.
- **Health**, `GET /health`. Reports liveness, through `unique_mcp.monitoring.setup_ops`.
- **Probe**, `GET /probe`. Reports that the process is up, through `setup_ops`.
- **Ready**, `GET /ready`. When Postgres is unreachable, this returns 503. It asks only the OAuth
  store, because that is the only connection a sign-in depends on. Even when sign-in still fails, a
  different connection can report ready.
- **Manifest**, `GET /manifest`. Returns the resolved tool surface and the exact permissions that
  sign-in asks for. It needs no authentication, and it leaks nothing: the authorize URL already
  carries the same scopes.
- **Admin consent**, `GET /admin/consent`. Redirects to the Microsoft admin-consent page for this
  deployment. It needs no authentication. See "Admin consent" in `docs/README.md`.
- **Metrics**, `GET /metrics`. Prometheus, through `setup_ops`. Beside `unique_toolkit`'s own HTTP
  series, eight metrics report what this connector asked Microsoft Graph and Entra for:
  - `graph_operations_total{operation,status}`
  - `graph_operation_duration_seconds{operation}`
  - `graph_steps_total{operation,step,status}`
  - `graph_step_duration_seconds{operation,step}`
  - `graph_throttled_total{operation,retried}`
  - `graph_pages_scanned{operation}`
  - `graph_token_acquisitions_total{operation,result}`
  - `graph_slow_operations_total{operation}`

  `tool_outcomes_total{operation,outcome}` counts the MCP tool calls that reach
  `GraphOperationMiddleware` by what ended them. Calls that the rate limiter rejects, and calls to a
  tool name that the server does not register, are not counted.

  `GraphOperationMiddleware` wraps each MCP tool call. It counts the call under
  `tool_outcomes_total`, and under `graph_operations_total` when the call attempted at least one
  Graph request. `GraphCallObserver` is the first handler in the
  Graph SDK pipeline. It sees each Graph answer after the SDK's retries, and counts throttling under
  `graph_throttled_total`. `GraphToken` asks Entra for the Graph token before the first Graph
  request, and counts the result under `graph_token_acquisitions_total`. A tool can mark a
  block of Graph calls as one named step with `graph_step`. One step can send several requests,
  for example the pages of a list. A call outside a step has no step name and is not in
  `graph_steps_total`. `graph_step` and `graph_errors` turn SDK errors into the `GraphFailure`
  types.

  The label `operation` is always the registered tool name, never a URL. The label `step` names one
  Graph call inside the tool. A label taken from a Graph URL
  creates one time series for each chat, so this service does not use one. The label `status` names
  the remedy a failure needs, for example `forbidden`, `not_found`, `throttled`, or `unavailable`,
  rather than the HTTP status code. The label `retried` states whether the SDK retried the request
  before the last throttling answer.
- **Traces**. Off, unless an `OTEL_*` variable states where to send them.
  - `OTEL_TRACES_EXPORTER=console` prints spans to stderr.
  - `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` sends spans to a collector, and needs no other
    configuration.
  - The file `.env.example` lists this configuration. The chart sets it from
    `internalServices.dependencies.otelTraces.enabled`.
  - Latency stays on `/metrics` only. This service switches off the ASGI instrumentation's own
    duration histogram, so only one series measures latency.
  - No span carries a Graph URL. By default, the SDK sets the full URL as `url.full` in two places:
    the request span, and the URL replacer's own span. This service switches off both, because a
    Graph URL here is almost always a chat id, a message id, or a transcript id. The request span
    keeps `url.uri_template` instead, which is the field a latency breakdown groups by.

## Tests

Integration tests start a Postgres container. Docker must run for this. The app under test creates
the one table it needs, the same way production does.

```bash
uv run pytest
```

## Lint & type-check

```bash
uv run ruff check .          # lint
uv run ruff format .         # format
uv run basedpyright .        # type check
```
