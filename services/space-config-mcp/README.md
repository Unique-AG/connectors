# Space Config MCP

An MCP server that lets an AI agent read and change the configuration of the Unique AI space it is
running in: the space's name and instructions, its model, its Conduct agent settings, who has access,
and the HTML page shown in the chat's side panel. An administrator can hand space management to an
agent instead of clicking through the admin portal.

Every change goes through the Unique public API as the user who asked, so the API decides what that
user may do. This server makes those changes reachable to an agent, adds guardrails against the agent
making a mistake, and keeps a way back. It is not the place that decides who may change a space.

| Read this | For |
|---|---|
| This page | What it is, how a call flows, what is built and what is open |
| [`docs/guardrails.md`](docs/guardrails.md) | What is blocked and when, when the user is asked, per-tool matrix |
| [`docs/threat-model.md`](docs/threat-model.md) | Who could misuse it, how, and what stops them |
| [`SPECIFICATION.md`](SPECIFICATION.md) | The product specification: every tool and its scenarios |

## What it can do

26 tools in five groups. Fourteen only read.

| Group | Tools | Writes |
|---|---|---|
| Space | `get_space`, `update_space`, `list_language_models`, `list_mcp_servers`, `get_mcp_server_status` | `update_space` |
| Modules | `list_modules`, `get_module`, `get_conduct_config`, `get_translator_config`, `get_magic_table_config`, and the matching `update_*` tools | `update_conduct_config`, `update_translator_config`, `update_magic_table_config`, `update_module_config` |
| Access | `get_space_access`, `add_space_access`, `delete_space_access` | both |
| Snapshots | `snapshot_space`, `list_snapshots`, `get_snapshot`, `revert_space`, `delete_snapshots`, `export_space_config`, `import_space_config` | all but the three reads |
| Side panel | `get_side_panel`, `set_side_panel` | `set_side_panel` |

An agent can only act on the space it runs in. The space comes from the request the platform sends,
not from a tool argument. The one exception is the Magic Table tools, which take an optional
`target_space_id` so a Conduct space can configure a Magic Table space that has no chat of its own.

## How a call flows

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant P as Unique platform (Chat or Conduct)
    participant M as space-config-mcp
    participant A as Unique public API
    participant K as Knowledge base

    U->>P: asks the agent to change the space
    Note over U,P: The platform asks the user to confirm any tool<br/>that is not marked read-only
    P->>M: tools/call with the sign-in token and request metadata
    M->>M: check the token, resolve who is calling and which space
    opt the tool asks first and the client is on protocol 2026-07-28 or later
        M-->>P: question: what changes, and for whom
        P-->>U: shows the question
        U-->>P: approves or declines
        P->>M: retries the call with the answer
    end
    M->>A: read the current space
    M->>K: save a snapshot of the current configuration
    M->>A: apply the change as the user
    A-->>M: allowed, or refused
    M-->>P: the result
```

The second step is the platform's own control, not this server's. The Unique client treats every tool
that is not marked `readOnlyHint` as one to confirm, and it keeps a new tool disabled until an
administrator approves it. The reference for that behaviour is
[`agentic/skills/mcp-server-review/references/unique-client.md`](../../agentic/skills/mcp-server-review/references/unique-client.md).

## Safety nets, in the order a call meets them

1. **Sign-in.** Every request needs a valid Zitadel token. Without auth configured the server binds to
   loopback only and refuses to serve beyond it.
2. **Who and where.** The caller is the user and company the token names. The request metadata is
   never used for them, so a caller cannot choose to be someone else. The metadata supplies only the
   space, which is checked to exist and be readable for that user.
3. **Validation.** Tool arguments are typed. Model IDs are checked against the company's list. A module
   must belong to the space. A side panel file must exist, be HTML and be at most 7 MiB.
4. **Asking.** The writes that widen what an agent may do, change who has access, or cannot be undone
   ask the user first, on a client that can be asked. See
   [when the user is asked](docs/guardrails.md#when-the-user-is-asked).
5. **Snapshot.** Every write but the snapshot tools takes a snapshot of the current configuration first,
   so `revert_space` can undo it. This needs `SPACE_CONFIG_MCP_KB_SCOPE_ID`. Without it the write goes
   ahead with no snapshot.
6. **The API.** The API applies its own permission checks to the user the call is made as.

[`docs/guardrails.md`](docs/guardrails.md) draws what each step blocks and lists the guards for every tool.

## Where we are

| Area | State |
|---|---|
| Tools | 26 built and covered by 168 tests |
| Caller identity | Taken from the sign-in token, never from the request metadata |
| Side panel | Built. Switching asks the user on a `2026-07-28` client |
| Asking the user | Nine tools ask first. Older clients, which include the Unique platform's today, are not asked and rely on the platform's confirmation |
| Snapshots and revert | Built. The access list is not part of a snapshot, so access changes cannot be reverted |
| Threat model | Written. Its open items are the work still to do: [`docs/threat-model.md`](docs/threat-model.md) |

## Configuration

Settings come from `packages/mcp-configs` where they are shared, and are listed in
[`.env.example`](.env.example). The ones that change how safe it is:

| Variable | Effect |
|---|---|
| `SPACE_CONFIG_MCP_UNIQUE_API_KEY`, `SPACE_CONFIG_MCP_UNIQUE_APP_ID` | The credentials every API call is made with. Treat the key as a company-wide secret |
| `SPACE_CONFIG_MCP_KB_SCOPE_ID` | The knowledge base folder snapshots are written to. Unset means no snapshots |
| `ZITADEL_*`, `UNIQUE_MCP_PUBLIC_BASE_URL` | Sign-in. Required to serve beyond loopback |
| `ALLOW_EPHEMERAL_OAUTH_STORAGE` | Dev and QA only. Also lets the `UNIQUE_AUTH_*` identity stand in for a request that has no token, and never for a signed-in one |
| `ELICITATION_FOR_DATA_MODIFICATION` | `disabled` stops the tools that change configuration or access from asking |
| `ELICITATION_FOR_DATA_REMOVAL` | `disabled` stops `delete_space_access` and `delete_snapshots` from asking |
| `ELICITATION_REQUEST_STATE_KEYS` | Must be shared by every replica, or an answer that reaches another replica fails |

## Run it

The commands every Python MCP in this repo shares are in
[`packages/mcp-architecture/ARCHITECTURE.md`](../../packages/mcp-architecture/ARCHITECTURE.md#commands).

```bash
uv sync
uv run poe ci          # every check CI runs
cp .env.example .env   # then fill in the Unique credentials
uv run space-config-mcp
```
