# Plan: referrals and name disambiguation in public-sources-mcp

Status: proposal, for review. It builds on PR #2242 (`public-sources-mcp/init`), which adds
`research_person`, the public-source due-diligence ("onboarding") tool. The HTML version for
sharing is [`referral-plan.html`](referral-plan.html).

A second, hypothetical plan, [`wealth-graph-plan.md`](wealth-graph-plan.md), belongs to the
wealth graph project. It puts a Swiss wealth graph behind Remy. Nothing here depends on it.

## Goal

1. **A new tool, `map_referrals`.** It takes the same inputs as `research_person` (first name,
   last name, location). It runs Remy's referral research on that person and returns two things:
   - a **referral graph**: the person in the middle, with their network around them;
   - a **ranked list** of people, each with the reason for its rank.
2. **Disambiguation for both tools.** A name often matches several people. The person using the
   client picks the one they mean before any research starts. The research then follows that
   person's network only.
3. **MCP UI.** A run takes minutes for a report and 20 to 50 minutes for referrals. The client
   shows an MCP App that lets the user pick a candidate, shows progress, and draws the graph and
   the list when the run is done. The same result also comes back as normal tool output, so the
   model has the list even in a client without MCP Apps.
4. **No retention.** A referral run happens once and leaves no trace of who was asked about:
   - the chat is deleted;
   - every artifact the run makes is deleted, or never written;
   - the server forgets the result as soon as it is delivered.
5. **Same sign-in as today.** The tool sits on the same server and uses the same OAuth client,
   run user and upstream as `research_person`.

## What we learned from the code

### public-sources-mcp (PR #2242)

- One tool, `research_person`, runs a fixed prompt in one space (`REPORTS_SPACE_ID`). It goes
  through four unique-api operations: create chat, create message, list messages, delete chat.
- **Background jobs:** each call waits about 20 s, then returns `running` and a `job_id`. The
  model keeps calling with the `job_id`.
- **Deletion:** the chat is deleted on success, on failure and on shutdown. unique-api only marks
  it deleted; the company's retention job removes it for good.
- **Prompt settings:** `disable_user_memory=True` and `auto_approve_elicitation=True`.
- **Identity check:** the prompt only *flags* homonyms ("keep them separate … flag the
  ambiguity"). It never lets the user choose.
- **Existing pieces we reuse:**
  - `packages/mcp-elicitation` asks a person to pick one option (`choose_one`). It works with
    MCP Hub today, through `elicitation/create` on the open call. When nobody picks, it returns
    `NeedsChoice` with the options to the model.
  - `services/exp-tiingo-mcp` already serves an MCP App: a `ui://` resource,
    `text/html;profile=mcp-app`, and `_meta.ui.resourceUri` on the tool.

### Remy referral agent (monorepo `agents/remy`, `origin/master`)

- **Skills:** the GPT-5.1 set in `agents/remy/referrals/skills/gpt-5.1/`. These are
  `referral-run`, which drives `referral-map/scripts/research.py`, plus the job skills
  `referral-deal`, `-school`, `-peers` and `-person`.
- **Space:** the `LION` mode in `agents/remy/_kernel/modes.py`, a "Remy Lion" space with web
  search.
- **How it is invoked:** a prompt in the space's chat:

  ```
  Use the referral-run skill.
  Client: <name>
  Domicile: <town/country>
  Nationality: <…>
  ```

- **Run order:** the career and places run as code, then deal, school, peers and every person
  run as child agents, 8 at once. After that come assessment and `publish`, which scores and
  ranks.
- **Data:** only public web sources (`unique-cli web-search`). There is no CRM and no email.
- **Run length:** 20 to 50 minutes. The turn stops roughly every 9 to 40 minutes and needs a
  "go on" message. `agents/remy/setup/lion_install.py` `research_client()` is the reference
  loop:
  - it sends "go on" while the answer lacks `"bands"`, at most 24 times;
  - it re-sends an unreadable answer at most 2 times.
- **Output:** the answer is one fenced JSON block, the **map** (`referral_map.py` `app_map`),
  capped at 7,800 characters, with the best 20 people:

  ```
  {name, generated, bands{rim,worth,askFirst}, slices[...],
   people[{id,name,kind,label,rank,x,y,place?,likely?,fresh?,banked?,unsure?,
           why?{wealth,warmth,trigger}, checked?, screen?[[check,status,text]]}],
   outside[{id,name,place?}], more?[names], refused?[{id,name,reason,company}]}
  ```

  `kind` is one of family, business, board, event, acquisition, alumni, club, philanthropy,
  professional, mention. The x/y values already lay the people out around the client.
- **No candidate choice today.** Remy keeps the client apart from namesakes on its own: a page
  counts only if it matches the name and one more key (town, company, role or nationality). The
  user is asked only when no client is named at all. That is the gap this plan fills.
- **What a run leaves behind today:**
  - the chat, with up to 24 "go on" turns;
  - `remy-artifacts/clients/<id>/leads.json`;
  - the saved run `referral-run.json`;
  - a "Prepared for you" card;
  - client-memory writes (`leads-research/`, `network.md`, the change log);
  - hidden chat files of job results;
  - sandbox folders `referral-tools/`, `referral-jobs/` and `referral-research.jsonl`.

  Most of these depend on a client id: run without one and without `--leads-folder`, they are
  not written. But the script **looks the client id up by name** in `clients.json`. A namesake
  in the client book would bring the writes back.

## Design

### One flow for both tools

```
call 1 ──► identify ──► 0 matches ─► done ("no one found")
                    ├─► 1 match  ─► run
                    └─► 2+ matches ─► needs_choice ──(user picks)──► run ──► done
```

Every tool call returns at once, or after up to `REPORTS_WAIT_SECONDS`, with a status:
`identifying`, `needs_choice`, `running` or `done`, plus the `job_id`. Polling stays as it is.

#### 1. Identify (new, shared)

The server sends a fixed **identify prompt** to a web-search space. By default this is
`REPORTS_SPACE_ID`, so it needs no Remy skill and no monorepo change. The prompt asks for
**strict JSON**: at most 5 candidates, each with:

- `ref`;
- `display_name`;
- `headline` (role · organisation);
- `town`, `country`;
- `distinguishing_facts` (one or two);
- `evidence` (1 to 3 URLs).

The server checks the JSON with a pydantic model and issues its own `ref` values (`c1`…`c5`).
The model never makes them up. The identify chat is deleted like every other chat.

*Alternative, kept open:* a `research.py identify` command in Remy that reuses `discover.py`'s
career search and its two-key matching. Worth it only if the prompt's candidates turn out weak.

#### 2. Choose

When there are two or more candidates, the job waits in `needs_choice` (no time limit on the
run, a `CHOICE_TTL_SECONDS` limit on the wait). The next tool call settles the choice in this
order:

1. **`candidate_ref` is passed.** It must be one of the job's refs. Then the run starts. The
   **MCP App** sends this when the user clicks a candidate card: its bridge calls `tools/call`
   with the same fields, the `job_id` and `candidate_ref`.
2. **Otherwise, elicitation.** The tool calls `elicitation.choose_one(ctx, "Which <name> do you
   mean?", options)`. Each label is `"<name> — <headline>, <town>"`. MCP Hub shows it today.
3. **Otherwise, a `NeedsChoice` result for the model.** It carries the candidates and a
   `next_step` text: "Ask the user which person they mean, then call again with
   `candidate_ref`". This works in every client.

A `ref` the model picks itself follows the `mcp-elicitation` rule: the tool confirms it when the
client can elicit, so the model cannot skip the person. Any other choice ends the job, and
nothing has run on any candidate.

#### 3. Run

The chosen candidate's facts become the **second key** of the research.

- **`research_person`:** the EDD prompt's `Known professional affiliations` and `Location`
  lines are filled from the candidate. The prompt gains a line: "The subject is the person
  described below; ignore namesakes." The rest of the tool is unchanged.
- **`map_referrals`:** the server sends the following to `REFERRALS_SPACE_ID`:

  ```
  Use the referral-run skill.
  Client: <display_name>
  Domicile: <town, country>
  Known as: <headline>            # new tell, see Remy changes
  No trace: yes                   # new tell, see Remy changes
  ```

  It drives the turn the way `research_client()` does. It sends "go on" while the answer has no
  `"bands"` (at most `REFERRALS_GO_ON_TIMES`, default 24). It re-sends an unreadable answer (at
  most 2 times). The whole run is bounded by `REFERRALS_MAX_RUN_SECONDS`, default 60 minutes.
  The existing settle rule, `_settled_answer`, still decides when a turn is over.

#### 4. Result

`map_referrals` returns a `ToolResult`:

- **`structured_content`** (`ReferralMap`):

  ```
  { subject: {display_name, headline, town},
    graph:   { center: "subject",
               nodes: [{id, name, kind, label, rank, band, x, y, place?}],
               outside: [{id, name, place?}] },
    ranked:  [{rank, name, relation, via?, band, why: {wealth, warmth, trigger},
               checks: [...], source_types: ["web" | "register"]}],
    markdown: "<the ranked list as Markdown>",
    next_step: "Offer to draft an introduction email to the top-ranked person; never send it.",
    generated }
  ```

- **Text content:** the same ranked list in Markdown, so the model and any client without MCP
  Apps have it. Each entry is "1. **Name**, relation, *why now*: wealth · warmth · trigger".
- **`_meta.ui.resourceUri`:** `ui://public-sources/app.html`, the App that draws the graph from
  `graph` and the list from `ranked`.

The tool description tells the model that the list is the answer: show it, keep it in the
conversation, and use it for follow-up questions. The server keeps no copy (see No retention).

**Suggested follow-up: an introduction email.** After the list, `next_step` tells the model to
offer *"Shall I draft an email to <top person> asking for an introduction to <subject>?"*. The
email is written by the MCP client, not by this server. If the user has an email connector, such
as `outlook-semantic-mcp`'s draft tool, it can be saved there as a draft. It is never sent
without the user. The App adds a "Draft intro email" button per person, which puts that request
into the chat through the MCP Apps `ui/message` request where the host supports it. `via` and
`source_types` are filled once Remy reads the wealth graph (plan 2). Until then `via` comes from
Remy's `label`, and every source is `web`.

### MCP App (`ui://public-sources/app.html`)

There is one self-contained HTML resource, built like `exp-tiingo-mcp/apps/returns.html` (plain
JS, JSON-RPC over `postMessage`, `ui/initialize`, `ui/notifications/tool-result`). It has four
views, chosen by the result's `status`:

| Status | View |
|---|---|
| `identifying` / `running` | Progress: phase, minutes running, "you can keep chatting" |
| `needs_choice` | Candidate cards: name, headline, town, distinguishing facts, evidence links. Click → `tools/call` with `candidate_ref` |
| `done` (`research_person`) | The report, rendered Markdown, with sources |
| `done` (`map_referrals`) | Graph (SVG: subject in the centre, people at the map's x/y, coloured by `kind`, sized by band) beside the ranked list. Clicking a node highlights its row |

The App keeps nothing: no `localStorage`, no network beyond the host bridge. Both tools declare
`_meta.ui.resourceUri`.

### No retention

The goal is to leave no record that a person was looked up, in any of the places below.

| Where | Today | With this plan |
|---|---|---|
| Unique chats (identify + run) | soft-deleted after the run | deleted after each phase, retried once (existing). **Plus:** hard delete or a short company retention for the run user (platform decision, see open questions) |
| User memory | not read or written (`disable_user_memory`) | unchanged |
| Remy `leads.json`, saved run, card, client memory | written when a client id is found by name | never written: the `No trace` mode never looks up the client book and has no leads folder |
| Remy hidden job files, sandbox folders | left behind | never uploaded; the sandbox folder is a temp dir removed in `finally` |
| Remy space services | the LION space has `user-client-memory` and `clients` | a dedicated **referral MCP space** with only `referrals`, so no memory tool is even offered |
| MCP server store | reports kept until evicted | a referral result is **dropped on first delivery**. Only its `job_id` is kept as a tombstone (no names) for `DELIVERED_TOMBSTONE_SECONDS`, so a repeated call gets "already delivered, nothing kept" instead of a silent 40-minute re-run |
| Logs and traces | never carry names, prompts or reports | unchanged, plus candidate facts and map content added to the deny list. A test asserts it |
| Caller identity | one company login (shared OAuth client) | unchanged. Nothing records which person asked |

`map_referrals` **never restarts on an unknown `job_id`**, unlike `research_person`. A lost run
is reported as lost; the model asks the user before starting over.

## Work packages

### A. connectors: public-sources-mcp

1. **Generic jobs engine.** Turn `ReportJobs` into a phase-aware `Jobs[T]`
   (`identifying → needs_choice → running → done/failed`). It keeps the existing store limits,
   eviction and tracing. Each tool supplies the work for its phases. `research_person` moves
   onto it with no change in behaviour, and the existing tests stay green.
2. **Identify context** (`contexts/identify/`): the prompt, the `Candidate` model, the JSON
   parse and checks, the ref issuing, and a run that reuses `run_report`'s chat lifecycle (move
   the chat create/ask/settle/delete into `contexts/space_chat.py` and keep it DRY).
3. **Disambiguation in `research_person`:** add the `candidate_ref` input, the `needs_choice`
   status and the elicitation wiring (`mcp-elicitation`, `MemoryStore`, one replica as today).
   Fill the EDD prompt from the chosen candidate.
4. **Referrals context** (`contexts/referrals/`):
   - the request builder;
   - the go-on/resend loop, a port of `research_client()`;
   - the map JSON parse into `ReferralMap`;
   - the ranked-list Markdown;
   - deliver-once plus tombstones.
5. **Tool** `mcp/tools/map_referrals.py`, with the same validation as `research_person`
   (`_NamePart`, `_JOB_ID`), plus `candidate_ref` (`^c[1-5]$`).
6. **MCP App:** `mcp/apps/app.html` and the `@resource` declaration, and `_meta.ui` on both
   tools.
7. **Settings and chart:**
   - `REFERRALS_SPACE_ID`
   - `REFERRALS_MAX_RUN_SECONDS`
   - `REFERRALS_GO_ON_TIMES`
   - `IDENTIFY_SPACE_ID` (defaults to `REPORTS_SPACE_ID`)
   - `CHOICE_TTL_SECONDS`
   - `DELIVERED_TOMBSTONE_SECONDS`
   - elicitation settings

   Each one goes under `mcpConfig` with values-schema entries. Raise `terminationGracePeriod`
   so a rollout can still delete the chats.
8. **Tests** (named in the present tense, "returns …", not "should …"):
   - identify parsing: valid output, junk, more than 5 candidates, missing URLs;
   - the choice order: ref, then elicitation, then `NeedsChoice`, plus a wrong ref;
   - a model-picked ref is confirmed;
   - the go-on loop and the resend limit;
   - the map parse with a real `app_map` fixture;
   - deliver-once and tombstones;
   - no restart on an unknown referral `job_id`;
   - a privacy log test extended to candidates and maps;
   - App resource served with the right MIME type and `_meta`;
   - `tool_surface.generated.json` updated.
9. **Docs:** update the README and AGENTS.md (two tools, the identify step, retention).

### B. monorepo: Remy

1. **`No trace` mode** for `referral-run` and `research.py run` (`--no-trace`):
   - it never calls `client_id_by_name` and takes no `--client-id` or `--leads-folder`;
   - it skips the memory hand-off and the card;
   - it forces child-process jobs, so no hidden chat files are written;
   - it runs in a temp folder that is removed at the end, on failure and on abort;
   - it never resumes a saved run.

   The skill reads `No trace: yes`.
2. **`Known as:` tell:** the chosen candidate's role and organisation become the second key in
   the two-key client match (`tasks.py` / `discover.py`), so namesakes are dropped earlier.
3. **Referral MCP space:** a mode beside `LION` that has only the `referrals` service (no
   `user-client-memory`, no `clients`), installed in the MCP's company. The MCP's run user gets
   USE access to it only.
4. **Tests** in `agents/remy/referrals/tests/gpt51`: a no-trace run writes nothing outside its
   temp folder, and `Known as` is used as a key.

### C. Platform

- **Delete for good:** either a hard-delete option on `SpaceController_deleteChat` for this run
  user, or a company retention setting of hours, not days, for the MCP's company. Decision
  needed.
- **unique-api:** check whether an LLM request log, analytics event or audit entry outlives the
  chat. Each one must either be dropped with the chat or carry no prompt text.

## Order

1. Decide the open questions below. This blocks C and the details of B1.
2. A1–A3 (engine, identify, disambiguation in `research_person`). These can ship on their own.
3. B1–B3 in parallel with A4–A5.
4. A6 (App), then A7–A9.
5. An end-to-end check on QA: one ambiguous name, one clear name, one name not found. Afterwards
   list the run user's chats, files and memory, and expect nothing left.

## Open questions

1. **Does the target client render MCP Apps?** The Unique chat in the monorepo shows no MCP Apps
   support today. Elicitation and the Markdown list cover clients without it, but the graph only
   shows in a client with Apps.
2. **Hub time-outs and elicitation:** the Hub stops waiting after 30 s. Does an open
   `elicitation/create` hold the call longer? If not, the job's `needs_choice` and the App's
   candidate cards are the main path, and elicitation is only a bonus.
3. **Polling for 20–50 minutes:** roughly 100+ model calls per referral run. Options:
   - a longer per-call wait, if the Hub allows it;
   - the App polling through the bridge while the model waits;
   - a "come back later" answer.
4. **Settled: the follow-up is an introduction email** (see Result). Still open: is a draft
   saved through an email connector acceptable under "no trace"? The draft lives in the user's
   own mailbox, outside the platform.
5. **Inputs:** Remy also uses `Nationality`. Should `map_referrals` take it as an optional field?
6. **Policy:** Remy's ranking uses the bank's `policy.json` (minimum wealth, booking countries,
   competitors). Which policy applies to the MCP's company?
7. **Hard delete vs. retention** (Platform, above), and whether "no trace" must also cover LLM
   provider logs.
