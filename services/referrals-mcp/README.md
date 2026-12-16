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
| `show_network` | Shows the user a finished network as a map, in an MCP App | |
| `show_progress` | Shows the user a research's progress while it runs as a background task, in an MCP App | |

## How a request runs

A report takes several minutes and a network up to a few hours, longer than an MCP client waits
for one tool call (the Unique MCP Hub stops waiting after 30 seconds). So every request is a job:

1. The tool asks the space in a new chat and waits up to `JOBS_WAIT_SECONDS`. If the space has
   not answered by then, the call returns `status: running` and a `job_id`.
2. The client calls `get_job` with the `job_id`, and each call waits again, until it returns
   `status: done` with the result: `report` for `research_person`, `network` for the other three.

A client that supports MCP tasks (the `io.modelcontextprotocol/tasks` extension, protocol 2026-07-28
or later) needs none of that. The four tools are declared `task=optional`, so such a client gets
a task handle straight away, polls `tasks/get` itself and receives the finished result, and can
cancel the task, which cancels the job and deletes its chat. Any other client keeps the rounds
above. The tasks run on `fastmcp-tasks` with its in-memory backend, so they live in the pod and a
restart loses them, while a `job_id` outlives it. A finished task's result is kept for the
longest `*_MAX_RUN_SECONDS` plus an hour, rather than the engine's 15 minutes.

While a job runs, it says how far it has got after each poll of its chat, such as "Researching the
network: 12 steps, 8 min so far.", counting the space's process segments (its searches and other
steps) in the whole chat and never quoting them. A task's `tasks/get` returns it as the
`statusMessage`, a call that sends a `progressToken` gets it in `notifications/progress` while it
waits, with the seconds the call has waited as the progress, and a running `get_job` result carries
it in `progress`. Passing it on is best effort: a failed report is logged and the job goes on.

A client that shows MCP Apps also gets a progress view, `mcp/apps/progress.html`. It is linked to
the four research tools and to `show_progress`. A host may open no view for a call it runs as a
background task, as Claude's desktop app did not when we tried it, so the tools tell the model to
call `show_progress` as soon as the call comes back as a task, before its result, with that tool's
name and the same arguments: an ordinary call, whose view opens at once. The view shows a timer at
once, and every 2 seconds calls `show_progress` with the tool and arguments to ask where the job
stands, since a task's result only comes at its end. The server keeps each job's latest progress on
a board in memory (`mcp/progress.py`), under a hash of what the job is about (the kind of request
and the person, or the client and lead), so it holds no names, for a day, with how long the job has
run. A tool marks its job as starting before the job opens its chat, and the view ignores a finished
entry until it has seen the job running or has its own result, so it never shows the end of an
earlier job for the same person. A view opened by `show_progress` never gets the research's result,
so it also takes the end of a job that started at most two minutes before it opened, which may have
ended before its first look, and counts its timer from the job's start. An error from
`show_progress` itself leaves the view polling. A failure is kept as "The research stopped.", since
its reason may quote the space, and a view opened by the research call shows the reason from its own
result. Two calls about the same person at once share one entry, so each view shows the latest of
the two, and when one of them is cancelled or fails, the other view shows "The research stopped."
until its own result, if it is a task, corrects it. Any caller of the server can ask `show_progress`
about a person, and learn whether and how long ago a job about them ran, which is fine while one
company is its only caller. A host that does not pass the view's tool calls on leaves it showing
only the timer.

Each job runs in a new chat of its space, visible to the run user (`visible: true`), titled without the
person's name, and without the run user's memory, which it neither reads nor updates. The chat is
deleted when the job ends, when it fails, and when its task is cancelled; a failed delete is
tried once more. The answer is in once the space has written a complete answer: an answer split into
segments is done when its last answer segment is complete and no segment after it is still open,
so an interim answer between searches is never returned. A turn that pauses at an approval or a
search step with no answer segment keeps the job running until an answer arrives or its space's
`*_MAX_RUN_SECONDS` runs out. Unique's API only marks a deleted chat and its messages as
deleted. They are removed for good by the company's data-retention job, so set its retention to
match what you promise about keeping data.

### The network answer

The network space runs the `remy-referral-network-research` skill. The MCP sends it the request
as the skill reads it, one JSON object on the line after the one that names the skill
(`{"request": "research_network", "first_name": …, "last_name": …, "location": …}` or
`"client": "cw-…"`, then `coverage`, `leads`, `minutes`, `lead` and `focus` when the request
has them), and the skill ends every answer with one ```` ```json ```` block of its
`network-answer` shape. `tests/skill_schemas/` holds a copy of the skill's `network-request` and
`network-answer` schemas, and the tests check every request the MCP sends and every answer they
fake against them; copy them again when the skill changes. The MCP reads the last such block. An answer without one gets a follow-up
in the same chat, at most twice, asking the space to finish with the block; after that the job
fails. An answer whose last block is of another shape fails
the job at once: the space answered without the skill, most often because the skill is not
installed in it, and asking again gets the same answer. A block whose status is `failed` fails
the job with the space's reason.

A finished network's block only counts the people: its leads and its narrative are in the result
file the block names, `network-result.json` in the run user's knowledge base. The MCP reads it
through `GET /content/{id}/file`. The space names the file and the run user may read the files of
other clients, so the file is used only when its `client_id` is the one the answer's block names,
and that must be the `cw-…` id the request gave, if it gave one; an answer about another client
fails the job. When the file cannot be read or is about another client, it logs a warning and
returns the block with the answer's own text as the narrative, no leads and `leads_missing: true`,
and tells the client to read the leads with `get_network`. A `map_id` seals that client id too, so
`show_network` reads the file again only while it is still about that client. A lead's sources are returned as the space gave them.

A name that fits several people returns `status: needs_choice` with the candidates; the client
asks the user which one is meant and repeats the request with that candidate's `nc-…` id,
`{"type": "id", "client_id": "nc-…"}`. Later requests about the same person use the `cw-…` id
the result gives. `research_network` and `get_network` name the person in one `person` field,
either `{"type": "name", "first_name": …, "last_name": …, "location": …}` or that id.

### The network map

A network whose result file the MCP read and found people in comes with a `map_id`, and
`next_step` tells the model to call `show_network` with it and never to draw the network itself.
`show_network` reads the result file again and returns the client and the leads as structured
output, with one line of text for the model, which already has the leads. Its
`_meta.ui.resourceUri` names the MCP App `ui://referrals/network.html` (`mcp/apps/network.html`),
which the host renders in a sandboxed iframe. Every client gets the `map_id`, whatever
extensions it declares: Claude renders MCP Apps without declaring `io.modelcontextprotocol/ui`,
and with the `map_id` withheld it drew the network itself. A client that does not render MCP Apps
shows the text alone.

The app is Remy's relationship graph (`RelationshipGraph` in the monorepo's html-apps, under
`remy/pages/client/`) ported to plain JS, loading nothing from outside: the same layout, name
placement, filters, list, detail panel, wording and colours, so a network looks the same here as
on a client's page in Remy. The client sits in the centre, the leads on three rings (top,
qualified, potential, by band) and in a slice per network, nearer the centre the better their
score; an amber circle marks recent money, a dashed one an unknown location, grey someone in
banking, and the disqualified and the people outside coverage are listed but not drawn. Pointing
at a person lights them in both the graph and the list, a network's name filters to it, and
opening a person shows why they rank, their checks and their sources. "Research further", in
place of Remy's "Open profile", sends the chat a message naming the lead's and the client's ids,
on which the model calls `research_lead`. Keep the port in step with Remy's component when it
changes.

A `map_id` is sealed as a job id is, under the same key and for a day, so a caller cannot point
`show_network` at any other file. A job id is not a map id, nor the other way round.

### Job ids

The server keeps nothing about a job. A `job_id` is the job's state, sealed with Fernet: the
request, the chat it runs in, when it started and whether it was restarted. A caller can neither read the person's name in
it nor make one up for another chat. Each `get_job` opens the id and reads the chat, so any pod,
or the same pod after a restart, carries on with the job.

- The key is derived from `MCP_AUTH_TOKEN_SIGNING_KEY` under a label of its own, so no new secret
  is needed. A new signing key ends every job id, as it ends every token: the client makes the
  request again. With `MCP_AUTH_MODE=none` each process draws a key of its own.
- An id is refused a day after it was last returned, as is one this server did not seal.
- The chat is deleted once the job has its result or fails. `get_job` with the id of a job whose
  chat is gone, because the job already ended or the chat was cleared, makes the request again
  and says so with `restarted: true` from then on. A network request is read back with
  `get_network` rather than researched again. A finished network's job id asks for the `cw-…`
  id the space resolved rather than the name, so a restart cannot land on another person of
  that name, and an answer about another client fails the job. When nothing is on file, that runs the research
  with the defaults, without the first request's `coverage`, `leads` and `minutes`. A report and
  a lead's research run again. Calls of one process that poll a job at the same time share
  what becomes of it: its result, its failure or its new chat.
- A job fails when it runs longer than its space's `*_MAX_RUN_SECONDS` without an answer, when
  Unique refuses to read its chat or to take a follow-up, and when unique-api answers in a shape
  the client cannot read. A request that fails while unique-api restarts or is busy (a
  timeout, 429 or 5xx) or the connection fails leaves the run alone; the job is read again
  next time.
- A call cancelled while it waits deletes the chat it opened, whose id nobody has yet. A client
  that stops polling leaves its chat behind until the company's data-retention job removes it.
- Locally, `JOBS_KEEP_CHATS` keeps every chat instead; see [Run it locally](#run-it-locally).

The chart still runs one replica, since MCP tasks live in the pod: its schema caps
`replicaCount` at 1, `autoscaling` and `keda` must stay off, and `strategy` is `Recreate`.

Each call that starts a job marks its span with `job.kind` and `job.chat_id`, and the job's log
lines carry `chat_id`.

Logs and spans never carry the person's name, the location, the prompt or the answer: only chat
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
- `MCP_AUTH_TOKEN_SIGNING_KEY`: signs the tokens, and a key derived from it seals the job ids.
  Only this server uses it; the caller never sees it. A new value ends every token and every job
  id, so it stays the same between rotations.

The Terraform module `deploy/terraform/azure/referrals-mcp-secrets` creates the signing key in Key
Vault and a placeholder, `manual-referrals-mcp-client-secret`, for the client secret. A person sets
the client secret once, with the same value the caller enters in its MCP client; Terraform never
touches it afterwards. Turn either off with `create_client_secret` or `create_token_signing_key`
when the deployment provides it another way, such as the signing key from an External Secrets
generator. Raising the module's `rotation` renews the signing key, which ends every token. A new
client secret is set by hand in Key Vault and entered by the caller before it can connect again.
A secret the module does not generate is rotated wherever it comes from. The client id stays the
same. The server reads both when it starts, so a rotation only takes effect once the pod restarts
with both new values; until then the old secret and tokens still work. Restart it after the new
values are synced, and check that an old token gets a 401.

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
  in `contexts/networks/requests.py`. It names `{request}`, where the request's JSON object
  goes, at least once.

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

`JOBS_KEEP_CHATS=true` leaves every space chat in Unique instead of deleting it, so you can open
it as the run user and read what the space did. A kept chat names the person researched, so the
server refuses to start with it unless it listens on loopback (`HOST`), and the chart has no
value for it. `MCP_BASE_URL` may still be a tunnel, so a client such as Claude can reach it.
A job id whose job is done reads its kept chat again rather than making the request again, and
cancelling a job's task leaves its run going in the kept chat. A chat whose question could not be
sent is still deleted, since it holds no run.

`uv run poe serve-mock` serves the same MCP, with the same `.env`, sign-in and tunnel, against a
fake unique-api (`scripts/serve_mock.py`). Its spaces take 12 research steps over 60 seconds, or
`--seconds <n> --steps <n>`, so a client sees the job's progress grow, then answer with a
made-up network of fictional people around whoever is asked about. Use it to try a client, the
tools' wording, the progress or the map without waiting for a real run. A last name of `Nobody`
answers `not_found`, and `Twins` `needs_choice`.

`uv run poe ci` runs every check CI runs.
