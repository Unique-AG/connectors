# Threat model

Who could misuse this server, how, and what stops them. Written for a reviewer who decides whether to
deploy it, and for the person who fixes what is open. It follows the [README](../README.md) and
[`guardrails.md`](guardrails.md).

**Method.** The server's code and the code it calls were read, and the Unique API's authorization was
read in the monorepo at commit `300772d4b1`. Nothing was exploited against a running system. Each finding
says whether it was read in code (confirmed), inferred, or not found. Section 8 lists what was not found.

## 1. Summary

The design principle is sound: the server holds no permission logic of its own and makes every change
through the API as the user who asked, so the API decides what that user may do. Two things keep that from
being enough today.

1. **The API believes whoever names the user, and this server lets the caller name the user.** The API
   authenticates the calling app and trusts the `x-user-id` the app sends. This server takes that user id
   from the request metadata instead of from the verified sign-in token. Until it is bound to the token,
   the API's checks apply to a user the caller chose ([T1](#4-threat-register)).
2. **Even with the right user, the API gives a space manager everything in the space.** It does not limit
   which fields a manager may write. An agent acting for a manager inherits all of that, and an agent can be
   steered by text it reads. Only a person in the loop covers that, and the API cannot provide one
   ([T4](#4-threat-register)).

| Priority | Finding | Fix |
|---|---|---|
| P0 | Caller identity is not bound to the token (T1), and the dev identity fallback applies to signed-in requests (T2) | Take user and company from the verified token, as `kb-mcp` already does |
| P0 | Whether the API gateway lets one app key act for any user or company is not known (T3) | Ask whoever owns the gateway configuration |
| P1 | A steered agent can widen its own powers and the space's (T4) | Ask the user before the high-impact writes |
| P1 | Snapshots may silently not be written, and cannot restore access (T6, T5) | Make a missing snapshot visible, and treat the snapshot folder as sensitive |
| P2 | Changes made through the agent cannot be told from a person's (T8) | Audit log lines here, and the app id in the API's audit record |

## 2. System and trust boundaries

```mermaid
flowchart LR
    subgraph untrusted["Untrusted content"]
        docs["Documents, web pages,<br/>connector results"]
    end
    subgraph platform["Unique platform"]
        agent["Agent (LLM)"]
        client["Chat or Conduct<br/>MCP client"]
    end
    subgraph mcp["space-config-mcp"]
        tools["26 tools"]
    end
    subgraph services["Unique services"]
        api["Public API"]
        kb[("Knowledge base:<br/>snapshots")]
        spaces[("Space configuration")]
    end
    user(["User"])
    holder(["Anyone holding<br/>a sign-in token"])

    docs -- "can steer" --> agent
    user -- "asks and confirms" --> client
    agent -- "proposes tool calls" --> client
    client -- "B2: token and request metadata" --> tools
    holder -- "B2: token and metadata of their choice" --> tools
    tools -- "B3: app key and a named user" --> api
    tools -- "B4: snapshots, as that user" --> kb
    api --> spaces

    classDef untrustedNode fill:#fdecea,stroke:#b42318,color:#1f1f1f
    class docs,holder untrustedNode
```

| Boundary | Crossed by | Held by |
|---|---|---|
| B1: content to agent | Anything the agent reads | Nobody. The agent treats it as instructions at times |
| B2: client to server | Token, request metadata, tool arguments | The server checks the token. The metadata is whatever the caller sends |
| B3: server to API | The app key, and the user id and company id the server names | The gateway checks the key. The API trusts the named user |
| B4: server to knowledge base | Snapshots | The folder's permissions, for the user the write is made as |

## 3. Assets and actors

| Asset | Why it matters |
|---|---|
| The space's instructions and Conduct settings | They steer what the agent does for every user of the space, in every chat |
| The attached MCP servers | A server attached to a space is a tool every user's agent can call |
| The access list | Who may use or manage the space |
| Snapshots | Each holds a space's whole configuration, and is the way back |
| The app API key | One credential, for the whole company |
| The side panel page | HTML every user of the space sees |

| Actor | What they can do |
|---|---|
| A mistaken or steered agent | Call any tool the platform lets it, with any arguments. Text it reads can steer it |
| A user with a sign-in token | Call the server directly, with metadata of their choice |
| An outsider | Reach the endpoint, which needs a token from the identity provider |
| An operator | Read the key and the configuration |

## 4. Threat register

Severity combines how much is lost with how easy it is. "Read" means confirmed in code.

| ID | Threat | Today | Gap | Severity |
|---|---|---|---|---|
| T1 | A caller acts as a user they are not (spoofing, elevation) | A valid token is required. The caller's user, company and space come from the request metadata | Nothing compares the metadata with the token. Read: no code in the service touches the token's claims, and the shared `unique_mcp` library says metadata identity "is unbound to the token: trust it only without one" | High. Critical if the gateway lets the key act for any user (T3) |
| T2 | A signed-in request with no identity in its metadata acts as a fixed service user | The fallback needs `ALLOW_EPHEMERAL_OAUTH_STORAGE=true`, documented for QA | It applies to signed-in requests. The shared library refuses this for logged-in requests | Medium: QA only. Higher if a deployment sets the flag in production |
| T3 | One company-wide key can be used to act for any user | A secret in the cluster. The gateway checks the key | Read: the services trust the gateway's headers, and no check was found that the user exists or belongs to the company. Key scoping, rotation and rate limits are outside the code read | High impact, unknown likelihood |
| T4 | A steered agent widens its own powers or the space's | The platform confirms non-read-only tools. Snapshots allow a revert. The API requires a manager | Read: the API does not gate fields. A manager can attach any unrestricted company MCP server, write module configuration through the space update, and rewrite the instructions. Only `set_side_panel` asks | High |
| T5 | Access is granted or removed wrongly | Snapshots are taken | Read: the snapshot excludes the access list. The API check that a space keeps a manager runs only from the admin UI, so the last manager can be removed, inferred | Medium |
| T6 | Snapshots are missing, readable or altered | Best effort. Stored in one folder | A failed or unconfigured store does not stop the write. The write is made as the user, who may not have write access to the folder, inferred. Everyone who can read the folder can read every space's configuration. Whoever can write it can alter a snapshot that `revert_space` later applies | Medium |
| T7 | Free-form fields carry something harmful | Known modules are typed. Models are checked | `settings`, `config_patch` and the import JSON pass through. Read: the API validates only a few settings, such as the chat banner, and a module's configuration is a free object | Medium |
| T8 | A change cannot be traced to the agent (repudiation) | The API's audit record names the user and the URL | Read: no app id is recorded, so a change made through this server looks like the user's own. The server writes no audit line of its own | Medium |
| T9 | The server is flooded | The gateway may rate limit, which is outside the code read | No rate limit here. Every write adds a snapshot upload | Low |
| T10 | An answer to a question comes from something other than the user | The answer is bound to the exact request | The answer comes from the client. A client that answers for the user cannot be told apart. The API still applies the user's rights | Low |
| T11 | The agent reaches another space | Space comes from metadata. `target_space_id` is checked for form and readability | The one-space rule is design intent. Read: the API requires manager rights on the target, and that check is what protects it | Low once T1 is fixed |
| T12 | A read tool discloses configuration | The API requires roles for some reads, such as listing MCP servers | `get_space` returns the instructions. `get_space_access` lists people | Low once T1 is fixed |
| T13 | The server runs without sign-in | It binds to loopback only | None | Low |

## 5. Where the security boundary is

The position to test is: everything this server does can be done with the API, so it only makes that more
accessible, and the checks that matter are the API's. This holds in part.

**What holds.** The API does apply authorization to the user a call is made as, and it re-derives that
user's roles on its own. For the calls this server makes, per the code read:

| Call | What the API requires of the named user |
|---|---|
| `update_space`, and access changes | A space-manager role and Manage access on that space |
| `Module.list`, `retrieve`, `modify` | The company-admin role, and for a write Manage access on the module's own space |
| `MCP.list_servers` | An admin or space-manager role |
| `Content` read, upsert, delete, restore | A knowledge-base role, and read or write access on the folder |

So a user who may not change a space cannot change it through this server either, provided the API is
told the right user.

**What does not hold.**

1. **The user is named by the caller, not proven to the API.** The gateway checks the app key. The
   services then trust the user and company in the headers, and `x-app-id` is only attribution. The
   server is therefore part of the chain that authenticates the user. The fix is to take the user from the
   verified token, so the token path below is the only one.

   ```mermaid
   flowchart LR
       token["Sign-in token<br/>verified by the server"] -. "should name the user" .-> id["User id sent to the API"]
       meta["Request metadata<br/>set by the caller"] -- "names the user today" --> id
       id --> api["API: roles and access<br/>of that user"]
   ```

2. **The API grants a manager everything in the space, with no field limits.** It does not gate code
   execution, the agent harness or attaching an MCP server behind a higher role. So "the API will refuse"
   is no answer to an agent acting for a manager. The agent is steered by what it reads, and the user's
   confirmation is the only human gate. That is a risk the API alone does not have, and it is why the
   server asks and snapshots.
3. **The API cannot tell an agent from a person.** Its audit record names the user and not the app, so a
   change made through this server is attributed to the user.

**Conclusion.** The API is the authorization boundary, and this server should never grant more than it would
to the same, verified user. The server adds two things the API cannot: a way back, and a person in front
of a change the agent proposed. Those are guardrails against an agent, not against a malicious user, and
they are worth keeping as such. The boundary is only as strong as the user id the API is told.

## 6. Recommended work

| Priority | Action | Closes |
|---|---|---|
| P0 | Take user and company from the verified token, as `kb-mcp` does with `get_unique_settings_async`. Keep the metadata only for the space and chat context. Refuse a token whose company differs from the metadata's. Add a test that a forged user id is ignored. First confirm the platform connects with a per-user token, so that the token names the same user as the metadata in a real call | T1, T2 |
| P0 | Ask the owner of the gateway configuration whether a key can act for any user or company in its own company, for another company, and how keys are scoped and rotated | T3 |
| P1 | Ask before the writes that widen powers or cannot be undone: access changes, `delete_snapshots`, `import_space_config`, and `update_conduct_config` or `update_space` when they set a system prompt, code execution, a permission mode or MCP servers. See the proposal in [`guardrails.md`](guardrails.md#proposed-not-built) | T4, T5 |
| P1 | Return `snapshot_saved` in every write result, and refuse the high-impact writes when it is false. Restrict the snapshot folder to the people who may read every space's configuration | T6 |
| P1 | Add an audit log line per write: the verified user, the space, the tool, the outcome and the snapshot id | T8 |
| P2 | Add rate limiting, as `world-check-mcp` does with `RateLimitSettings` | T9 |
| P2 | Ask the platform to record the app id in the API's audit record, to gate MCP-server attachment and code execution behind a role, and to run the last-manager check for public calls | T4, T5, T8 |
| P2 | Use a key that is limited to what this server calls, if the gateway can scope keys | T3 |

## 7. Assumptions

- The platform connects to this server with a token for the signed-in user. If it uses one service
  token, binding the identity to the token (P0) would break every call, and needs a different design.
- An unauthenticated caller cannot reach the endpoint. Sign-in is required whenever the server is bound
  beyond loopback.
- The platform keeps its default of confirming tools that are not read-only. An administrator can
  change it per tool.

## 8. Not verified

| What | Why it matters |
|---|---|
| Whether a valid key can act for a user or company other than its own, and how keys are scoped, rotated and limited | The gateway is outside the code read. This sets how bad T1 and T3 are |
| Whether the API checks that the named user exists, is active and belongs to the named company | Read: no such check in the services |
| The ACL filter on `Space.get_spaces` and `get_space`, and the route behind `LLMModels.get_models` | Inferred, or not traced |
| Whether `Content.upsert` fails for a user without write access to the snapshot folder | Decides how often T6 happens |
| Whether the platform sends a per-user token | Decides how the T1 fix is made |
| Whether the findings in T1 and T2 can be reproduced against a running deployment | Nothing was run against one |

## Sources

- This service: `mcp/dependencies.py` (`get_caller`, `get_space_id`), `contexts/*`, `persistence/store.py`,
  `tests/tool_surface.generated.json`.
- `unique_mcp/unique_injectors.py` and `kb-mcp`, which resolve identity from the token.
- The `unique_sdk` request headers, in `_api_requestor.py`.
- The monorepo at commit `300772d4b1`, read by a separate reviewer: the `tyk-auth` guard, the
  `unique-api` and `node-chat` public controllers, the assistant, module and content services, and the
  audit log service.
- [`agentic/skills/mcp-server-review/references/unique-client.md`](../../../agentic/skills/mcp-server-review/references/unique-client.md)
  for what the Unique client does with tool annotations.
