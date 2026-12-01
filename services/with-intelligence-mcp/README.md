# with-intelligence-mcp

An MCP server over the [With Intelligence](https://www.withintelligence.com/) v3 REST API —
investor data for alternative markets, built for the investor-relations use case: institutional
investors and their contacts, fund rosters, mandates, allocation intentions, funds and managers,
and editorial coverage.

With Intelligence has no OAuth of its own, so this service *is* the OAuth 2.1 authorization
server for its MCP clients: a client registers dynamically, gets redirected to a login form
hosted here, and submits the username and password `POST /v3/auth/sign-in` accepts.
With Intelligence session that comes back — a 1-hour access token over a 30-day refresh token — is
encrypted (Fernet) and stored in Postgres per user, so every tool call acts as that user rather
than as a shared service account.

> **Status: authenticated, four tools.** Every MCP client logs in through the hosted form and
> is served as itself. `get_investor`, `get_people_for_investor`, `get_investments`, and
> `get_mandates` answer against the live API.

## Layout

```
src/with_intelligence_mcp/
  app.py                 ASGI assembly: logging, metrics, FastMCP, TOOLS, routes, lifespan
  dependencies.py        cached providers for configs, engine, session factory
  teardown.py            close_singletons(): release the pools, drop every cached provider
  config.py              one BaseSettings class per concern; read by the config providers
  logging.py metrics.py  cross-cutting
  features/              what the connector does; each may own tools/ and dependencies.py
  server/                how it's exposed over MCP
    instructions.py
    tools/registry.py    the hand-written TOOLS list create_app registers
  db/
```

The layering rule is that **nothing under `features/` may import from `server/`** — the server
wires features together, never the reverse. `tests/test_layering.py` enforces it, along with six
more rules; each rule's detector is itself tested, so the guards mean something before there are
features to guard.

## Adding a feature or tool

1. Create `features/<name>/` with the model layers `wi_responses` → `internal_dto` → `responses`.
2. Put the fetch in a module named after the function it defines.
3. Add `dependencies.py` with an `@lru_cache(maxsize=1)` provider only if the feature owns a
   long-lived service, exported through `__init__` and listed in `teardown.PROVIDERS`.
4. Add `tools/<tool_name>.py` defining exactly one `FunctionTool` bound to a symbol matching the
   filename.
5. Declare collaborators as `Depends(...)` parameters, which stay out of the published schema.
6. Write the test under `tests/features/<name>/tools/`, passing collaborators as kwargs rather
   than standing up a database.

Three rules an agent will otherwise break, each enforced by a test: a tool is registered by being
added to `server/tools/registry.py` as well as written, and nothing under `features/` may import
`server/` (both `tests/test_layering.py`); a cached provider is torn down by being listed in
`teardown.PROVIDERS` as well as written (`tests/test_teardown.py`).

## Run locally

```bash
cd services/with-intelligence-mcp
cp .env.example .env   # fill DB_* and WITH_INTELLIGENCE_MCP_ENCRYPTION_KEY
uv sync
uv run alembic upgrade head
uv run with-intelligence-mcp
```

- MCP endpoint: `http://localhost:9011/mcp` (HTTP transport, OAuth required)
- Login form: `GET /login?request_id=...` — reached by redirect, not by hand
- Health: `GET /health` — liveness via `unique_mcp.monitoring.setup_ops`
- Probe: `GET /probe` — process-up (setup_ops)
- Ready: `GET /ready` — 503 when Postgres is unreachable
- Metrics: `GET /metrics` — Prometheus (setup_ops)

Generate the encryption key with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Point MCP Inspector (`npx @modelcontextprotocol/inspector`) at the endpoint with transport
"Streamable HTTP" and press Connect: an anonymous call is refused with 401 plus the OAuth
metadata, so the client registers itself, runs PKCE and opens the login form in a browser. Submit
the username and password the With Intelligence platform accepts — not the one-time passcode from
their onboarding mail, which sets a password on their site and is never seen by this service. The
password buys a With Intelligence session and is then discarded — the access and refresh tokens it returns
are what gets encrypted and stored against your user id, so tool calls query With Intelligence as
you. Idle longer than the 30-day refresh lifetime and you log in again.

Postgres is required: OAuth token validation reads it on every request.

### Allowed redirect URIs

Registration is open, so the redirect URI is what keeps an authorization code with the client the
user meant. A client is refused with `invalid_redirect_uri` unless every redirect URI it registers
is loopback `http`/`https` (`localhost`, `127.0.0.1`, `[::1]`, any port), `https` on a host in
`AUTH_ALLOWED_REDIRECT_HOSTS`, or a scheme in `AUTH_ALLOWED_REDIRECT_SCHEMES`. An `https` URI on an
allowed host must use port 443 or no port. Fragments, userinfo,
and `javascript:`, `data:`, `file:` and similar schemes are always refused. The login form names the
host the user is sent to after signing in.

Unique chat and admin are not in the default. They register
`https://<chat-host>/chat/mcp/oauth/callback` and `https://<chat-host>/admin/mcp/oauth/callback`.
`<chat-host>` is the Unique app, not this server: unique prod is `next.unique.app`, qa is
`next.qa.unique.app`, uat01 is `uat1.unique.app`. A single tenant's own host is added the same
way. Set `AUTH_EXTRA_REDIRECT_HOSTS` to that host. It is appended to the allowlist in effect.
`AUTH_ALLOWED_REDIRECT_HOSTS`, when set, replaces the default as the whole list.

In Helm these are `mcpConfig.auth.extraRedirectHosts`, `mcpConfig.auth.allowedRedirectHosts` and
`mcpConfig.auth.allowedRedirectSchemes`. The chart ships the default lists and requires
`extraRedirectHosts` with no default, so an overlay that leaves out its chat host fails to render
instead of refusing Unique's registration at the first login. Set it to `[]` for a deployment no
Unique app connects to.

| Variable | Default | Why |
|---|---|---|
| `AUTH_ALLOWED_REDIRECT_HOSTS` | Hosted MCP clients | Setting it replaces the default with exactly this list |
| `AUTH_EXTRA_REDIRECT_HOSTS` | empty | Hosts appended to the allowlist in effect, such as a single tenant's chat host |
| `AUTH_ALLOWED_REDIRECT_SCHEMES` | `cursor` | Cursor registers `cursor://anysphere.cursor-mcp/oauth/callback` |

The default hosts, with the client each one belongs to and its source, are listed in backstop-mcp's
[authentication doc](../backstop-mcp/docs/operator/authentication.md#Default-hosts). Both servers
share the list through `mcp-credential-auth`.

Loopback already covers Claude Code, Codex CLI, Gemini CLI, Goose, VS Code, Cursor, Windsurf, Zed
and MCP Inspector. Mistral Le Chat, Glean and self-hosted clients (Open WebUI, LibreChat, n8n on
the customer's own domain) have no shared host; add the host the registration log rejects.

The host and scheme lists are comma-separated. The Helm chart sets both under `env` to the default,
and a test keeps that copy equal to the one in the code. An overlay that sets either replaces it, so
it names every host, and `null` returns to the default in the code. A client registered before the
check keeps only the redirect URIs the lists still accept.

## Migrations

```bash
uv run alembic upgrade head                          # apply
uv run alembic revision --autogenerate -m "message"  # create
uv run alembic downgrade -1                          # roll back one
```

## Tests

```bash
uv run pytest
uv run pytest tests/features/auth -q   # a subset
```

The suite needs a Postgres. It starts a container by default, so Docker must be running; set
`TEST_DB_URL` to use one that is already running instead:

```bash
TEST_DB_URL=postgresql://postgres:postgres@127.0.0.1:5432/wi_test uv run pytest
```

## Lint & type-check

```bash
uv run ruff check .          # lint
uv run ruff format .         # format
uv run basedpyright .        # type check
```

## With Intelligence API

Read `agentic/skills/with-intelligence-api/` before adding a feature that touches a new entity.
Its `scripts/` directory answers the two kinds of question. From this service directory:

```bash
uv run agentic/skills/with-intelligence-api/scripts/spec.py paths investor
uv run agentic/skills/with-intelligence-api/scripts/spec.py schema InvestorExtended
uv run agentic/skills/with-intelligence-api/scripts/explore.py /v3/investors/2504
```

The installed skill runs them from its own directory, as `uv run scripts/spec.py` and
`uv run scripts/explore.py`. Those paths are relative to the folder that contains `SKILL.md`.

`spec.py` needs no credentials — the spec is public. `explore.py` signs in with the username and
password from the skill's `scripts/.env`, caches the token and every response, and only ever GETs.

The wire models under `features/*/wi_responses.py` are hand-written, and
`tests/test_spec_conformance.py` checks every field they declare against With Intelligence's own
schemas — a field that no longer exists, or one whose type is an object where we wrote a string,
fails the suite. The schemas it compares against are pruned into
`tests/spec/wi_schemas.json`; refresh them, as a deliberate and readable diff, with:

```bash
uv run agentic/skills/with-intelligence-api/scripts/spec.py snapshot
```

Add a schema name to `SNAPSHOT_ROOTS` in that `spec.py` when a feature starts modelling
a new entity. What conformance cannot tell you is whether a field is ever populated — for that,
record a real response with `explore.py`.

Three things about it shape most of the code here: listings return `{id, name, updated_at}` and
the rich record lives at `GET /{id}`; filters take vocabulary **ids** (`primary_strategy_id`,
`country_id`, …) resolved from ~70 small listing endpoints; and an empty result can mean "not
licensed" rather than "nothing there".
