# Referrals MCP

Researches people in public web sources for an MCP client that cannot run web searches itself.
It runs each request in a preconfigured Unique space, which has web search turned on, and
returns the space's answer as structured output:

| Tool | What it does | Space |
|---|---|---|
| `research_person` | A due-diligence report on a person by first name, last name and location, in Markdown with the sources it cited | `REPORTS_SPACE_ID` |
| `research_network` | Finds out who a person is, then researches and ranks the people around them as referral leads | `NETWORK_SPACE_ID` |
| `get_network` | The network result already on file for a person; the research runs when there is none | `NETWORK_SPACE_ID` |
| `research_lead` | Researches one lead of a network further | `NETWORK_SPACE_ID` |
| `get_job` | Waits for a job any of the four started, and returns its result | |

## How a request runs

A report takes several minutes and a network up to a few hours, longer than an MCP client waits
for one tool call (the Unique MCP Hub stops waiting after 30 seconds). So every request is a job:

1. The tool starts the job in the background and waits up to `JOBS_WAIT_SECONDS`. If it is not
   done by then, the call returns `status: running` and a `job_id`.
2. The client calls `get_job` with the `job_id`, and each call waits again, until it returns
   `status: done` with the result: `report` for `research_person`, `network` for the other three.

A client that supports MCP tasks (the `io.modelcontextprotocol/tasks` extension, protocol 2026-07-28
or later) needs none of that. The four tools are declared `task=optional`, so such a client gets
a task handle straight away, polls `tasks/get` itself and receives the finished result, and can
cancel the task, which cancels the job and deletes its chat. Any other client keeps the rounds
above. The tasks run on `fastmcp-tasks` with its in-memory backend, so they live in the pod like
the jobs: a restart loses both.

Each job runs in a new chat of its space, visible to the run user (`visible: true`), titled without the
person's name, and without the run user's memory, which it neither reads nor updates. The chat is
deleted when the job ends, when it fails, and when the server stops; a failed delete is tried
once more. The answer is in once the space has written a complete answer: an answer split into
segments is done when its last answer segment is complete and no segment after it is still open,
so an interim answer between searches is never returned. A turn that pauses at an approval or a
search step with no answer segment keeps the job running until an answer arrives or its space's
`*_MAX_RUN_SECONDS` runs out. Unique's API only marks a deleted chat and its messages as
deleted. They are removed for good by the company's data-retention job, so set its retention to
match what you promise about keeping data.

### The network answer

The network space runs the `remy-referral-network-research` skill. The MCP sends it the request
as the skill reads it, one `Label: value` a line (`Request: research_network`, `First name: …`,
`Client: cw-…`, `Coverage: …`, `Leads: …`, `Minutes: …`), and the skill ends every answer with
one ```` ```json ```` block of its `network-answer` shape. The MCP reads the last such block. An
answer without one gets a follow-up in the same chat, at most twice, asking the space to finish
with the block; after that the job fails. A block whose status is `failed` fails the job with the
space's reason.

A finished network's block only counts the people: its leads and its narrative are in the result
file the block names, `network-result.json` in the run user's knowledge base. The MCP reads it
through `GET /content/{id}/file`. When it cannot, it logs a warning and returns the block with the
answer's own text as the narrative and no leads. A lead keeps only the sources with a public
https link.

A name that fits several people returns `status: needs_choice` with the candidates; the client
asks the user which one is meant and repeats the request with that candidate's `nc-…` id as
`client_id`. Later requests about the same person use the `cw-…` id the result gives.

### The job store

Jobs are kept only in memory, at most `JOBS_MAX_ENTRIES` of them (1000 by default), running ones
included. A large report (60 KB of text, 60 sources) takes about 110 KB, as does a network of 30
leads, so a full store takes about 110 MB. The server itself needs about 150 MiB, which the
chart's 512Mi memory limit holds with the store. Raise `resources.limits.memory` with
`JOBS_MAX_ENTRIES`. When a new job needs room, the store evicts:

1. a job the client has already read, oldest first;
2. otherwise the oldest finished job nobody has read yet. If it is younger than
   `JOBS_UNREAD_WARN_SECONDS`, a warning is logged, since the store is too small for the load;
3. never a running job. A store full of running jobs refuses a new one with a "try again" error.

`get_job` with an id the store no longer knows, because it was evicted or the server restarted,
fails and asks the client to make the request again. A job fails when it runs longer than its
space's `*_MAX_RUN_SECONDS`, and when its chat could not be read three times in a row.
Because the store is in memory, the chart runs one replica: its schema caps `replicaCount` at 1,
`autoscaling` and `keda` must stay off, and `strategy` is `Recreate`, so a rollout stops the old
pod before the new one takes calls rather than running jobs on both.

Each job runs in a trace of its own, a `job` span carrying its id and kind, linked to the tool
call that started it: the call ends in seconds, the job runs for minutes or hours. The job's log
lines carry that trace's id as `correlation_id`.

Logs and spans never carry the person's name, the location, the prompt or the answer: only job
ids, kinds, ages and the names of the arguments. An error from Unique is logged without its
message, which quotes the start of its body, and the body may echo the request. Neither is a
failed space answer's message, which may quote the space.

## How the MCP calls Unique

It calls unique-api at `UPSTREAM_API_URL` as the user `UPSTREAM_USER_ID` of the company
`UPSTREAM_COMPANY_ID`, in one of two ways:

- **Inside the cluster** (the chart's default): unique-api trusts these two headers, so no key is
  sent.
- **Through Unique's API gateway**, for an MCP outside the cluster: set `UPSTREAM_API_URL` to
  `https://<api host>/public/chat`, and `UPSTREAM_APP_ID` and `UPSTREAM_API_KEY` to an app key
  of the company. The gateway checks the key and the company before it passes the call on, so a
  key scoped to a user must belong to `UPSTREAM_USER_ID`. The key is only sent over https and is
  redacted from logs. It is created in Unique, not by Terraform, so it goes into Key Vault by
  hand. The gateway's route only takes the API version the spec names (`x-api-version`), so a
  spec refreshed to a new version needs the route to take it first.

The API refuses `x-service-id` on its space routes, so it is never sent. The user needs USE
access to the spaces `REPORTS_SPACE_ID` and `NETWORK_SPACE_ID`, read access to the files the
network space writes, and the `chat.chat.basic` role. Give it access to nothing
else: whoever has a token for this MCP acts as that user.

It needs unique-api 2026.44.0 or later: earlier releases refuse the chat's `visible` field and the poll's
`excludeGptRequest`, so every job fails.

It calls API version `2026-03-01` through a client generated from
`src/referrals_mcp/upstream/openapi.yml`, unique-api's spec trimmed to the four space
operations a job uses and `GET /content/{id}/file`, which reads the network's result file.
The codegen refuses that route's binary response, so `upstream/content.py` declares it by hand
and the client parses the file as JSON. Besides the trimming, the operations' `security` is dropped (inside the
cluster the API trusts `x-company-id` and `x-user-id`), `CreateSpaceMessageRequestDto` loses
`modelChoice` and `scopeRules`, free-form fields this MCP never sends, `MessageDto` loses
`assessment`, which it never reads, `take` and `skip` are integers, as unique-api validates
them, and the file route's `chatId` is optional, as unique-api reads it. unique-api builds its spec at runtime, so the file is refreshed from a built unique-api
folder that also has the local env the uq stack writes (`.env.cache`, then `.env.local`), since
unique-api checks its config as it boots:

```bash
(cd <monorepo>/next/services/unique-api && pnpm build)
uv run poe refresh-spec <monorepo>/next/services/unique-api
uv run poe codegen
```

Inside the cluster, the chart builds `UPSTREAM_API_URL` from
`internalServices.dependencies.uniqueApi`. The cluster's internal-services registry gives its name
and namespace, and the dependency also lets the pod reach unique-api through the network policy.
unique-api's own network policy has to let this MCP in as well. Through the gateway, set
`mcpConfig.unique.apiUrl` and `mcpConfig.unique.appId`, and let the pod reach the gateway.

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
- `/token` takes the id and secret either way OAuth allows: by Basic auth, as the Unique MCP Hub
  sends them, with or without the id in the form, or in the form, as Claude does. A request
  that sends the secret both ways is refused.
- `MCP_AUTH_TOKEN_SIGNING_KEY`: signs the tokens. Only this server uses it; the caller never
  sees it. A new value ends every token, so it stays the same between rotations.

The Terraform module `deploy/terraform/azure/referrals-mcp-secrets` generates the client
secret and the signing key into Key Vault. Turn either off with `create_client_secret` or
`create_token_signing_key` when the deployment provides it another way, such as the signing key
from an External Secrets generator. Raising its `rotation` renews the ones it generates together.
A new signing key ends every token; a new client secret has to be entered by the caller before it
can connect again. A secret the module does not generate is rotated wherever it comes from. The
client id stays the same. The server reads both when it starts, so a rotation only
takes effect once the pod restarts with both new values; until then the old secret and tokens
still work. Restart it after the new values are synced, and check that an old token gets a 401.

`/authorize` shows no sign-in page: it sends a code straight to the registered callback. The code
is worth nothing without the client secret and the PKCE verifier at `/token`. A code lasts 60
seconds, and at most 1000 wait for an exchange. A full store refuses new sign-ins with
`temporarily_unavailable` rather than drop a waiting code, so a flood of `/authorize` requests
can delay a sign-in but not break one under way. Access tokens
(`MCP_AUTH_ACCESS_TOKEN_MINUTES`) and refresh tokens (`MCP_AUTH_REFRESH_TOKEN_DAYS`) are signed
JWTs whose subject is the client id, so they survive a restart. They cannot be revoked one by
one: raise the module's `rotation` to cut the caller off. Client registration
(`/register`) and revocation (`/revoke`) are not offered.

## Configuration

`.env.example` lists every variable. A commented-out line shows the default; a set line, such as
`MCP_AUTH_MODE=none`, is a value for running locally. The Helm chart maps every setting that is
not a secret from `mcpConfig` in its `values.yaml`, and its schema refuses to render until a
deployment sets:

- `mcpConfig.server.baseUrl`, the public https origin;
- `mcpConfig.unique.companyId`, `mcpConfig.unique.userId`, `mcpConfig.reports.spaceId` and
  `mcpConfig.network.spaceId`;
- `mcpConfig.auth.client.clientId` and `mcpConfig.auth.client.redirectUris`, the id the caller
  enters and its OAuth callback URLs.

The secrets `MCP_AUTH_CLIENT_SECRET`, `MCP_AUTH_TOKEN_SIGNING_KEY` and, through the gateway,
`UPSTREAM_API_KEY` come through `extraEnvSecrets` or `envVars` with `secretKeyRef`. Set
`internalServices.dependencies.uniqueApi.namespace` when unique-api runs in another namespace and the cluster has no internal-services registry, and
turn on `internalServices.dependencies.otelTraces` to
send traces to the cluster's collector.

### The prompts

Each space's prompt lives in the code and can be overridden by a deployment, to try a change
without a release:

- `REPORTS_PROMPT` (`mcpConfig.reports.prompt`) replaces the due-diligence prompt in
  `contexts/reports/prompt.py`. It names the person as `{first_name}`, `{last_name}` and
  `{location}`, each at least once.
- `NETWORK_PROMPT` (`mcpConfig.network.prompt`) replaces the message the network space is sent,
  in `contexts/networks/requests.py`. It names `{request}`, where the request's lines go, at
  least once.

A prompt writes a literal brace twice, `{{` or `}}`. Anything else in braces, including
`{first_name.upper}` or `{location!r}`, stops the server from starting, as does a placeholder
left out. The chart passes a prompt on as it is, line breaks included, and never as a Helm
template. Remove the setting to go back to the built-in prompt, and move a change that works into
the code.

## Run it locally

```bash
cp .env.example .env   # then set UPSTREAM_COMPANY_ID, UPSTREAM_USER_ID and both space ids
uv sync
uv run referrals-mcp
```

With `MCP_AUTH_MODE=none` it serves `http://127.0.0.1:8000/mcp` without sign-in, and only on
loopback. `UPSTREAM_API_URL` points at unique-api of a local Unique stack.

`uv run poe ci` runs every check CI runs.
