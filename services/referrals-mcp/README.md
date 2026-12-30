# Referrals MCP

Researches the referral network around a person in public web sources, for an MCP client that
cannot run web searches itself. It runs each request in a preconfigured Unique space,
`NETWORK_SPACE_ID`, which has web search and the `remy-referral-network-research` skill turned on,
and returns the space's answer as structured output. Only `search_web` runs without a space:

| Tool | What it does |
|---|---|
| `research_network` | Finds out who a person is, then researches and ranks the people around them as referral leads |
| `research_lead` | Researches one lead of a network further |
| `get_job` | Waits for a job either of the two started, and returns its result |
| `get_network_people` | The people of a finished network, best first and 40 at a time by default, without their sources |
| `get_lead_details` | One person of a finished network, with their sources |
| `get_research_records` | The research behind a finished network, unranked and unscored, for a program that judges it itself, such as Remy at a bank |
| `show_progress` | Shows the user a research's progress while it runs, in an MCP App |
| `show_network` | Shows the user a finished network as a map, in the same MCP App |
| `search_web` | Searches the web with the engine and crawler the caller chooses, when [turned on](#web-search) |

## How a request runs

A network takes from several minutes to a few hours, longer than an MCP client waits
for one tool call (the Unique MCP Hub stops waiting after 30 seconds). So every research is a job:

1. The tool asks the space in a new chat and waits up to `JOBS_WAIT_SECONDS`. If the space has
   not answered by then, the call returns `status: running` and a `job_id`.
2. The client calls `get_job` with the `job_id`, and each call waits again, until it returns
   `status: done` with the result in `network`.

A client that supports MCP tasks (the `io.modelcontextprotocol/tasks` extension, protocol 2026-07-28
or later) needs none of that. The two research tools are declared `task=optional`, so such a client gets
a task handle straight away, polls `tasks/get` itself and receives the finished result, and can
cancel the task, which cancels the job and deletes its chat. Any other client keeps the rounds
above. The tasks run on `fastmcp-tasks` with its in-memory backend, so they live in the pod and a
restart loses them, while a `job_id` outlives it. A finished task's result is kept for the
`NETWORK_MAX_RUN_SECONDS` plus an hour, rather than the engine's 15 minutes.

While a job runs, it says how far it has got after each poll of its chat, such as "Researching the
network: 12 steps, 8 min so far.", counting the space's process segments (its searches and other
steps) in the whole chat and never quoting them. A task's `tasks/get` returns it as the
`statusMessage`, a call that sends a `progressToken` gets it in `notifications/progress` while it
waits, with the seconds the call has waited as the progress, and a running `get_job` result carries
it in `progress`. Passing it on is best effort: a failed report is logged and the job goes on.

A client that shows MCP Apps also gets a progress card, in the view `mcp/apps/research.html`, which
`show_progress` and `show_network` name; the research tools name no view. A host may run a tool
whose `tools/list` entry names a view only as an ordinary call, never as a task, so a research tool
with a view would wait in one call and then fall back to `get_job` for hours. The tools instead tell
the model to call `show_progress` once, as soon as the research comes back as a task or with a
`job_id`, with that tool's name, the same arguments, and the task's id or the `job_id`: an ordinary
call, whose view opens at once. The view takes the host's colours and fonts (`hostContext.styles`;
the fonts come from the host's font domain, which its CSP lets in) and draws no border of its own.
It shows a timer at once, and every 2 seconds calls `show_progress` with what it was opened with to
ask where the job stands, since a task's result only comes at its end. The server keeps each job's
latest progress on a board in memory (`mcp/progress.py`), under a hash of the caller's grant and
an id the job goes by, so it holds no names, for as long as a job id can live, with how long the job
has run. A job goes by its progress id, which the server draws when the job starts, seals in every
`job_id` it gives the job and keeps when the job restarts, and, when it runs as a task, by the
task's id. So every card follows its own job, never another job about the same person, and two
researches of one person in one chat each show their own progress. The one exception is a job
restarted twice from the same `job_id`, whose two new runs share its card. `show_progress` refuses a call
that names neither id, a `job_id` it did not give, and a task id that is not one of the caller's
research tasks, which is on the board from the moment it starts, so a model that makes an id up
is told to pass the real one. A tool marks its job as starting before the
job opens its chat, and a task the limits refuse ends its card as stopped. A view opened by `show_progress` never gets the research's result, so it counts
its timer from the job's start. Once the job is done, the board holds its `network_id` too, and the
card ends with "If the network map isn't shown, show it here", a link that opens the map in place,
for when the model forgets `show_network`. `show_progress` refuses arguments the research tool would
refuse, so the model learns it passed the wrong ones. The view polls every 2 seconds, then every 10
after 5 minutes or after three polls in a row that did not reach the server, and never stops on
those. Until one gets through again, as for a card the host shows again in an old chat, it shows
neither spinner nor clock, and says the answer in the chat tells how the research went. A research is on the board from its start, so a view shows "No live progress here" as soon as
the server refuses its call or answers that the board does not know its id: an id that names no
research of the caller's, or a server that restarted since. A view that names no job shows it
without polling. A failure is kept as "The research stopped.", since its reason may quote the space. The
board keeps each sign-in's jobs apart: its keys start with the grant the caller's token carries, so
a token of another sign-in that passes a job's id reads "No live progress here", never whether or
when that job ran nor its `network_id`. A token renewed with its refresh token keeps its grant and
so its board. A host that does not pass the view's
tool calls on leaves the card's timer running, with a note that its steps cannot be read here.

Each job runs in a new chat of its space, hidden from the run user's chat list (`visible: false`;
unique-api still reads a hidden chat by its id), titled without the
person's name, and without the run user's memory, which it neither reads nor updates. The chat is
deleted when the job fails and when its task is cancelled; a failed delete is tried once more,
then left to the sweep. A finished job's chat keeps its answer until the job id expires (see
[Job ids](#job-ids)), so the chat, with the person's name in its question, stays in Unique until
then. The answer is in once the space has written a complete answer: an answer split into
segments is done when its last answer segment is complete and no segment after it is still open,
so an interim answer between searches is never returned. A turn that pauses at an approval or a
search step with no answer segment keeps the job running until an answer arrives or its space's
`NETWORK_MAX_RUN_SECONDS` runs out. Unique's API only marks a deleted chat and its messages as
deleted. The company's data-retention job redacts them later, and only when
`DATA_RETENTION_IN_DAYS` is set, so set it to match what you promise about keeping data. Unique
lists no user's hidden chats and deletes none on its own, so the MCP keeps a chat record of every
chat it opens until the chat is deleted.

### The network answer

The network space runs the `remy-referral-network-research` skill. The MCP sends it the request
as the skill reads it, one JSON object on the line after the one that names the skill
(`{"request": "research_network", "first_name": …, "last_name": …, "location": …}` or
`"client": "cw-…"`, then `leads`, `minutes` and `lead` when the request
has them), and the skill ends with a final message that is the JSON of its `network-answer` shape,
alone or as the last ```` ```json ```` block of a longer answer. `tests/skill_schemas/` holds a copy of the skill's `network-request` and
`network-answer` schemas, and the tests check every request the MCP sends and every answer they
fake against them; copy them again when the skill changes. The MCP reads that JSON. An answer without it gets a follow-up
in the same chat, at most twice, asking the space to finish with the block; after that the job
fails. An answer whose last block is of another shape fails
the job at once: the space answered without the skill, most often because the skill is not
installed in it, and asking again gets the same answer. A block whose status is `failed` fails
the job with "The research failed in its space. Try again later.", never the space's own reason,
which is the space's text and may name people or the sources it read.

A finished network's block is the final message: the client, the counts, the narrative, and its
best ranked leads without their sources (`serve-mock` gives 10, the skill about a dozen), with
`people_left_out` counting the ranked leads it had no room for. The tool returns that and nothing
more, so a network of a hundred people does not fill the model's context. Everyone, with their
sources, is in the result file the block names, `network-result.json` in the run user's knowledge
base. The answer must be about the `cw-…` id the request gave, if it gave one; an answer about
another client fails the job.

A network result that names its file comes with a `network_id`, which seals the file's
`content_id`, the client's `cw-…` id and the `generated_at` the answer gave. The space keeps one
file per person and pool user and draws it again under the same `content_id` when it researches
that person again, so a `network_id` opens the file only while its `generated_at` is the one sealed:
an earlier network's map and tools then say that a later research replaced it, never show the later
network as the earlier one. A lead's research draws its network's file again before it answers,
but its answer names no file, so when the lead's job ends it reads the file once and seals the
`generated_at` it finds, as long as that is no later than the answer, with five minutes' slack for
the space's clock, or without the answer's time the latest a run may end. The job's record in
Postgres keeps that `generated_at`, so reading the job again seals the same drawing, never one a
later research made within that slack. A file drawn later than that, or that cannot be read then,
gives the lead no `network_id`. A file whose `generated_at` is
missing or no ISO 8601 time is sealed without one and opens as it is; a time without an offset is
read as UTC. `get_network_people` and `get_lead_details` read the file
through `GET /content/{id}/file` with it: its people without sources, or one lead with them.
A network holds 10 to 300 people, at about 900 characters each, and a host may drop a tool result
over about 150,000, so `get_network_people` pages them in the file's order, best first: `limit`
people (40 by default, at most 100) from `offset`, with `total` and a `next_offset` while more
follow. It sends them once, as compact JSON text with no structured content, which the model and
the map both read: sent both ways, a page would be twice as long. `get_research_records` pages the
file's `records` the same way, 20 by default and at most 30: the space's runs as it wrote them,
in the format of the monorepo's `agents/remy/referrals/exchange.py`, which this server passes on
without reading. A file written before the space kept them has none, and the tool says so. The
space names the file and the run user may read the files of other clients, so the file is used
only while its `client_id` is the one the `network_id` seals; otherwise, or when it cannot be read,
they log a warning with the content id alone and fail. A lead's sources are returned as the space
gave them. A lead's research (`research_lead`) answers with the lead and its findings, and carries
the network's `network_id` on.

A name that fits several people returns `status: needs_choice` with the candidates; the client
asks the user which one is meant and repeats the request with that candidate's `nc-…` id,
`{"type": "id", "client_id": "nc-…"}`. Later requests about the same person use the `cw-…` id
the result gives. `research_network` names the person in one `person` field, either `{"type": "name", "first_name": …, "last_name": …, "location": …}` or that id.

### The network map

A network result with a `network_id` has a `next_step` that tells the model to answer the user
from it first, then, as the last step, to call `show_network` with the `network_id` (and the
lead's id after `research_lead`), and never to draw the network itself. So the map sits under the
model's answer. `show_network` checks the id and returns only it, with one line of text for the
model. Its `_meta.ui.resourceUri` names the MCP App `ui://referrals/research.html`
(`mcp/apps/research.html`), which the host renders in a sandboxed iframe. The view loads the
network's best 40 people itself, through `get_network_people`, since a map of 300 would be
unreadable, and its header then reads "Top 40 of 300 people" with the network's own counts. A
lead `show_network` names that ranks below them is read with `get_lead_details` and drawn too.
It loads a lead's sources through `get_lead_details` when
the user opens them, so neither passes through the model, and a large network stays under
a host's limit on a tool result (about 150,000 characters, over which an app gets no data). Every
client gets the `network_id`, whatever extensions it declares: a host may render MCP Apps without
declaring `io.modelcontextprotocol/ui`. A client that does not render MCP Apps shows the text
alone.

The app is Remy's relationship graph (`RelationshipGraph` in the monorepo's html-apps, under
`remy/pages/client/`) ported to plain JS, loading nothing from outside: the same layout, name
placement, filters, list, detail panel, wording and colours, so a network looks the same here as
on a client's page in Remy. The client sits in the centre, the leads on three rings (top,
qualified, potential, by band) and in a slice per network, nearer the centre the better their
score; an amber circle marks recent money, a dashed one an unknown location, grey someone in
banking, and the disqualified and those who fail the domicile check are listed but not drawn. Pointing
at a person lights them in both the graph and the list, a network's name filters to it, and
opening a person shows why they rank, their checks and their sources. "Research further", in
place of Remy's "Open profile", sends the chat a message naming the lead and its id,
with the `network_id`, on which the model calls `research_lead`; the panel then says it asked in
chat, and the button is not offered for a disqualified person. Keep the port in step with Remy's
component when it changes.

What the port adds for a chat: it takes its colours, fonts and light or dark scheme from the host's
`hostContext`, so it matches the host's chat in either theme. "Expand"
asks the host for full screen (`ui/request-display-mode`), where the map and the list sit side by
side. In a narrow chat the network names leave the graph and the filters wrap. A source shows
its title as a link, then its type, how the research used it and its date, eight at first, under a
line that the sources are public and to verify them before contacting anyone. A map or sources
that fail to load offer "Try again", and an expired `network_id` says to run the research
again.

A `network_id` is sealed as a job id is, under the same key, and expires as its job id does,
counted from when its research was first asked for, so a caller cannot point the tools at any other
file. A lead's research returns the network's `network_id` as it was, so it cannot renew one, while
the lead's own job id counts from when the lead was asked for. A job id is not a network id, nor
the other way round.

### Job ids

A `job_id` is the job's state, sealed with Fernet: the request, the chat it runs in, the pool user
it runs as, the key of the OAuth client it runs for, when it started, when its request was first
made, whether it was restarted, and the progress id it goes by. A `network_id` carries the pool user and the client key too.
The client key is an HMAC of the client id, so neither the id nor the key names the client, and
neither is logged. An id sealed for another client gets the same "not found" as an unknown one.
Postgres holds the leases and chat records below; the pod holds in memory only the progress
board, the MCP tasks and the runs its calls are waiting on. A caller can neither read the person's name in the id nor make one up for another chat.
Each `get_job` opens the id and reads the chat as its pool user, so the same pod after a restart
carries on with the job.

- The key is derived from `MCP_AUTH_TOKEN_SIGNING_KEY` under a label of its own, so no new secret
  is needed. A new signing key ends every job id, as it ends every token: the client makes the
  request again. With `MCP_AUTH_MODE=none` each process draws a key of its own.
- An id is refused once `JOBS_KEEP_RESULTS_BUSINESS_DAYS` (2 by default) business days after the
  day its request was first made have ended, however often it was returned since and through any
  restart, as is one this server did not seal. Business days run Monday to Friday in
  `JOBS_RESULTS_TIMEZONE` (`Europe/Zurich` by default), and holidays count as business days. The
  MCP does not know the caller's time zone, so the default keeps an answer 48 hours or more, which
  covers the caller's next business day wherever it is: a research started on a Friday can still
  be read on Monday.
  Each id's expiry is worked out from when its request was made with the settings of the pod
  that opens it, so a change to either setting applies to ids already given too. A shorter
  setting refuses an older id earlier, while its chat is deleted on the day set when it was
  opened. A longer one keeps an older id open past its chat's deletion, and the id then makes its
  request again. A job is not made again once its
  new id would expire before `NETWORK_MAX_RUN_SECONDS` more: the caller makes the request again.
- Unique runs each user's chats in one sandbox pod, so the MCP spreads its jobs over a pool of
  users, `UPSTREAM_USER_IDS`. A job leases the user with the fewest running jobs, so every user
  runs one before any runs two, and every Unique call of the job goes as that user.
- The space keeps what a run finds in its user's own files: the candidates a name fits (`nc-…`)
  and the people it researched (`cw-…`). Another user's run finds neither, and answers `failed`.
  So the MCP records, per OAuth client in Postgres, the user each id an answer gives came from,
  and a later job about that person leases that user alone: a request by id, a lead's research
  (the user its `network_id` seals) and a restart (its own user). An id no answer gave the client
  is refused, so a client never names another's person. A user taken out of the pool still runs
  the jobs bound to it, since only its files hold those people. An answer whose ids cannot be
  recorded keeps its job running, and the next poll records them; once the job's run time is up,
  it answers without them, and has the agent choose a candidate by name and place instead. A user
  runs at most `JOBS_MAX_JOBS_PER_USER` jobs (2 by default), so the server runs at most that many
  times the pool's users. Each OAuth client also runs at most its own `max_running_jobs` (10 by
  default), and one that signed itself up at most `CREDITS_SELF_REGISTERED_MAX_RUNNING_JOBS` (2 by
  default). A lease is reserved in one transaction, under a lock, and lives in Postgres, so it
  outlives a restart. Only leases count toward the caps: deleting a chat, reading a chat or a
  network's file takes none.
- A research past either cap is refused, not queued. The error says that a research takes 30
  minutes to 2 hours and when the oldest job counted by the full cap started, the client's, the
  server's or, for a job bound to one user, that user's, without naming the client or a pool
  user; the agent decides when to try again. A refused restart is not reported as a failure, and
  a later `get_job` tries again. Polling a running job with `get_job`, `show_progress` and the
  network tools is never refused.
- A lease holds a place while its run goes on, and a chat record keeps the chat the job opened
  until the MCP deletes it. Once the job reads the answer, or the sweep sees the run over, the
  lease ends, so the place is free for the next research, while the chat record keeps the chat
  and its answer until the job id expires. A job that fails or is cancelled has its chat deleted
  at once and is forgotten. While its chat could not be deleted, the job keeps its lease, since
  its run may still go on, and the chat is left to the sweep. At startup and every `JOBS_SWEEP_INTERVAL_SECONDS` (300
  by default), the MCP deletes, as its user, every recorded chat whose time has come; a chat not
  deleted stays on record for the next sweep. The sweep deletes chats one by one, never a user's
  every chat at once, which would stop the jobs still running.
- The same sweep reads, as its user, the chat of every job that holds its lease. Once the space
  has settled a final answer or stopped its turn, the lease ends. An answer the job still has to
  ask the space to finish keeps its lease. A job whose chat is gone is forgotten. A run still going
  after `NETWORK_MAX_RUN_SECONDS` is timed out: its lease ends and its chat is due for deletion
  in one step, and the sweep deletes the chat. A poll that reads the run's answer after that fails
  the job as out of time, from any process, while the chat is not yet deleted. Once it is, the
  job fails as out of time when next polled by the same process, and another process makes its
  request again. A run that ended after the last sweep keeps its answer.
- A lease ends at the first sweep after `NETWORK_MAX_RUN_SECONDS`, at most
  `JOBS_SWEEP_INTERVAL_SECONDS` later, so a pool user may run more than its share while a run
  past that time is not yet stopped. When the sweep cannot delete the chat of such a run, the
  lease ends anyway and the chat stays due, for each later sweep to try again, even after a
  restart. When one read of the chat fails, as while Unique is down, the run may have ended with
  an answer, so the lease ends and the chat stays until the job id expires: the run is not
  stopped, and goes on until it ends or the chat is deleted then. A call that reads the run's
  answer before the sweep times it out keeps that answer. The sweep logs a warning with the
  chat's id.
- A job reserves its lease, then opens and records its chat before it asks the question, so a
  server that stops in between leaves a lease with no chat, or an empty chat on record. The sweep
  forgets a lease with no chat 5 minutes after it was reserved, and deletes a chat that still
  holds no question 5 minutes after it was recorded. It waits longer when one call to unique-api
  may take longer with its retries (`UPSTREAM_TIMEOUT_SECONDS`, `UPSTREAM_RETRY_*`), so a chat
  still being opened or a question still being sent is never taken for abandoned. A job the sweep
  forgot while it opened its chat deletes that chat and fails without asking the question.
- `get_job` with the id of a finished job gives its answer again, as often as it is called and
  from any process, until the id expires. `get_job` with the id of a job whose chat is gone,
  because the chat was cleared, makes the request again
  and says so with `restarted: true` from then on. A network request is read back from
  the file on record rather than researched again. A finished network's job id asks for the `cw-…`
  id the space resolved rather than the name, so a restart cannot land on another person of
  that name, and an answer about another client fails the job. When nothing is on file, that runs the research
  with the defaults, without the first request's `leads` and `minutes`. A lead's
  research runs again. Calls of one process that poll a job at the same time share
  what becomes of it: its result, its failure or its new chat.
- A job fails when it runs longer than `NETWORK_MAX_RUN_SECONDS` without an answer, when
  Unique refuses to read its chat or to take a follow-up, and when unique-api answers in a shape
  the client cannot read. A request that fails while unique-api restarts or is busy (a
  timeout, 429 or 5xx) or the connection fails leaves the run alone; the job is read again
  next time.
- A call cancelled while it waits deletes the chat it opened, whose id nobody has yet. A client
  that stops polling leaves its chat behind until the sweep deletes it.
- Locally, `JOBS_KEEP_CHATS` keeps every chat instead; see [Run it locally](#run-it-locally).

The chart still runs one replica, since MCP tasks live in the pod: its schema caps
`replicaCount` at 1, `autoscaling` and `keda` must stay off, and `strategy` is `Recreate`. The
tasks run as many at once as the pool runs jobs, its users times `JOBS_MAX_JOBS_PER_USER`, and 4
more, so a research task over the cap starts and is refused at once instead of waiting unseen in
the queue.

Each call that starts a job marks its span with `job.kind` and `job.chat_id`, and the job's log
lines carry `chat_id`.

Logs and spans never carry the person's name, the location, the prompt or the answer: only chat
ids, kinds, ages and the names of the arguments. An error from Unique is logged without its
message, which quotes the start of its body, and the body may echo the request. Neither is a
failed space answer's message, which may quote the space.

## Web search

With `WEB_SEARCH_ENABLED=true` the MCP offers `search_web`, which runs Unique's own web search
(`POST /web-search-api/search`) and returns the pages found, in one call rather than as a job. It is
off by default, since the company's Unique deployment pays for each search.

| Argument | What it chooses |
|---|---|
| `query` | What to search for, up to 300 characters |
| `engine` | `google`, `brave`, `perplexity`, `firecrawl`, `aws`, `bing`, `vertexai` or `custom_api`, the endpoint the deployment has set up |
| `crawler` | `basic`, `firecrawl`, `jina` or `tavily`, which reads the pages found. Choosing one turns `include_content` on |
| `include_content` | Whether to return the pages' text too |
| `max_results` | 1 to 20 pages, 10 by default |

Left out, the engine and the crawler are the Unique deployment's defaults. It only accepts those it
has turned on (`ACTIVE_SEARCH_ENGINES` and `ACTIVE_INHOUSE_CRAWLERS` of assistants-core), and the
refusal of another says so. The MCP cannot list them. The crawler only runs for an engine that
does not return the pages' text itself.

- A caller chooses an engine and a crawler by name only. Their full configs also take an endpoint,
  headers and a proxy to call, which would let a caller send requests from inside Unique, so
  `refresh-spec` cuts them out of the client.
- A search runs as the pool's first user, takes no lease and opens no chat, so a space's web search
  settings do not apply to it. Unique still records it in its audit log.
- One client runs at most `WEB_SEARCH_MAX_RUNNING_PER_CLIENT` searches at once on a server, 5 by
  default; one more is refused. The caps on running researches do not count them.
- A page's text is cut at 10,000 characters, or less when many pages share the 100,000 a result may
  hold, and `content_cut` says so.
- Each attempt of a search has `UPSTREAM_TIMEOUT_SECONDS` to answer, and `UPSTREAM_RETRY_*` may add
  more attempts, while the Unique MCP Hub stops waiting after 30 seconds. So reading many slow pages
  may fail: ask for fewer then. A search that ends after the caller stopped waiting keeps its cost,
  and its pages cannot be fetched later, as a job's result can.
- The query, the pages and Unique's error text are never logged. With [credits](#credits), a search
  costs 5 by default and a failed one nothing. A deployment that sets `CREDITS_TOOL_COSTS` itself has
  to price `search_web` there, with 0 to make it free, or the server does not start.

## How the MCP calls Unique

It calls unique-api at `UPSTREAM_API_URL` as the pool users `UPSTREAM_USER_IDS` of the company
`UPSTREAM_COMPANY_ID`, each job as the user it leased, in one of two ways:

- **Inside the cluster** (the chart's default): unique-api trusts these two headers, so no key is
  sent.
- **Through Unique's API gateway**, for an MCP outside the cluster: set `UPSTREAM_API_URL` to
  `https://<api host>/public/chat`, and `UPSTREAM_APP_ID` and `UPSTREAM_API_KEY` to an app key
  of the company. The gateway checks the key and the company before it passes the call on, so a
  key scoped to a user must belong to the pool's users. The key is only sent over https and is
  redacted from logs. It is created in Unique, not by Terraform, so it goes into Key Vault by
  hand. The gateway's route only takes the API version the spec names (`x-api-version`), so a
  spec refreshed to a new version needs the route to take it first.

The API refuses `x-service-id` on its space routes, so it is never sent. Each pool user needs USE
access to the space `NETWORK_SPACE_ID`, read access to the files the
network space writes, and the `chat.chat.basic` role; a group that holds them is easiest. Give
the users access to nothing else: whoever has a token for this MCP acts as them. The users are
created by hand. Clients that share a pool user share its sandbox pod and home folder.

It needs unique-api 2026.44.0 or later: earlier releases refuse the chat's `visible` field and the poll's
`excludeGptRequest`, so every job fails.

It calls API version `2026-03-01` through a client generated from
`src/referrals_mcp/upstream/openapi.yml`, unique-api's spec trimmed to the four space
operations a job uses, `GET /content/{id}/file`, which reads the network's result file, and
`POST /web-search-api/search`.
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

A caller is a company, not a person: every user of its MCP client shares one login. One
deployment serves several companies, each through an OAuth client of its own, which is
registered by hand on both sides, as an MCP client without dynamic client registration does it:

- `MCP_AUTH_CLIENTS`: a JSON list of the clients, `[{"id", "alias", "max_running_jobs"}]`, with
  no secret in it. `id` is what the caller enters in its MCP client, together with this MCP's URL
  and its secret. `alias` is a neutral name such as `client-01`, never a company's. The secret is
  `MCP_AUTH_CLIENT_SECRET__<ALIAS>`, the alias upper-cased with `-` as `_`, such as
  `MCP_AUTH_CLIENT_SECRET__CLIENT_01`, at least 32 characters. Ids and secrets may only
  use letters, digits and `.`, `_`, `~`, `-`, which Basic auth sends unchanged. The id is not a
  secret: it travels in the sign-in URL. `max_running_jobs` caps the client's running researches
  (10 by default). A token, a refresh token or a code of one client opens nothing for another.
- `MCP_AUTH_REDIRECT_URIS`: the callers' OAuth callback URLs, shared by every client. A code is
  only ever sent to one of them.
- `/token` takes the id and secret either way OAuth allows: by Basic auth, as the Unique MCP Hub
  sends them, with or without the id in the form, or in the form, as other clients do (RFC 6749,
  section 2.3.1). The MCP SDK reads the secret from the form, so a Basic request is rewritten into
  one. A request that sends the secret both ways, names two clients or repeats a parameter is
  refused (section 5.2).
- `MCP_AUTH_TOKEN_SIGNING_KEY`: signs the tokens, and a key derived from it seals the job ids.
  Only this server uses it; the caller never sees it. A new value ends every token and every job
  id, so it stays the same between rotations.

The Terraform module `deploy/terraform/azure/referrals-mcp-secrets` creates the signing key in Key
Vault and, for each alias in its `clients` list, a placeholder for that client's secret,
`manual-referrals-mcp-client-<alias>`, which the ExternalSecret maps to
`MCP_AUTH_CLIENT_SECRET__<ALIAS>`. A person sets each client secret once, with the same value the
caller enters in its MCP client; Terraform never touches it afterwards. Set it before the overlay
names the client, or the pod reads the placeholder and that client's sign-in breaks. Leave `clients`
empty or turn off `create_token_signing_key` when the deployment provides a secret another way, such
as the signing key from an External Secrets generator. Raising the module's `rotation` renews the
signing key, which ends every token. A new client secret is set by hand in Key Vault and entered by
the caller before it can connect again. A secret the module does not generate is rotated wherever it
comes from. The client id stays the same. The server reads both when it starts, so a rotation only
takes effect once the pod restarts with both new values; until then the old secret and tokens still
work. Restart it after the new values are synced, and check that an old token gets a 401.

Earlier versions of the module created one client secret, `manual-referrals-mcp-client-secret`,
which this version no longer manages. A deployment that bumps the module from such a version adds
a `removed` block beside its module block, so the apply drops that secret from the state but leaves
it in Key Vault, where a rolled-back server still finds it:

```hcl
removed {
  from = module.referrals_mcp.azurerm_key_vault_secret.client_secret
  lifecycle {
    destroy = false
  }
}
```

Delete the secret by hand once every client signs in with its
`manual-referrals-mcp-client-<alias>` secret. No client may take the alias `secret`, which names it.

`/authorize` shows no sign-in page: it sends a code straight to the registered callback. The code is
worth nothing without the client secret and the PKCE verifier at `/token`. The code is the sign-in's
details (client, callback, PKCE challenge, scopes) sealed with Fernet under a key derived from
`MCP_AUTH_TOKEN_SIGNING_KEY`, so the server stores nothing until it is exchanged, and a flood of
`/authorize` requests fills no store. A code lasts 60 seconds and is exchanged once: the server
keeps the grants of the codes it exchanged until the codes would have expired, in memory, so a code
exchanged just before a restart can be exchanged again by its client within those seconds. `/token`
refuses a body over 16 KiB with 413. Each sign-in draws a grant id, `g-…`, which is the subject of
its access tokens and carried in its refresh tokens, so a renewed token keeps it. The progress board
is kept per grant, the running-job cap per client. A token issued before sign-ins had grants is
refused, so such a caller signs in again. Access tokens (`MCP_AUTH_ACCESS_TOKEN_MINUTES`) and
refresh tokens (`MCP_AUTH_REFRESH_TOKEN_DAYS`) are signed JWTs, so they survive a restart. They
cannot be revoked one by one: raise the module's `rotation` to cut the caller off. Client
registration (`/register`) and revocation (`/revoke`) are not offered.

## Credits

With `CREDITS_ENABLED=true` each OAuth client pays for its calls with prepaid credits. It needs
`MCP_AUTH_MODE=client`, and is off by default.

**This is provisional.** An account is a client id and its secret, with no person behind it, to see
how credits feel. People may later register with an account of their own. What that replaces is
marked `PROVISIONAL` in `contexts/credits/credits.py` and `mcp/credits/routes.py`.

- **Spending.** `CREDITS_TOOL_COSTS` prices each tool. A middleware takes the cost before the call
  runs and refuses the call when too few credits are left. A call that ends in an error gives its
  credits back. A research that fails later, under the job id its call returned, does not, nor does
  one the client cancels. Each charge is recorded with its cost and closed when its call ends.
  One the database could not close is tried again every minute, and one no server closed, as after
  a restart, is given back an hour after the longest a research may run. Tools without a price stay usable at zero, so a client can still collect
  what it paid for. What a research used and what is left are in its result and
  in the progress card, and what is left is above the map and in `get_credits`. A refusal gives the
  model the line to end its answer with, link included.
- **Clients.** One in `MCP_AUTH_CLIENTS` starts with `CREDITS_STARTING_CREDITS`. Anyone can create
  another on `/credits`, which starts with `CREDITS_SIGN_UP_CREDITS`, 1,000,000 by default so that
  people can start without paying. Sign-up is open and unlimited, so set it to 0 to make them buy
  credits first, or `CREDITS_SELF_REGISTRATION=false` to close sign-up. Such a client runs at most
  `CREDITS_SELF_REGISTERED_MAX_RUNNING_JOBS` researches at once, 2 by default. Its callback has to be in `MCP_AUTH_REDIRECT_URIS` like every other's.
  Its secret is derived from its id, stored nowhere and shown once.
- **Topping up.** On `/credits` a client signs in with its id and secret and pays on Stripe's own
  page, so no card detail reaches this server. Credits are added once per payment, by whichever
  comes first: Stripe's webhook or the browser's return.
- **Automatic top-ups.** When the client ticks the box, Stripe keeps the card, and the same pack is
  bought again whenever the balance falls under the client's threshold, or a call needs more than is
  left. A refused card stops them until the client pays again; `CREDITS_MAX_RECHARGES_PER_DAY`
  caps them. One is bought before the call runs, so it stays, with its credits, when that call then
  fails. Removing the card deletes the customer at Stripe.

Who a client is stays unknown here. The database names an account by an HMAC of the client id under
`CREDITS_ACCOUNT_KEY` and holds a balance, the purchases and Stripe's opaque customer and card ids.
None of these is ever logged, and neither is a client id. Stripe is sent only a random id per
purchase, never the client id. Two limits remain: Stripe itself knows the cardholder, and whoever
has both the database and `CREDITS_ACCOUNT_KEY` can check whether a client id they already know has
an account, and so which Stripe customer is its own.

To set it up, with `STRIPE_MODE=test` first:

1. Create `CREDITS_ACCOUNT_KEY`, at least 32 random characters. Never change it.
2. Set `STRIPE_SECRET_KEY` to the Stripe account's key of the same mode. The server does not start
   with a key of the other one.
3. In Stripe, add the webhook endpoint `<MCP_BASE_URL>/stripe/webhook` for
   `payment_intent.succeeded`, `payment_intent.payment_failed` and `checkout.session.expired`, and
   set `STRIPE_WEBHOOK_SECRET` to its signing secret. Test and live mode each have their own.
4. Allow egress to `api.stripe.com`, and route `/credits` and `/stripe/webhook` to the server.

A refund or dispute made in Stripe takes no credits back, and no VAT is worked out. Use a database of
its own for test mode: a balance does not say which mode paid for it.

## Configuration

`.env.example` lists every variable. A commented-out line shows the default; a set line, such as
`MCP_AUTH_MODE=none`, is a value for running locally. The Helm chart maps every setting that is
not a secret from `mcpConfig` in its `values.yaml`, and its schema refuses to render until a
deployment sets:

- `mcpConfig.server.baseUrl`, the public https origin;
- `mcpConfig.unique.companyId`, `mcpConfig.unique.userIds` and `mcpConfig.network.spaceId`;
- `mcpConfig.auth.clients`, each `{id, alias, maxRunningJobs}`, and `mcpConfig.auth.redirectUris`,
  the callers' OAuth callback URLs;
- the Postgres connection under `postgresql.connection`, which the base chart injects as
  `DATABASE_URL`. The migration hook runs `alembic upgrade head` before each rollout.

The secrets `MCP_AUTH_CLIENT_SECRET__<ALIAS>` for each client, `MCP_AUTH_TOKEN_SIGNING_KEY` and,
through the gateway, `UPSTREAM_API_KEY`, and with [credits](#credits) `CREDITS_ACCOUNT_KEY`,
`STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET`, come through `extraEnvSecrets` or `envVars` with
`secretKeyRef`. Set
`internalServices.dependencies.uniqueApi.namespace` when unique-api runs in another namespace and the cluster has no internal-services registry, and
turn on `internalServices.dependencies.otelTraces` to
send traces to the cluster's collector.

### The prompt

The message the space is sent lives in the code, in `contexts/networks/requests.py`, and
`NETWORK_PROMPT` (`mcpConfig.network.prompt`) overrides it, to try a change without a release. It
names `{request}`, where the request's JSON object goes, at least once, and writes a literal brace
twice, `{{` or `}}`. Anything else in braces, including `{request.upper}` or `{request!r}`, stops
the server from starting, as does leaving `{request}` out. The chart passes a prompt on as it is, line breaks included, and never as a Helm
template. Remove the setting to go back to the built-in prompt, and move a change that works into
the code.

## Run it locally

```bash
cp .env.example .env   # then set UPSTREAM_COMPANY_ID, UPSTREAM_USER_IDS and NETWORK_SPACE_ID
uv sync
uv run alembic upgrade head   # makes the jobs table in DATABASE_URL
uv run referrals-mcp
```

With `MCP_AUTH_MODE=none` it serves `http://127.0.0.1:8000/mcp` without sign-in, and only on
loopback, as one caller held to the server's cap alone. `UPSTREAM_API_URL` points at unique-api of
a local Unique stack, and `DATABASE_URL` at a Postgres database of its own, such as one in the
stack's `local-postgres-1`.

`JOBS_KEEP_CHATS=true` leaves every space chat in Unique instead of deleting it, and opens it
visible, so you can find it in the run user's chats and read what the space did. A kept chat names the person researched, so the
server refuses to start with it unless it listens on loopback (`HOST`), and the chart has no
value for it. `MCP_BASE_URL` may still be a tunnel, so a remote client can reach it.
A job id whose job is done reads its kept chat again rather than making the request again, and
cancelling a job's task leaves its run going in the kept chat. A chat whose question could not be
sent is still deleted, since it holds no run.

`uv run poe serve-mock` serves the same MCP, with the same `.env`, sign-in and tunnel, against a
fake unique-api (`scripts/serve_mock.py`). Its space takes 12 research steps over 60 seconds, or
`--seconds <n> --steps <n>`, so a client sees the job's progress grow, then answers with a
made-up network of fictional people around whoever is asked about: its top 10 leads in the
answer, and all 19 people in a result file the tools and the map read. Use it to try a client, the
tools' wording, the progress or the map without waiting for a real run. A last name of `Nobody`
answers `not_found`, and `Twins` `needs_choice`.

To try [credits](#credits) without a Stripe account, `uv run poe fake-stripe` stands in for Stripe's
test mode (`scripts/fake_stripe.py`). In `.env` set `MCP_AUTH_MODE=client` with its settings,
`CREDITS_ENABLED=true`, a `CREDITS_ACCOUNT_KEY`, `STRIPE_SECRET_KEY=sk_test_fake`,
`STRIPE_WEBHOOK_SECRET=whsec_fake` and `STRIPE_API_URL=http://127.0.0.1:12111`, then run
`uv run poe serve-mock` beside it and open `http://127.0.0.1:8000/credits`. These cards work.
The fake is stricter than Stripe with the last: in Stripe's test mode, once saved, it also pays when
charged again:

| Card | Paying | Charged again automatically |
|---|---|---|
| 4242 4242 4242 4242 | pays | pays |
| 4000 0000 0000 0002 | declined | |
| 4000 0000 0000 0341 | pays | declined |
| 4000 0025 0000 3155 | pays | asks for the bank's approval, so refused |

With a real `sk_test_…` key, leave `STRIPE_API_URL` out and forward the webhook with
`stripe listen --forward-to 127.0.0.1:8000/stripe/webhook`, which prints the signing secret.

`uv run poe ci` runs every check CI runs.
