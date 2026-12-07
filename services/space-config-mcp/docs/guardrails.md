# Guardrails

What stops a call, who stops it, and when the user is asked. Read the [README](../README.md) first for
what the server does. [`threat-model.md`](threat-model.md) says who these guardrails are for.

Three parties can stop a call, and this server is only one of them:

| Party | What it does |
|---|---|
| The Unique platform | An administrator approves each tool before it can run, and the user confirms any tool that is not marked read-only |
| This server | Checks the sign-in, fixes the space, validates the arguments, asks the user for a switch of the side panel, and takes a snapshot first |
| The Unique public API | Applies its own permission checks to the user the call is made as |

## What is blocked, and when

```mermaid
flowchart TD
    start(["The agent calls a tool"]) --> approved{"Tool approved by an admin,<br/>and confirmed by the user<br/>if it is not read-only?"}
    approved -- "no" --> b1["Blocked by the platform"]
    approved -- "yes" --> token{"Valid sign-in token?"}
    token -- "no" --> b2["Blocked: 401"]
    token -- "yes" --> who{"Caller and space<br/>resolved from the request?"}
    who -- "no" --> b3["Blocked: cannot resolve caller or space"]
    who -- "yes" --> args{"Arguments valid?<br/>types, model IDs, module in the space,<br/>side panel file checks"}
    args -- "no" --> b4["Blocked: the error names the problem"]
    args -- "yes" --> ask{"Does the tool ask first,<br/>and can the client be asked?"}
    ask -- "yes" --> answer{"User approves<br/>this exact request?"}
    answer -- "no" --> b5["Blocked: nothing changed"]
    answer -- "yes" --> snap["Snapshot, if the store is configured"]
    ask -- "no" --> snap
    snap --> api{"Does the API allow<br/>this user to do it?"}
    api -- "no" --> b6["Blocked by the API"]
    api -- "yes" --> done(["Change applied"])

    classDef blocked fill:#fdecea,stroke:#b42318,color:#1f1f1f
    class b1,b2,b3,b4,b5,b6 blocked
```

Reads follow the same path without the asking and snapshot steps. Two details the diagram cannot show:

- **The snapshot never blocks.** If it cannot be saved, because the store failed or
  `SPACE_CONFIG_MCP_KB_SCOPE_ID` is unset, the write goes ahead without it.
- **The space check depends on sign-in.** With sign-in configured, the server confirms the space exists
  and the caller can read it. Without sign-in, which only runs on loopback, it takes the space as given.

## What each tool is checked for

Fourteen tools only read: `get_space`, `list_language_models`, `list_mcp_servers`,
`get_mcp_server_status`, `get_space_access`, `list_modules`, `get_module`, `get_conduct_config`,
`get_translator_config`, `get_magic_table_config`, `list_snapshots`, `get_snapshot`,
`export_space_config` and `get_side_panel`. They are marked read-only, so the platform does not ask the
user to confirm them.

The twelve that write:

| Tool | What it changes | Checked here before writing | Snapshot first | Asks the user | Undo |
|---|---|---|---|---|---|
| `update_space` | Name, instructions, model, alert, pinning, upload, `settings`, preset prompts, attached MCP servers | Model IDs exist for the company. `settings` may not hold `magicTableConfig`. Top-level `settings` keys are merged, not replaced | Yes | No | `revert_space` |
| `update_conduct_config` | The Conduct agent: strategy, model, effort, tools, setup including system prompt overrides and code execution | Typed config. Model IDs exist. The Conduct module must be on the space | Yes | No | `revert_space` |
| `update_translator_config` | Translator module | Typed config. Model IDs exist. The module must be on the space | Yes | No | `revert_space` |
| `update_magic_table_config` | Magic Table module and its space settings, in this space or a `target_space_id` | Typed config. Model IDs exist. `target_space_id` has the form `assistant_…` and the caller can read that space | Yes | No | `revert_space` |
| `update_module_config` | Any module's configuration | The module must be on the space. Nothing else: no schema, no model check | Yes | No | `revert_space` |
| `add_space_access` | Grants users or groups access | None here | Yes, but it does not hold access | No | Not by revert |
| `delete_space_access` | Revokes access entries | None here | Yes, but it does not hold access | No | Not by revert |
| `set_side_panel` | The HTML page every user of the space sees beside the chat | The file exists, is HTML, is at most 7 MiB, and no `filePath` would override it | Yes | Yes, on a client that can be asked | `revert_space` |
| `snapshot_space` | Saves a snapshot to the knowledge base | The store must be configured to persist it | n/a | No | `delete_snapshots` |
| `revert_space` | Applies a snapshot's config to the space | Module configs of known types are validated | Yes | No | The snapshot it takes first |
| `import_space_config` | Applies a JSON config, matching modules by name | Module configs of known types are validated | Yes | No | The snapshot it takes first |
| `delete_snapshots` | Deletes every snapshot of the space and its versions | None here | No | No | None |

"Undo" is `revert_space` with the snapshot ID from `list_snapshots`, and only works if the snapshot was
saved. A snapshot holds the space's metadata and module configuration. It does not hold the access
list, so access changes cannot be reverted. Call `get_space_access` first if you may want to restore them.

## When the user is asked

This server asks in one place today: `set_side_panel`, because a switch changes what every user of the
space sees. Whether the question reaches the user depends on the client.

```mermaid
flowchart TD
    call(["set_side_panel called"]) --> valid{"File exists, is HTML, at most 7 MiB,<br/>and no filePath in the way?"}
    valid -- "no" --> err["Error: nobody is asked"]
    valid -- "yes" --> change{"Would the panel change?"}
    change -- "no, it already shows this file" --> write["Snapshot, then write"]
    change -- "yes" --> toggle{"ELICITATION_FOR_DATA_MODIFICATION<br/>enabled?"}
    toggle -- "no" --> write
    toggle -- "yes" --> proto{"Client on protocol<br/>2026-07-28 or later?"}
    proto -- "no" --> write
    proto -- "yes" --> got{"Has the user answered<br/>this call?"}
    got -- "not yet" --> ask["Return the question: new file, old file, who sees it.<br/>Nothing is written"]
    got -- "yes, for another request" --> err2["Error: nothing written"]
    got -- "yes, for this request" --> ok{"Did the user tick approve?"}
    ok -- "no" --> declined["Not approved: nothing written,<br/>the agent is told not to retry"]
    ok -- "yes" --> write

    classDef blocked fill:#fdecea,stroke:#b42318,color:#1f1f1f
    class err,err2,declined blocked
```

| Client | Asked by this server | What protects the user |
|---|---|---|
| Protocol `2026-07-28` or later, with elicitation | Yes | The question, and the platform's confirmation |
| Protocol `2026-07-28` or later, without elicitation | The call fails and nothing is written | Nothing changes |
| Older protocol, which includes the Unique platform's client today | No | The platform's confirmation only. It shows the tool name and the content ID, not the file names |
| Any client, with `ELICITATION_FOR_DATA_MODIFICATION=disabled` | No | Same as the row above |

The answer is bound to the exact request. It is sealed with the user, the space, the content ID and the
other arguments, so an approval cannot be reused for a different file. An older client cannot be asked
because that needs a stateful server, which would change the transport of every tool.

### Proposed, not built

These are the writes that widen what an agent can do or cannot be fully undone. They would ask on a
client that can be asked, as `set_side_panel` does. This is a proposal for discussion, not behaviour.

| Ask | Tools |
|---|---|
| Always | `add_space_access`, `delete_space_access`, `delete_snapshots`, `import_space_config` |
| When these fields are set | `update_conduct_config` with a system prompt override, AGENT.md instructions, code execution or a permission mode. `update_space` with `explanation` or `mcp_servers` |
| When the change is bulk or untyped | `revert_space`, `update_module_config` |

## What is not a security boundary

Some checks look like boundaries and are not. They make an agent's mistake less likely or less costly.

- **Acting on one space only.** It limits what an agent does by accident. What a user may change is
  decided by the API.
- **The `magicTableConfig` block in `update_space`.** It points an agent to the typed tool.
  `import_space_config` and `revert_space` write `settings` as a whole, so they can change it.
- **Typed validation.** It catches mistakes. Free-form fields, such as `settings`, `config_patch` and
  the import JSON, pass through to the API.
- **Asking the user.** It puts a person in front of a change the agent proposed. The answer comes from
  the client, so it cannot tell a person from a client that answers for them.
- **Snapshots.** They are a way back, not a guard. They are best effort and exclude the access list.
  They are stored in a knowledge base folder, so that folder's permissions decide who can read every
  space's configuration.

What a user may do is decided by the API, and
[`threat-model.md`](threat-model.md#5-where-the-security-boundary-is) says what that depends on.
