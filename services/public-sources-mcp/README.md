# Public Sources MCP

Researches a person in public web sources for an MCP client that cannot run web searches itself.
Its one tool, `research_person`, takes a first name, a last name and a location, and nothing
else. It runs a fixed due-diligence prompt in a preconfigured Unique space, which has web search
turned on, and returns the space's report in Markdown with the sources it cited.

## How a report runs

A report takes several minutes, longer than an MCP client waits for one tool call (the Unique MCP
Hub stops waiting after 30 seconds). So the tool works in rounds:

1. The first call starts the report in the background and waits up to `REPORTS_WAIT_SECONDS`.
   If it is not done by then, the call returns `status: running` and a `job_id`.
2. The client calls again with the `job_id` and the same three fields, and each call waits again,
   until it returns `status: done` with the report.

Each report runs in a new hidden chat of the space (`visible: false`), titled without the
person's name. The chat is deleted when the report is in, when it fails, and when the server
stops. The report is in once the whole answer has settled, by the same rule the chat itself
uses: an answer split into segments is done when its last answer segment is complete and no
segment after it is still open, so an interim answer between searches is never returned. Unique's
API only marks a deleted chat and its messages as deleted. They are removed for
good by the company's data-retention job, so set its retention to match what you promise about
keeping data.

Reports are kept only in memory, at most `REPORTS_MAX_ENTRIES` of them (1000 by default),
running ones included. A large report takes about 110 KB, so a full store takes about 110 MB,
which the chart's 512Mi memory limit holds beside the server.
When a new report needs room, the store evicts:

1. a report the client has already read, oldest first;
2. otherwise the oldest finished report nobody has read yet. If it is younger than
   `REPORTS_UNREAD_WARN_SECONDS`, a warning is logged, since the store is too small for the
   load;
3. never a running report. A store full of running reports refuses a new one with a "try again"
   error.

A `job_id` the store no longer knows, because it was evicted or the server restarted, starts the
report again and returns a new `job_id` with `restarted: true`. That is why the client sends the
three fields on every call. A report that runs longer than `REPORTS_MAX_RUN_SECONDS` fails, and
so does one whose status could not be read three times in a row.
Because the store is in memory, the chart runs one replica.

Each report runs in a trace of its own, a `report` span carrying its `job_id`, linked to the tool
call that started it: the call ends in seconds, the report runs for minutes. The report's log
lines carry that trace's id as `correlation_id`.

Logs and spans never carry the person's name, the location or the report: only job ids, ages and
the names of the arguments. An error from Unique is logged without its message, which quotes
the start of its body, and the body may echo the request.

## How the MCP calls Unique

It calls unique-api inside the cluster, at `UPSTREAM_API_URL`, as the user
`UPSTREAM_USER_ID` of the company `UPSTREAM_COMPANY_ID`. Inside the cluster the API trusts these
two headers, so no API key is needed. The API refuses `x-service-id` on its space routes, so it is
never sent. The user needs USE access to the space `REPORTS_SPACE_ID` and the `chat.chat.basic`
role. Give it access to nothing else: whoever has a token for this MCP acts as that user.

It needs unique-api 2026.44.0 or later: earlier releases refuse the hidden chat and the poll's
`excludeGptRequest`, so every report fails.

It calls API version `2026-03-01` through a client generated from
`src/public_sources_mcp/upstream/openapi.yml`, unique-api's spec trimmed to the four space
operations a report uses. unique-api builds its spec at runtime, so the file is refreshed from a
built unique-api folder that also has the local env the uq stack writes (`.env.cache`), since
unique-api checks its config as it boots:

```bash
(cd <monorepo>/next/services/unique-api && pnpm build)
uv run poe refresh-spec <monorepo>/next/services/unique-api
uv run poe codegen
```

The chart builds `UPSTREAM_API_URL` from `internalServices.dependencies.uniqueApi`. The cluster's
internal-services registry gives its name and namespace, and the dependency also lets the pod reach
unique-api through the network policy. unique-api's own network policy has to let this MCP in as
well.

## Sign-in

The caller is a company, not a person: every user of its MCP client shares one login. The MCP is
the OAuth server for one client only, which is registered by hand on both sides, as an MCP client
without dynamic client registration does it:

- `MCP_AUTH_CLIENT_ID` and `MCP_AUTH_CLIENT_SECRET`: the client the caller registers in its MCP
  client, together with this MCP's URL. Both may only use letters, digits and `.`, `_`, `~`, `-`,
  which Basic auth sends unchanged. The id is not a secret: it travels in the sign-in URL and
  names the caller in logs and traces. It is chart config, chosen once per deployment, such as a
  UUID.
- `MCP_AUTH_REDIRECT_URIS`: the caller's OAuth callback URLs. A code is only ever sent to one of
  them.
- `MCP_AUTH_TOKEN_ENDPOINT_AUTH_METHOD`: how the client sends its secret to `/token`,
  `client_secret_basic` (what the Unique MCP Hub does) or `client_secret_post`. With Basic auth
  the client may leave its id out of the form, as the Hub does.
- `MCP_AUTH_TOKEN_SIGNING_KEY`: signs the tokens. Only this server uses it; the caller never
  sees it. A new value ends every token, so it stays the same between rotations.

The Terraform module `deploy/terraform/azure/public-sources-mcp-secrets` generates the client
secret and the signing key into Key Vault. Raising its `rotation` renews both together: every
token stops working, and the caller has to enter the new secret before it can connect again. The
client id stays the same.

`/authorize` shows no sign-in page: it sends a code straight to the registered callback. The code
is worth nothing without the client secret and the PKCE verifier at `/token`. At most 100 codes
wait for an exchange; a new one drops the oldest. Access tokens
(`MCP_AUTH_ACCESS_TOKEN_MINUTES`) and refresh tokens (`MCP_AUTH_REFRESH_TOKEN_DAYS`) are signed
JWTs whose subject is the client id, so they survive a restart. They cannot be revoked one by
one: raise the module's `rotation` to cut the caller off. Client registration
(`/register`) and revocation (`/revoke`) are not offered.

## Configuration

`.env.example` lists every variable with its default. The Helm chart maps every setting that is
not a secret from `mcpConfig` in its `values.yaml`, and its schema refuses to render until a
deployment sets:

- `mcpConfig.server.baseUrl`, the public https origin;
- `mcpConfig.unique.companyId`, `mcpConfig.unique.userId` and `mcpConfig.reports.spaceId`;
- `mcpConfig.auth.client.clientId` and `mcpConfig.auth.client.redirectUris`, the id the caller
  enters and its OAuth callback URLs.

The secrets `MCP_AUTH_CLIENT_SECRET` and `MCP_AUTH_TOKEN_SIGNING_KEY` come
through `extraEnvSecrets` or `envVars`. Set `internalServices.dependencies.uniqueApi.namespace`
when unique-api runs in another namespace and the cluster has no internal-services registry, and
turn on `internalServices.dependencies.otelTraces` to
send traces to the cluster's collector.

## Run it locally

```bash
cp .env.example .env   # then set UPSTREAM_COMPANY_ID, UPSTREAM_USER_ID and REPORTS_SPACE_ID
uv sync
uv run public-sources-mcp
```

With `MCP_AUTH_MODE=none` it serves `http://127.0.0.1:8000/mcp` without sign-in, and only on
loopback. `UPSTREAM_API_URL` points at unique-api of a local Unique stack.

`uv run poe ci` runs every check CI runs.
