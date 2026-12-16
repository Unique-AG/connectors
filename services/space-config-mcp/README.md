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

27 tools in five groups. Fifteen only read.

| Group | Tools | Writes |
|---|---|---|
| Space | `get_space`, `update_space`, `list_language_models`, `list_mcp_servers`, `get_mcp_server_status` | `update_space` |
| Modules | `list_modules`, `get_module`, `get_conduct_config`, `get_translator_config`, `get_magic_table_config`, and the matching `update_*` tools | `update_conduct_config`, `update_translator_config`, `update_magic_table_config`, `update_module_config` |
| Access | `get_space_access`, `add_space_access`, `delete_space_access` | both |
| Snapshots | `snapshot_space`, `list_snapshots`, `get_snapshot`, `diff_snapshot`, `revert_space`, `delete_snapshots`, `export_space_config`, `import_space_config` | all but the four reads |
| Side panel | `get_side_panel`, `set_side_panel` | `set_side_panel` |

The server also serves a skill, `skill://unique-space-config-mcp/SKILL.md`, which teaches an agent the order
to call these in: read before writing, what the user is asked, how to preview and undo a change, and how to
show an app in the side panel. [`src/space_config_mcp/skills/`](src/space_config_mcp/skills/unique-space-config-mcp/SKILL.md)
holds it.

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
    P->>M: tools/call with the sign-in token and request metadata
    M->>M: check the token, resolve who is calling and which space
    M->>A: read what the question needs to say
    M-->>P: question: what changes, and for whom
    P-->>U: shows the question
    U-->>P: confirms, or keeps it as it is
    P->>M: the answer, on the open call or on a retry
    M->>K: save a snapshot of the current configuration
    M->>A: apply the change as the user
    A-->>M: allowed, or refused
    M-->>P: the result
```

The nine tools that ask say so in their definition (`unique.app/mcp-server/asks-confirmation`), so
MCP Hub drops its own generic approval and the person confirms once, on a question that says what
changes. When no person has to confirm a call, the Hub says so (`skip-confirmation`) and the tool goes
ahead. Every other tool that is not read-only is still confirmed by the Hub, which keeps a new tool
disabled until an administrator approves it. [`packages/mcp-elicitation`](../../packages/mcp-elicitation/README.md)
describes the protocol, and
[`unique-client.md`](../../agentic/skills/mcp-server-review/references/unique-client.md) the Hub's
behaviour.

## Safety nets, in the order a call meets them

1. **Sign-in.** Every request needs a valid Zitadel token. Without auth configured the server binds to
   loopback only and refuses to serve beyond it.
2. **Who and where.** The caller is the user and company the token names. The request metadata is
   never used for them, so a caller cannot choose to be someone else. The metadata supplies only the
   space, which is checked to exist and be readable for that user.
3. **Validation.** Tool arguments are typed. Model IDs are checked against the company's list. A module
   must belong to the space. A side panel file must exist, be HTML and be at most 7 MiB.
4. **Asking.** Nine tools ask the user first, through `mcp-elicitation`, on every protocol version
   a client may speak. A client that cannot ask is refused and nothing changes. See
   [when the user is asked](docs/guardrails.md#when-the-user-is-asked).
5. **Snapshot.** Every write but the snapshot tools takes a snapshot of the current configuration first,
   so `revert_space` can undo it. This needs `SPACE_CONFIG_MCP_KB_SCOPE_ID`. Without it the write goes
   ahead with no snapshot.
6. **The API.** The API applies its own permission checks to the user the call is made as.

[`docs/guardrails.md`](docs/guardrails.md) draws what each step blocks and lists the guards for every tool.

## Where we are

| Area | State |
|---|---|
| Tools | 27 built and covered by 208 tests |
| Caller identity | Taken from the sign-in token, never from the request metadata |
| Side panel | Built. Switching asks the user |
| Asking the user | Nine tools ask first, on both protocol eras, through the shared `mcp-elicitation` package |
| Deployment | The server is stateful, so a client on 2025-11-25 can be asked mid-call. The chart runs one replica. More than one needs the gateway to keep a session on one pod |
| Snapshots and revert | Built. A revert does not restore access or scope rules, and leaves an MCP server attached since as it is. `diff_snapshot` shows beforehand which differences it would leave |
| Skill | Served as `skill://unique-space-config-mcp/SKILL.md`, and installable with `npx skills add Unique-AG/connectors` |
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
| `ELICITATION_TIMEOUT_BEFORE_CANCEL_SECONDS` | How long a client on 2025-11-25 has to answer. Default 120 |
| `ELICITATION_REQUEST_STATE_KEYS` | Lets a 2026-07-28 answer be opened by any replica, but the record that makes it single-use is in memory, so keep one replica or one pod per session |

## Run it

The commands every Python MCP in this repo shares are in
[`packages/mcp-architecture/ARCHITECTURE.md`](../../packages/mcp-architecture/ARCHITECTURE.md#commands).

```bash
uv sync
uv run poe ci          # every check CI runs
cp .env.example .env   # then fill in the Unique credentials
uv run space-config-mcp
```
