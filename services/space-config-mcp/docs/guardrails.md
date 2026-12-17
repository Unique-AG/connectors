# Guardrails

What stops a call, who stops it, and when the user is asked. Read the [README](../README.md) first for
what the server does. [`threat-model.md`](threat-model.md) says who these guardrails are for.

Three parties can stop a call, and this server is only one of them:

| Party | What it does |
|---|---|
| The Unique platform | An administrator approves each tool before it can run, and the user confirms any tool that is not marked read-only |
| This server | Takes the caller from the sign-in token, fixes the space, validates the arguments, asks the user before the changes that matter most, and takes a snapshot first |
| The Unique public API | Applies its own permission checks to the user the call is made as |

## What is blocked, and when

```mermaid
flowchart TD
    start(["The agent calls a tool"]) --> approved{"Tool approved by an admin?"}
    approved -- "no" --> b1["Blocked by the platform"]
    approved -- "yes" --> token{"Valid sign-in token?"}
    token -- "no" --> b2["Blocked: 401"]
    token -- "yes" --> who{"Caller from the token,<br/>space from the request<br/>and readable by that caller?"}
    who -- "no" --> b3["Blocked: cannot resolve caller or space"]
    who -- "yes" --> args{"Arguments valid?<br/>types, model IDs, module in the space,<br/>side panel file checks"}
    args -- "no" --> b4["Blocked: the error names the problem"]
    args -- "yes" --> asks{"Is it one of the nine<br/>tools that ask?"}
    asks -- "no" --> generic{"Read-only, or confirmed<br/>by the user in the Hub?"}
    generic -- "no" --> b1
    generic -- "yes" --> snap["Snapshot, if the store is configured"]
    asks -- "yes" --> skip{"Did the Hub say nobody<br/>has to confirm?"}
    skip -- "yes" --> snap
    skip -- "no" --> can{"Can the client ask?"}
    can -- "no" --> b5["Blocked: nothing changed"]
    can -- "yes" --> answer{"Does the person confirm?"}
    answer -- "no" --> b5
    answer -- "yes" --> snap
    snap --> api{"Does the API allow<br/>this user to do it?"}
    api -- "no" --> b6["Blocked by the API"]
    api -- "yes" --> done(["Change applied"])

    classDef blocked fill:#fdecea,stroke:#b42318,color:#1f1f1f
    class b1,b2,b3,b4,b5,b6 blocked
```

Reads follow the same path without the asking and snapshot steps. Three details the diagram cannot show:

- **The caller is the user the token names.** The request metadata is never used for the user or the
  company, because the caller sets it. If it names someone else, the call still runs as the token's
  user and a warning is logged. The metadata supplies only the space, which is then checked to be
  readable for that user. A request with no token is refused whenever sign-in is configured. Only on
  loopback, with no sign-in, do the metadata and the `UNIQUE_AUTH_*` development identity stand in.
- **The snapshot never blocks.** If it cannot be saved, because the store failed or
  `SPACE_CONFIG_MCP_KB_SCOPE_ID` is unset, the write goes ahead without it.
- **The API has the last word.** Every call is made as the caller, so it applies that user's own rights.

## What each tool is checked for

Fifteen tools only read: `get_space`, `list_language_models`, `list_mcp_servers`,
`get_mcp_server_status`, `get_space_access`, `list_modules`, `get_module`, `get_conduct_config`,
`get_translator_config`, `get_magic_table_config`, `list_snapshots`, `get_snapshot`, `diff_snapshot`,
`export_space_config` and `get_side_panel`. They are marked read-only, so the platform does not ask the
user to confirm them.

The twelve that write:

| Tool | What it changes | Checked here before writing | Snapshot first | Asks the user | Undo |
|---|---|---|---|---|---|
| `update_space` | Name, instructions, model, alert, pinning, upload, `settings`, preset prompts, attached MCP servers | Model IDs exist for the company. `settings` may not hold `magicTableConfig`. Top-level `settings` keys are merged, not replaced | Yes | Always | `revert_space` |
| `update_conduct_config` | The Conduct agent: strategy, model, effort, tools, setup including system prompt overrides and code execution | Typed config. Model IDs exist. The Conduct module must be on the space | Yes | Always | `revert_space` |
| `update_translator_config` | Translator module | Typed config. Model IDs exist. The module must be on the space | Yes | No | `revert_space` |
| `update_magic_table_config` | Magic Table module and its space settings, in this space or a `target_space_id` | Typed config. Model IDs exist. `target_space_id` has the form `assistant_…` and the caller can read that space | Yes | No | `revert_space` |
| `update_module_config` | Any module's configuration | The module must be on the space. Nothing else: no schema, no model check | Yes | Always | `revert_space` |
| `add_space_access` | Grants users or groups access | None here | Yes, but it does not hold access | Always | Not by revert |
| `delete_space_access` | Revokes access entries | None here | Yes, but it does not hold access | Always | Not by revert |
| `set_side_panel` | The HTML page every user of the space sees beside the chat | The file exists, is HTML, is at most 7 MiB, and no `filePath` would override it | Yes | Always, unless nothing would change | `revert_space` |
| `snapshot_space` | Saves a snapshot to the knowledge base | The store must be configured to persist it | n/a | No | `delete_snapshots` |
| `revert_space` | Applies a snapshot's config to the space, including its MCP server bindings | Module configs of known types are validated, before anything is written. An MCP server or tool the company no longer has, a server restricted to other spaces, and a module the space no longer has are left out and named | Yes | Always | The snapshot it takes first |
| `import_space_config` | Applies a JSON config, matching modules by name, and attaching or switching the MCP servers it lists | The JSON is an object. Module configs of known types are validated, and a malformed module, prompt or MCP binding refuses the whole import, all before anything is written. A server or tool the company does not have, a server restricted to other spaces, and a module the space has no match for, or two, are left out and named | Yes | Always | The snapshot it takes first |
| `delete_snapshots` | Deletes every snapshot of the space and its versions | None here | No | Always | None |

"Undo" is `revert_space` with the snapshot ID from `list_snapshots`, and only works if the snapshot was
saved. A revert writes back the space's metadata, `settings`, preset prompts, module configuration and the MCP
servers the snapshot lists. It does not restore access or scope rules, so those changes cannot be reverted,
and it does not detach an MCP server attached since.
`diff_snapshot` lists what differs from a snapshot and marks each difference a revert would leave.
Call `get_space_access` first if you may want to restore access.

## When the user is asked

Nine tools ask the user to confirm before they write, through the shared `mcp-elicitation` package and
Unique's confirmation protocol. They tell MCP Hub so in their definition, so the Hub drops its generic
approval and the person confirms once, on a question that says what changes.

| Tool | Asks when | The question says |
|---|---|---|
| `set_side_panel` | Always, unless the panel already shows the file, which writes nothing | The new file, the file it replaces, and that every user sees it |
| `add_space_access` | Always | Who gets which level |
| `delete_space_access` | Always | Who loses access, and that a revert cannot restore it |
| `update_space` | Always | Every field the call sets, with long text shortened |
| `update_conduct_config` | Always | Every field the call sets, with long text shortened |
| `update_module_config` | Always | The module and the keys written without a schema check |
| `revert_space` | Always | The snapshot's label and time, the MCP servers it sets, and that access is not restored |
| `import_space_config` | Always | The keys it applies, the modules it configures, the MCP servers it attaches or switches, and that access and scope rules are not imported |
| `delete_snapshots` | Always | How many versions go, and that it cannot be undone |

The tools that never ask are the reads, `snapshot_space`, and the typed Translator and Magic Table
updates, which are validated and can be reverted. The Hub's generic confirmation still covers those.
A tool that declares it asks must ask on every call that writes, which is why a rename or a turn limit
asks too: the Hub confirms those calls today anyway, so it adds no prompt.

```mermaid
flowchart TD
    call(["One of the nine tools is called"]) --> valid{"Arguments valid, and for set_side_panel<br/>the file can be shown?"}
    valid -- "no" --> err["Error: nobody is asked"]
    valid -- "yes" --> noop{"Would it change nothing?<br/>only set_side_panel can"}
    noop -- "yes" --> same["Return the current state. Nothing is written"]
    noop -- "no" --> skip{"Did the Hub send<br/>skip-confirmation?"}
    skip -- "yes" --> write["Snapshot, then write"]
    skip -- "no" --> can{"Can the client show a form?"}
    can -- "no" --> refused["Refused: nothing written, and the<br/>agent is told the client cannot ask"]
    can -- "yes" --> era{"Which protocol does<br/>the client speak?"}
    era -- "2025-11-25 or earlier" --> wait["Ask on the open call and wait<br/>for the answer timeout"]
    era -- "2026-07-28" --> back["Return the question. The client calls<br/>again with the answer, once, within 10 minutes"]
    wait --> ok{"Did the person pick<br/>the agree option?"}
    back --> ok
    ok -- "no, or no answer" --> declined["Not confirmed: nothing written,<br/>the agent is told not to retry"]
    ok -- "yes" --> write

    classDef blocked fill:#fdecea,stroke:#b42318,color:#1f1f1f
    class err,refused,declined blocked
```

| Client | What happens |
|---|---|
| MCP Hub today, on 2025-11-25 | The question goes on the open call and the tool waits for the answer, up to `ELICITATION_TIMEOUT_BEFORE_CANCEL_SECONDS` (default 120). No answer means not confirmed |
| A client on 2026-07-28 | The question comes back as a result and the client calls again with the answer. The answer works once, only for the same tool, arguments, user and question text, and for 10 minutes |
| A client that cannot show a form | Refused. Nothing changes, and the agent is told to say the client cannot ask |
| The Hub sends `skip-confirmation` | No question. The tool goes ahead |

Two things about this design:

- **The server has to be stateful.** A client on 2025-11-25 is asked mid-call, and the answer comes
  back as a separate request. A stateless server never learns the client can show a form, so it
  refuses every call. This was tested over HTTP: stateful works in both eras, stateless fails on
  2025-11-25.
- **Answers are kept in memory.** The record that makes a 2026-07-28 answer single-use lives in the
  process, so the chart's one replica works, and more than one needs the gateway to keep a session on
  one pod.

## What is not a security boundary

Some checks look like boundaries and are not. They make an agent's mistake less likely or less costly.

- **Acting on one space only.** It limits what an agent does by accident. What a user may change is
  decided by the API.
- **The `magicTableConfig` block in `update_space`.** It points an agent to the typed tool.
  `import_space_config` and `revert_space` write `settings` as a whole, so they can change it.
- **Typed validation.** It catches mistakes. Free-form fields, such as `settings`, `config_patch` and
  the import JSON, pass through to the API.
- **Asking the user.** It puts a person in front of a change the agent proposed. The answer comes from
  the client, so it cannot tell a person from a client that answers for them. `skip-confirmation` also
  comes from the client: any client can send it, so it is the Hub's setting to honour, not a check here.
- **Snapshots.** They are a way back, not a guard. They are best effort, and a revert does not restore access.
  They are stored in a knowledge base folder, so that folder's permissions decide who can read every
  space's configuration.

What a user may do is decided by the API, and
[`threat-model.md`](threat-model.md#5-where-the-security-boundary-is) says what that depends on.
