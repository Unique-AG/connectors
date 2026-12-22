# mcp-openapi

Shared building blocks for MCP servers that expose a third-party API described by an OpenAPI spec, built on `FastMCP.from_openapi`. Nothing in it is specific to one vendor. [`exp-tiingo-mcp`](../../services/exp-tiingo-mcp) is the reference consumer.

## Install

In a service's `pyproject.toml`:

```toml
dependencies = ["mcp-openapi==0.1.0"]

[dependency-groups]
dev = ["mcp-openapi[codegen]==0.1.0"]  # only the script that regenerates models needs the extra

[tool.uv.sources]
mcp-openapi = { path = "../../packages/mcp-openapi" }
```

A service Dockerfile has to `COPY packages/mcp-openapi` before `uv sync`, like `backstop-mcp` does for `mcp-configs`.

## Modules

- `mcp_openapi.upstream`: `OperationClient(spec, http)` calls the operations of a spec. `Operation[T, R](operation_id, adapter)` ties an operationId to `T`, the type its response is parsed into, and `R`, the `<Operation>Request` model `call` takes. `R` defaults to None, so an `Operation[T]` written by hand is only called with `call_untyped`. It calls an operation in one of three ways, from most checked to least:
  - `call(operation, request, headers=...)` takes the operation's generated `<Operation>Request`, with its path parameters as `path`, its query parameters as `query` and its JSON body as `body`. The type check verifies each, by its snake_case name, and pydantic checks the spec's bounds before anything is sent. Each field is sent under the spec's name. A path value that is empty, `.` or `..` is a `ValueError`, since it would send the request to another endpoint. A query field left as None is not sent, and the body sends the fields that were set, so one set to None is sent as null. Use it for every operation the spec describes correctly.
  - `call_untyped(operation, **arguments)` takes the arguments as the spec names them (path, query, header and flattened body arguments) and rejects an unknown or missing one with a `ValueError` when the call runs. Use it where the spec is wrong for the operation, so its request model would be too.
  - `call_raw(method, path, adapter, params=..., json=..., headers=...)` is for endpoints the spec does not document. It sends a path relative to the base URL through the same client, so auth, hooks, retries, locks and error mapping are the same, and parses the body with `adapter`. Nothing checks its arguments, and anything but a path is a `ValueError`.

  Each parses the JSON body into the operation's type. `UpstreamError` is a `ToolError`, so its text reaches the client. It carries the status, method, URL without the query string and the first 200 characters of the error body, or the path of the field that does not fit. `retry_policy=` (keyword-only, default `None`) takes any `RetryPolicy`. Without one each request is sent once. `lock_config=` (keyword-only, default `None`) takes a `LockConfig`. Its lock is held around each attempt and released while a retry waits. Only acquiring the lock is timed: a request that does not get it within `acquire_timeout_seconds` fails with `LockTimeoutError`, an `UpstreamError`. `response_check=` (keyword-only, default `None`) takes a `ResponseCheck`, a callable that sees every parsed response of `call`, `call_untyped` and `call_raw` and raises an `UpstreamError` for one the upstream sent as a success but that is a failure, such as a 200 whose body is an error. A request that finds none of the client's connections free within its pool timeout, when the `httpx2.AsyncClient` has `limits=`, fails with an `UpstreamError` that says so.

  `max_response_bytes=` (keyword-only, default `None`) caps how much of a body is read. It is off unless set: without it every body is read whole and the retry policy is used as given.
  - A 2xx whose body, as decoded, passes the cap is refused with `ResponseTooLargeError`, an `UpstreamError` that names the method and the URL without the query string or credentials, never the body. No retry policy sends it again.
  - Any other status, an error or a redirect the client does not follow, is cut at the cap instead, so its status and `Retry-After` still reach the retry policy, and its message still shows the start of the body.
  - The body is streamed and each decoded chunk is counted before it is kept, so no more than the cap is collected, though a decoder may still expand one received chunk in memory before it is counted. A 2xx that declares a `Content-Length` over the cap is refused before its body is read, except on a HEAD request or a 304, where the length describes a body that is not sent.
  - The cap covers the body `OperationClient` reads, not one something else reads first. A client that follows redirects is refused with a `ValueError`, since `httpx2` reads each redirect's body whole. An auth flow that answers a challenge (it reads the challenge's body), a response hook that reads the body, and a transport that reads it, such as a caching one, are not capped.
  - With a cap, the client copies the policy's `AsyncRetrying` with a narrower `retry`, which still sees every other result and exception and is awaited when it is a coroutine. So the policy's `AsyncRetrying` must support `copy` and decide every resend in `retry`.
- `mcp_openapi.retry`: `RetryPolicy` is a protocol with one method, `retrying()`, which returns a new tenacity `AsyncRetrying` for each request. `RetryAfterPolicy()` is a ready-made one. It retries a 429 or 503 (`statuses`) after the delay `Retry-After` asks for, in seconds or as an HTTP-date. Without the header it waits for `backoff` (default: exponential with jitter, starting at 1s), capped at `max_wait_seconds` (default 30). It does not retry a response that asks for more than that ceiling, and it stops after `max_attempts` (default 5). Any request is sent again on a 429, and only an idempotent one (`GET`, `HEAD`, `OPTIONS`, `PUT`, `DELETE`, `TRACE`) on another status, since a gateway's 503 may come after the upstream applied the request. It only sees errors raised by `raise_for_status`, so a response hook that raises its own exception skips retries.
- `mcp_openapi.lock`: `RequestLock` is a protocol with one method, `hold(request)`, which returns an async context manager. `request` is the outgoing `httpx2.Request`, with the method, URL, query, body and the client's default headers, so a lock can be keyed on the caller's `Authorization` header or read the caller from a context variable. The client cancels entering it when it outlasts the timeout, so an implementation must not leave the lock taken then. `LockConfig(lock=..., acquire_timeout_seconds=...)` pairs a lock with that timeout. A `TimeoutError` the lock raises itself, such as a socket timeout, passes through as it is. The package ships no lock. An `asyncio.Semaphore`, a Postgres advisory lock or a Redis lock each fits behind `hold`.
- `mcp_openapi.headers`: `only_headers(allowed, fixed, origin=...)` is an httpx request hook. It drops every header not in `allowed` (plus the ones a request cannot go without) and sets `fixed` only on requests to `origin`, so a redirect to another host never receives an `Authorization` header.
- `mcp_openapi.openapi`: `load_spec(text)` reads a YAML or JSON spec with every mapping key as the text it is written as. `yaml.safe_load` reads an unquoted `200:` status code, `01:` discriminator mapping key or `no:` property as an int or a bool, which OpenAPI does not allow, so FastMCP and `OperationClient` reject the spec it returns; load a spec for them with `load_spec` instead. The codegen and the scaffold read specs with it. It raises `ValueError` when the text is not YAML, is empty or is not a mapping, and, with the line and column, when a mapping key is not text or a mapping gives the same key twice, such as `200:` and `'200':`, or two merge keys (`<<`). Merge keys (`<<`) go through PyYAML, and PyYAML 6.0.4 can merge the wrong value for a one-character key: `{<<: {k: 1}, k: 3}` merged elsewhere gives `k: 1`, and `<<: [*a, *b]` may let the second anchor win. `yaml.safe_load` does the same. Keep merge keys out of a spec you vendor. `route_map(exposed)` exposes the listed operationIds and hides the rest, `set_tool_hints` marks generated tools read-only (GET) and open-world, `TOOL_HINTS` is the same annotation for hand-written tools, and `mcp_name(operation_id, remove_prefix="")` turns a camelCase or kebab-case operationId (`getDailyPrices`, `get-companies-kyckrId`) into a snake_case tool name. `remove_prefix` is keyword-only.
- `mcp_openapi.codegen` (needs the `codegen` extra): `generate_response_models` writes pydantic models for the responses of the listed operations, with the spec's field descriptions. `fields` trims a model to the fields a tool returns. Its keys are schema names, or `<Operation>Response` for a response written in place, not the class name a model gets (`venue`, not `Venue1`). A response model copied from a component is trimmed as the component is, unless `fields` names the copy. `allow_extra_fields=True` keeps the fields the spec does not declare instead of dropping them; a field cut by `fields` then stays in the data as an untyped extra, so only the schema is trimmed. Each field is named in snake_case, with the spec's name as its alias, so a model validates the vendor's JSON and `model_dump(by_alias=True)` gives it back. `snake_case_fields=False` keeps the spec's names. A success response written in place as an object (with fields or a map, or `allOf`/`oneOf`/`anyOf`) gets a model named after its operation (`get-companies` gives `GetCompaniesResponse`). A schema's model takes the name datamodel-codegen gives it (`address` gives `Address`, or `Address1` when another model took `Address` first). `generate_response_models` returns the model each operation's response parses into, by operationId, and `generate_operations` takes that as `response_models`, so it imports the name the model got. A model cannot change a field it inherits. When a schema declares a field of its `allOf` `$ref` base again with another type or as required, the base's fields are copied into the schema's model instead of the model extending the base's, and the schema's own declaration is the one kept, required when the base requires it. When a schema only lists a field of its base as `required`, a response model leaves the field optional as the base declares it, while a request model copies the base in so the field stays required. A response that names an array of a schema with a model gets the type of its items (`list[Tag]`). A response that names a number, a map, an array of objects written in place or a `oneOf` imports that schema's model when no other generated model uses the schema, a use of itself aside. When one does, datamodel-codegen puts the schema's type in place there and writes no class of it, so the response gets a model named after its operation. An `allOf` over a `oneOf` or `anyOf` base, or one that adds no fields to bases without a class, gets no class of its own either. A free-form object still fails: it becomes `dict[str, Any]`, which a strict type check refuses. A schema whose `allOf` bases declare the same field with different types asks for a value no type satisfies, and its model keeps the last base's declaration. `generate_request_models` writes an `<Operation>Request` per operationId for `call`, with `<Operation>Path`, `<Operation>Query` and, for a body written in place, `<Operation>Body`. Its fields are snake_case and serialized to the spec's names (`serialization_alias`), so a request is built with Python names and sent with the vendor's. Each model extends `RequestModel`, which rejects a field it does not have. A component schema the request sends becomes `<Name>Input` (`Thing` gives `ThingInput`), so it does not clash with the `Thing` a response parses into. It keeps the spec's bounds and makes an enum a `Literal`. A body with a `discriminator` is typed as the union of the `<Name>Input` models it selects, each with the property as a `Literal` of the value its mapping gives, or of its schema name when the mapping leaves it out (`GiftSource`, not `GiftSourceInput`). Besides the schemas its mapping names, a discriminator with `oneOf` or `anyOf` branches selects those, and one on a base without them selects every schema that extends it through `allOf`, at any depth. Only the discriminators in what the requests send count, so one on a readOnly property does not. A value a mapping gives wins over the schema name a discriminator implies when no model keeps that discriminator, so a base whose subtypes all copy it in place does not contradict a union that maps them (`bird`, not `Bird`). The schemas they select are written even when no request names them otherwise, and a selected schema the request sends directly requires its value too. A model that requires a value declares the property once, in place of any declaration in its own `allOf` parts, and has its bases' fields copied in place instead of extending them, since a model cannot narrow the `str` a base declares to a `Literal`, and sends the property even when a base declares it readOnly, since the server needs it to pick the schema. A discriminator is left out when one of its values is not one the property's enums, length bounds and patterns allow, such as schema names where the enum says `COUNTRY`. Those are the declarations of the property on the discriminator's schema and on the schema the value selects, with their `allOf` parts: every declaration a schema or its parts written in place give counts, and only when there is none do its bases' count, since a model keeps its own declaration of a field. The schemas it would select then keep their enums and extend their bases, and `generate_request_models` warns with a `DroppedDiscriminatorWarning` naming the schema holding the discriminator (or `an inline schema`), the property, and each forbidden value with the schema it selects, which the codegen command prints. A mapping to a schema the spec does not have is left out too. A schema that the discriminators the models keep select by different values of one property is refused, as when the base is sent itself too, since its model could only send one of them. It drops the default of a string with a format, such as a date, and of an array or an `allOf`, `oneOf` or `anyOf` of one, `$ref`s followed: the model would type the field as a `date` and keep the default as text, and such a default is often a description such as `current date` rather than a value. It also drops a default that is not of its schema's type, such as text for an array, a list with an item of another type, or a value no `anyOf` or `oneOf` branch takes, which the model could not hold. A query parameter left out then is not sent, and the server applies its own default. Other query defaults are sent when the request has a query model, even an empty one (`query={}`). A request without `query` sends no query parameter, defaults included. A body is sent without its defaults. It leaves headers to the client and readOnly properties out, apart from a discriminator property a selected schema has to send. An operation `call` cannot send gets no request model: one with a body that is not JSON, a path parameter that is not a single value in `simple` style, or a query parameter that is not a single value or a list of them in exploded `form` style, nor a list of single values in `pipeDelimited` or `spaceDelimited` style that does not explode, which `call` sends as one value joined by `|` or a space. `generate_request_models` returns those operations with the reason, the codegen command prints them, and only `call_untyped` calls them. `generate_operations` writes one `Operation` constant per operationId (`GET_COMPANIES`), typed with its model and, with `requests_module`, its request model, with a comment above the constant of an operation that has none, and sorts the imports of the file it writes. The spec comes from a path or a URL, read with `load_spec`. All three functions reject specs that are not valid YAML or JSON or are not OpenAPI 3.0, operationIds that are not in the spec, and operationIds that would make an invalid, non-ASCII or repeated name. An error about the spec itself starts with its path or URL. An `allOf` part that is an `allOf` itself is read as its parts (`allOf: [{allOf: [$ref Base]}, Own]` as `allOf: [$ref Base, Own]`), unless it is a `$ref`, whose siblings 3.0 ignores, so its bases are copied in place and extended like any other. A schema that inherits from itself through `allOf` is refused. `generate_operations` also rejects an operation whose success response has no JSON body, or that has no model in `response_models`, such as one whose response is not an object, a named schema or an array of one. `generate_response_models` also rejects a `fields` key that names a model it does not generate.

## Codegen command

`uv run mcp-openapi-codegen [project-dir]` (needs the `codegen` extra) runs the generators from the `[tool.mcp-openapi]` table of the service's `pyproject.toml`. Paths are relative to the folder that holds it, and an unknown key is an error. `operation-ids`, `response-operation-ids` and `fields` can be written out or be a `"module:NAME"` reference to a value in the service's code, which is imported, so it lives in one place. `fields` written out is a `[tool.mcp-openapi.fields]` sub-table of `Model = ["field", ...]`.

```toml
[tool.mcp-openapi]
spec = "src/my_mcp/openapi/spec.yml"  # or spec-url = "https://..."
spec-source = "https://vendor.example.com/openapi.json"  # optional, where --refresh-spec fetches `spec` from; a URL or a path
operation-ids = ["getThing"]          # one Operation constant each
response-operation-ids = "my_mcp.openapi.routes:RESPONSE_MODELS"  # optional, models for these as well as for operation-ids
allow-extra-fields = true             # optional, default false
snake-case-fields = false            # optional, default true: snake_case response fields, aliased to the spec's names; requests are always snake_case
operation-module = "mcp_openapi.upstream"
models-module = "my_mcp.models.vendor_responses"
models-output = "src/my_mcp/models/vendor_responses.py"
requests-module = "my_mcp.models.vendor_requests"     # optional, with requests-output: request models for `call`
requests-output = "src/my_mcp/models/vendor_requests.py"
operations-output = "src/my_mcp/models/operations.py"
fields = "my_mcp.openapi.fields:RESPONSE_FIELDS"  # optional, trims a model to these fields
```

An API split into several specs, or called at two versions of one spec, names each spec in a `[tool.mcp-openapi.specs.<name>]` sub-table instead. Each takes the keys of the one-spec table and generates its own modules, so specs that share operationIds such as `getStatus` or schema names such as `Error` sit side by side, and so do `accounts-v1` and `accounts-v2`. Every spec needs a name, every output path and module must be unique, within a spec and across the specs, and the one-spec keys cannot sit beside `specs`.

```toml
[tool.mcp-openapi.specs.accounts-v2]
spec = "src/my_mcp/upstream/accounts_v2/openapi.yml"
operation-ids = ["getAccount"]
operation-module = "mcp_openapi.upstream"
models-module = "my_mcp.upstream.accounts_v2.vendor_responses"
models-output = "src/my_mcp/upstream/accounts_v2/vendor_responses.py"
operations-output = "src/my_mcp/upstream/accounts_v2/operations.py"

[tool.mcp-openapi.specs.cards]
spec = "src/my_mcp/upstream/cards/openapi.yml"
# ... the same keys, with outputs and modules of its own
```

A response model drops the spec's enums, so a model generated from an older version accepts a value a newer version adds. A request model keeps them as a `Literal`. In a response model, a required field marked `nullable` takes null, as OpenAPI 3.0 says, and stays required.

Two flags, never together:

- `--check` regenerates the files of every spec, puts them back as they were, and exits 1 with
  a diff for each one that changed. CI runs it in every service with a `[tool.mcp-openapi]`
  table, so a spec or table change that was not regenerated, or a generated file edited by hand,
  fails.
- `--refresh-spec [NAME]` fetches `spec-source` again and writes it over the vendored `spec`, a
  JSON spec as YAML, prints the operationIds added (`+`) and removed (`-`), then regenerates.
  With several specs it refreshes the spec `NAME`, or without a name every spec that has a
  `spec-source`, and puts the spec's name before what it reports for it, including the specs it
  skips. Put the project folder before the flag, since a word after it is read as `NAME`. It
  refuses a source that repeats a key, JSON or YAML, and leaves the vendored spec as it was. A
  removed operationId that `operation-ids` still lists fails the generation, and a removed or
  changed served tool fails the service's tool surface snapshot.

## Working on the package from a service

A service installs the package as a copy, so an edit in `packages/mcp-openapi` is not seen until `uv sync --reinstall-package mcp-openapi`. To run a service against the live source without changing any config, use `uv run --with-editable ../../packages/mcp-openapi pytest` from the service folder.

## Checks

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run basedpyright
```

CI runs the same sequence in this folder, and also runs every service that depends on the package.
