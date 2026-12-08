# Space Config MCP — Product Specification

> Start with the [README](README.md). What is blocked and when the user is asked:
> [`docs/guardrails.md`](docs/guardrails.md). Who could misuse it:
> [`docs/threat-model.md`](docs/threat-model.md).

## Purpose

Space Config MCP is an AI agent tool server (Model Context Protocol) that lets an AI agent
read and modify the configuration of the Unique AI space it is currently running in.

A *space* is a Unique AI workspace tied to a specific assistant setup — its model, behaviour,
access rules, and module configuration. This MCP exposes those controls as agent-callable tools
so that administrators can delegate space management to an AI agent rather than navigating the
admin portal manually.

---

## Scope boundary

**In scope — the calling space only.**
Every tool operates exclusively on the space the calling assistant belongs to. The space identity
is derived from the platform-injected request context (`unique.app/chat/assistant-id`), not from
any parameter the caller supplies. An agent cannot read or modify a different space.

**Exception — Magic Table cross-space reads.**
`get_magic_table_config` and `update_magic_table_config` accept an optional `target_space_id`
parameter. This lets a Conduct or command space configure a Magic Table space that has no chat
interface of its own. The parameter is validated: the target module must exist in the named space.

**Out of scope.**
- Creating or deleting spaces
- Arbitrary cross-space operations (beyond the Magic Table exception above)
- Company-level or platform-level configuration

---

## Permission model

| Category | What the tool can do | Requires |
|---|---|---|
| **Read** | Inspect space metadata, modules, access list, snapshots | Standard assistant access |
| **Write** | Change space name, description, model, settings | Admin access on the space |
| **Module write** | Change Conduct harness configuration | Admin access on the space |
| **Access management** | Grant or revoke user/group access | Admin access on the space |
| **Snapshot / history** | Capture, list, retrieve, revert, delete snapshots | Admin access on the space |
| **Side panel** | Read which HTML file the chat's side panel shows; point it at another | Standard access to read, admin access on the space to change |

The API applies these requirements to the user a call is made as, and it is more specific than the
table. Module tools need the company-admin role, space and access changes need a space-manager role with
Manage access on the space, and listing MCP servers needs an admin or manager role.
[`docs/threat-model.md`](docs/threat-model.md#5-where-the-security-boundary-is) lists them and what is
not yet verified.

**Approval.** A client on the `2026-07-28` protocol or later is asked to approve, before anything is
written, the changes that widen what the agent may do, change who has access, or cannot be undone:
`add_space_access`, `delete_space_access`, `update_module_config`, `revert_space`,
`import_space_config`, `delete_snapshots`, `set_side_panel` when the panel would change,
`update_space` when it sets `explanation` or `mcp_servers`, and `update_conduct_config` when it sets
`custom_instructions`, `system_prompt_override`, `agent_md_instructions`, `enable_code_execution`,
`enable_browser_control` or `claude_permission_mode`. The question says what changes and for whom. The
answer is bound to the tool, the user, the space and every argument. An older client is not asked, and
the Unique platform's own confirmation applies. [`docs/guardrails.md`](docs/guardrails.md) has the
table and the flow.

> **Safety guardrail — auto-snapshot before every write.**
> Every mutating tool (`update_space`, `update_conduct_config`, `update_module_config`,
> `add_space_access`, `delete_space_access`, `set_side_panel`) automatically captures the current space
> configuration as a snapshot before applying any change. The snapshot is stored in the
> knowledge base and can be used to revert if the change produces unintended effects.
> The write proceeds even when the snapshot storage fails (best-effort).

> **Known limitation — snapshots do not include access entries.**
> A snapshot captures space metadata and module configuration. It does **not** capture the
> access list (users and groups). `revert_space` therefore cannot restore access after an
> `add_space_access` or `delete_space_access` call. Use `get_space_access` to record
> the access list before making access changes if restoration might be needed.

> **Known limitation — concurrent updates.**
> Two concurrent calls to `update_magic_table_config` (or `update_module_config`) may each
> read the same current config and then write, with the first write lost. This is a
> last-write-wins race. Avoid issuing parallel writes to the same module.

---

## Tools

### Space

| Tool | Read / Write | Description |
|---|---|---|
| `get_space` | Read | Full space config: metadata, modules, scope rules, access |
| `update_space` | Write | Change name, description, alert, model, pinning, settings |

### Modules

| Tool | Read / Write | Description |
|---|---|---|
| `list_modules` | Read | All modules attached to the space |
| `get_module` | Read | A single module with its full configuration dict |
| `get_conduct_config` | Read | Typed view of the SwappableIntelligence (Conduct) harness config |
| `update_conduct_config` | Write | Patch Conduct harness settings (strategy, model, effort, setup) |
| `update_module_config` | Write | Generic patch for any module's configuration dict |

### Access

| Tool | Read / Write | Description |
|---|---|---|
| `get_space_access` | Read | Current access entries (users and groups) on the space |
| `add_space_access` | Write | Grant access to users or groups |
| `delete_space_access` | Write | Revoke access entries by ID |

### Side panel

| Tool | Read / Write | Description |
|---|---|---|
| `get_side_panel` | Read | The `sidePanel` setting, the knowledge-base file it points at (size, older versions) and anything that stops the panel from showing it |
| `set_side_panel` | Write | Point the panel at an uploaded knowledge-base HTML file by its content ID |

The panel is the HTML page the chat opens beside the conversation. The setting is
`settings.sidePanel`, `{enabled, contentId?, filePath?, fullscreen?}`, and is shared by every user of
the space. The chat shows the **latest version** of the file `contentId` names, so a re-upload of the
same file name to the same folder updates the panel without a tool call, and
`unique-cli restore-version` rolls it back. `set_side_panel` is only for switching to a different file.

`set_side_panel` checks that the file exists, is `text/html` and is at most 7 MiB, and refuses while a
`filePath` is set (the chat tries it before `contentId`) unless `clear_file_path` is true. The platform
replaces the whole `settings` object on a write, so the tool sends the existing settings back with only
the `sidePanel` block changed and keeps that block's other keys.

**Approval before the switch.** A switch changes what every user of the space sees, so a client on the
`2026-07-28` protocol or later is asked to approve it before anything is written. The question names
the new file and the one it replaces, and the answer is tied to that exact request: an answer given
for a different file, space or user is refused. The tool checks the file first, so the user is never
asked to approve a switch that would fail. Nothing is asked when the panel already shows the file.
A client on an older protocol is not asked, because that needs a stateful server; the Unique
platform's own confirmation, which it shows for every tool without `readOnlyHint`, applies there.
A declined question leaves the panel unchanged and reaches the agent as "not approved", not as an
error to retry. `ELICITATION_FOR_DATA_MODIFICATION=disabled` turns the question off, and
`ELICITATION_REQUEST_STATE_KEYS` must be shared by every replica, or an answer that reaches another
replica fails.

### Snapshots

| Tool | Read / Write | Description |
|---|---|---|
| `snapshot_space` | Write | Capture the current full config as a named snapshot |
| `list_snapshots` | Read | List all stored snapshots for the space, newest first |
| `get_snapshot` | Read | Retrieve the full config JSON for a specific snapshot |
| `revert_space` | Write | Apply a snapshot's config back to the live space |
| `delete_snapshots` | Write | Delete all snapshots for the space (irreversible) |
| `export_space_config` | Read | Return the current config as a JSON string (no KB write) |
| `import_space_config` | Write | Apply a JSON config string to the space |

---

## Gherkin flows

### 1 — Inspect the current configuration

```gherkin
Feature: Read space configuration

  Scenario: Agent reviews what the space is currently set to
    Given the agent is running inside a Unique AI space
    When the agent calls get_space
    Then the agent receives the full space object including name, model, modules, and access

  Scenario: Agent checks the Conduct harness settings
    Given the space uses the SwappableIntelligence (Conduct) module
    When the agent calls get_conduct_config
    Then the agent receives the module ID and a typed configuration
     And the configuration includes the active strategy, model, effort, and setup options
```

### 2 — Update space metadata

```gherkin
Feature: Update space metadata

  Scenario: Agent renames the space and updates its description
    Given the agent has admin access on the calling space
    When the agent calls update_space with a new name and explanation
    Then the platform records a pre-update snapshot of the current config
     And the space name and description are updated
     And the agent receives the updated space object

  Scenario: Agent changes the language model
    Given the space is currently using gpt-4o
    When the agent calls update_space with language_model="gpt-4.1"
    Then the platform records a pre-update snapshot
     And the space switches to gpt-4.1 for all new conversations
```

### 3 — Update the Conduct harness

```gherkin
Feature: Manage Conduct harness configuration

  Scenario: Agent increases the max agent turns
    Given the Conduct harness is configured with claude_code strategy
    When the agent calls update_conduct_config with max_turns=50
    Then the platform records a pre-update snapshot
     And claude.maxTurns is updated to 50 in the module configuration
     And all other configuration keys remain unchanged

  Scenario: Agent adds custom instructions to the system prompt
    Given the space has an existing system prompt setup
    When the agent calls update_conduct_config with custom_instructions="Always reply in German."
    Then a client on protocol 2026-07-28 or later is asked to approve the change first
     And once approved, or on a client that cannot be asked, the platform records a pre-update snapshot
     And setup.customInstructions is set to the new value
     And existing setup keys (e.g. enableCodeExecution) are preserved

  Scenario: The user declines a change that widens what the agent may do
    Given the client is on protocol 2026-07-28 or later
    When the agent calls update_conduct_config with enable_code_execution=true
     And the user declines the question
    Then nothing is written and no snapshot is taken
     And the agent is told the change was not approved, and not to retry
```

### 4 — Manage access

```gherkin
Feature: Manage space access

  Scenario: Agent grants USE access to a user
    Given the agent has admin access on the calling space
    When the agent calls add_space_access with entityId, entityType=USER, type=USE
    Then the platform records a pre-update snapshot of the current access state
     And the user is added to the space access list with USE permission

  Scenario: Agent revokes access
    Given the space has an access entry with a known ID
    When the agent calls delete_space_access with that access ID
    Then the platform records a pre-update snapshot
     And the entry is removed from the access list
```

### 5 — Snapshot and revert

```gherkin
Feature: Snapshot and rollback

  Scenario: Agent takes a manual checkpoint before making changes
    Given the agent is about to apply several configuration changes
    When the agent calls snapshot_space with label="before-migration"
    Then a full config snapshot is stored in the knowledge base
     And the agent receives the snapshot ID and label

  Scenario: Agent lists available snapshots
    When the agent calls list_snapshots
    Then the agent receives a list of snapshots sorted newest-first
     And each entry includes a snapshot_id, label, and captured_at timestamp

  Scenario: Agent reverts to a previous state
    Given the agent has a snapshot_id from list_snapshots
    When the agent calls revert_space with that snapshot_id
    Then the platform first captures a pre-revert snapshot of the current state
     And space metadata is restored from the chosen snapshot
     And all module configurations are restored from the chosen snapshot
     And the agent receives both the reverted-to ID and the safety snapshot ID

  Scenario: Agent cleans up snapshot history
    Given the space has accumulated many snapshots
    When the agent calls delete_snapshots
    Then all snapshot data is permanently removed from the knowledge base
```

### 6 — Export and import (config portability)

```gherkin
Feature: Export and import space configuration

  Scenario: Agent exports config for auditing or migration
    When the agent calls export_space_config
    Then the agent receives the full current space config as a JSON string
     And no data is written to the knowledge base

  Scenario: Agent imports a config from another space
    Given the agent has a valid config JSON string from another space
    When the agent calls import_space_config with that JSON
    Then the platform first captures a pre-import snapshot of the current state
     And space metadata and module configurations are applied from the JSON
     And the agent receives confirmation and the safety snapshot ID
```

### 7 — Show an application in the side panel

```gherkin
Feature: Side panel

  Scenario: Conduct builds an application and shows it beside the chat
    Given the agent has built an application and compiled it to a single HTML file
    When the agent uploads the HTML file and its source with unique-cli upload
     And the agent calls set_side_panel with the content ID unique-cli printed for the HTML file
    Then the platform records a pre-update snapshot
     And settings.sidePanel names that file, enabled, and every other setting is unchanged
     And the agent receives the file's name, size and older versions

  Scenario: The user is asked before a shared panel is switched
    Given the client is on the 2026-07-28 protocol or later
    When the agent calls set_side_panel with a valid content ID
    Then the call returns a question naming the new file and the file it replaces
     And nothing is written until the user approves
     And approving writes the switch, while declining leaves the panel unchanged

  Scenario: Agent updates the page that is already shown
    Given the side panel shows an uploaded file
    When the agent uploads the changed HTML file under the same name to the same folder
    Then the knowledge base keeps the previous bytes as an older version of the same content ID
     And the panel shows the new version without a call to set_side_panel

  Scenario: Agent cannot point the panel at something the chat cannot open
    When the agent calls set_side_panel with a PDF, a file over 7 MiB or an unknown content ID
    Then the call fails with the reason and neither a snapshot nor a write is made
```

---

## What this MCP does NOT do

| Action | Why it is excluded |
|---|---|
| Read or modify other spaces | Space ID is locked to the calling assistant; Magic Table cross-space is the sole exception |
| Restore access entries via revert | Snapshots capture config and modules, not the access list |
| Create or delete spaces | Out of scope; requires platform-level admin, not tool-level calls |
| Manage company-level settings | No company-scoped write tools |
| Delete individual snapshot versions | The KB API does not support per-version deletion; only full history deletion is exposed |
| Bypass the auto-snapshot | Every mutating tool always attempts a snapshot first |
| Upload or version side panel files | The agent uploads the HTML (and its source) with `unique-cli upload`, which versions every upload. This MCP only sets which file the panel shows |
| Keep several panel assets per user | The setting is one `contentId` for the whole space |

---

## Server info

| Property | Value |
|---|---|
| **MCP protocol revision** | `2025-06-18` (FastMCP 4.1.4) |
| **Transport** | Streamable HTTP (`https://`) |
| **Auth** | Zitadel OIDC — authorization code + PKCE S256, public client, dynamic client registration |
| **Tested client** | Unique AI platform (node-chat SDK `@modelcontextprotocol/sdk` 1.3x, up to `2025-11-25`) |
| **Tool count** | 26 |
| **Definition size** | ~40 KB |

### Security model

The caller is the user and company the sign-in token names: its `sub` and resource-owner claims, or
the identity provider's userinfo when the claims lack them. The request metadata is never used for
them, because the caller sets it. If it names someone else, the call runs as the token's user and a
warning is logged. A request with a token never falls back to the `UNIQUE_AUTH_*` development
identity, and a request with no token is refused when sign-in is configured.

The space is taken from `unique.app/chat/assistant-id`, which the Unique platform injects into the
request metadata. Before any tool proceeds, the server calls `get_space` as the token's user to verify
the space exists and is readable for that user, so a made-up ID reaches nothing.

Every API call is made with the app key as that user, and the API applies that user's own rights. An
app key can act for any user, so `SPACE_CONFIG_MCP_UNIQUE_API_KEY` is the most valuable secret this
server holds. [`docs/threat-model.md`](docs/threat-model.md) covers what that implies.

> **High-privilege operations.**
> `update_conduct_config` accepts `system_prompt_override` and `agent_md_instructions` — fields
> that fully replace the agent's system prompt or inject AGENT.md content. These are the
> highest-privilege operations this MCP exposes. The gate is the API's check of the token's user,
> plus the user's approval, which a client on protocol `2026-07-28` or later is asked for before any
> of these fields is written. If Unique adds per-action permission tiers in future, these fields are
> the first candidates for a MANAGE-level requirement.
>
> `update_module_config` is an untyped escape hatch that bypasses the validated paths of
> `update_conduct_config`, `update_translator_config`, and `update_magic_table_config`. Use it
> only for modules that have no dedicated tool. For the three modules above, prefer their typed
> tools to avoid unintentional overwrites of sensitive keys.

---

## Open questions / potential extensions

- **Ask handshake clients before the writes that ask**: only `2026-07-28` clients are asked today,
  so this server can stay stateless. A handshake client (the Unique platform's, up to `2025-11-25`)
  can only be asked mid-call on a stateful transport, which would change every tool's transport and
  need session affinity across replicas. Until the platform's client speaks `2026-07-28`, its own
  confirmation for tools without `readOnlyHint` is the check there, and it shows the tool's
  arguments rather than what they mean.
- **Granular snapshot deletion**: delete a single version rather than all history (depends on KB API support).
- **Diff view**: show what changed between two snapshots.
- **Scheduled snapshots**: capture config on a schedule without an agent trigger.
- **Read-only mode**: an optional flag that makes all write tools return a dry-run diff instead of applying changes.
- **Audit log**: expose a log of which tool called what, by which user, and when.
