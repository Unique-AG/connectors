# Threat model

Who could misuse this server, how, and what stops them. Written for a reviewer who decides whether to
deploy it, and for the person who fixes what is open. It follows the [README](../README.md) and
[`guardrails.md`](guardrails.md).

**Method.** The server's code and the code it calls were read, and the Unique API's authorization was
read in the monorepo at commit `300772d4b1`. Nothing was exploited against a running system. Each finding
says whether it was read in code (confirmed), inferred, stated by the owner, or not found. Section 8 lists
what was not found.

## 1. Summary

The design principle is sound: the server holds no permission logic of its own and makes every change
through the API as the user who asked, so the API decides what that user may do. Two things kept that
from being enough, and the work in this change addresses both.

1. **The API believes whoever names the user, and this server used to let the caller name the user.** The
   API authenticates the calling app and trusts the `x-user-id` the app sends. An app can act for any
   user. The server took that user id from the request metadata, which the caller sets, instead of from
   the verified sign-in token. **Fixed:** the user and company now come from the token, as `kb-mcp`
   does ([T1](#4-threat-register)).
2. **Even with the right user, the API gives a space manager everything in the space.** It does not limit
   which fields a manager may write. An agent acting for a manager inherits all of that, and an agent can
   be steered by text it reads. Only a person in the loop covers that, and the API cannot provide one.
   **Mitigated:** the writes that widen what an agent may do, or cannot be undone, now ask the user
   first, through the shared `mcp-elicitation` package. That reaches MCP Hub, which speaks
   `2025-11-25`, and clients on `2026-07-28` ([T4](#4-threat-register)).

| Priority | Finding | Status |
|---|---|---|
| P0 | Caller identity is not bound to the token (T1), and the dev identity fallback applies to signed-in requests (T2) | Done in this change |
| P0 | An app key acts for all users (T3) | Confirmed by the owner. The key is the most valuable secret. Its scoping and rotation are open |
| P1 | A steered agent can widen its own powers and the space's (T4) | Done, for MCP Hub and `2026-07-28` clients |
| P1 | Snapshots may silently not be written, and cannot restore access (T6, T5) | Open |
| P2 | Changes made through the agent cannot be told from a person's (T8) | Open |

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
        tools["27 tools"]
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
    tools -- "B3: app key and the token's user" --> api
    tools -- "B4: snapshots, as that user" --> kb
    api --> spaces

    classDef untrustedNode fill:#fdecea,stroke:#b42318,color:#1f1f1f
    class docs,holder untrustedNode
```

| Boundary | Crossed by | Held by |
|---|---|---|
| B1: content to agent | Anything the agent reads | Nobody. The agent treats it as instructions at times |
| B2: client to server | Token, request metadata, tool arguments | The server checks the token and takes the user from it. The metadata is whatever the caller sends, and supplies only the space |
| B3: server to API | The app key, and the user id and company id the server names | The gateway checks the key. The API trusts the named user, and an app can name any user |
| B4: server to knowledge base | Snapshots | The folder's permissions, for the user the write is made as |

## 3. Assets and actors

| Asset | Why it matters |
|---|---|
| The space's instructions and Conduct settings | They steer what the agent does for every user of the space, in every chat |
| The attached MCP servers | A server attached to a space is a tool every user's agent can call |
| The access list | Who may use or manage the space |
| Snapshots | Each holds a space's whole configuration, and is the way back |
| The app API key | One credential that can act for any user |
| The side panel page | HTML every user of the space sees |

| Actor | What they can do |
|---|---|
| A mistaken or steered agent | Call any tool the platform lets it, with any arguments. Text it reads can steer it |
| A user with a sign-in token | Call the server directly, with metadata of their choice |
| An outsider | Reach the endpoint, which needs a token from the identity provider |
| An operator | Read the key and the configuration |

## 4. Threat register

Severity combines how much is lost with how easy it is. "Read" means confirmed in code.

| ID | Threat | Today | Residual | Severity |
|---|---|---|---|---|
| T1 | A caller acts as a user they are not (spoofing, elevation) | **Fixed.** The user and company come from the verified token's claims, or from the identity provider's userinfo when the claims lack them. The request metadata is ignored for them, and a mismatch is logged. Tests: `tests/test_identity.py` | Relies on the platform sending a token for the signed-in user, which `kb-mcp` also relies on | Low |
| T2 | A signed-in request with no identity in its metadata acts as a fixed service user | **Fixed.** A request with a token never falls back to `UNIQUE_AUTH_*`. A request with no token is refused when sign-in is configured | None | Low |
| T3 | One company-wide key can be used to act for any user | The owner confirms an app can act for all users. A secret in the cluster, checked by the gateway | Read: the services trust the gateway's headers, and no check was found that the user exists or belongs to the company. Whether "all users" reaches other companies, and how keys are scoped and rotated, are outside the code read | High impact, unknown likelihood |
| T4 | A steered agent widens its own powers or the space's | The platform confirms non-read-only tools. Snapshots allow a revert. The API requires a manager. **New:** nine tools ask the user first, with a question that says what changes, and MCP Hub drops its own approval for them | A person can still approve what an agent proposes without taking it in. A client can send `skip-confirmation` itself, and the Hub may be set to send it. Read: the API does not gate fields. A manager can attach any unrestricted company MCP server, write module configuration through the space update, and rewrite the instructions. `import_space_config` and `revert_space` attach servers too, so their questions name each one, and a server the company no longer has or restricts to other spaces is left out before the write | Medium |
| T5 | Access is granted or removed wrongly | Both access tools ask first. Snapshots are taken | Read: `revert_space` does not restore access. The API check that a space keeps a manager runs only from the admin UI, so the last manager can be removed, inferred | Medium. Low when asked |
| T6 | Snapshots are missing, readable or altered | Best effort. Stored in one folder | A failed or unconfigured store does not stop the write. The write is made as the user, who may not have write access to the folder, inferred. Everyone who can read the folder can read every space's configuration. Whoever can write it can alter a snapshot that `revert_space` later applies | Medium |
| T7 | Free-form fields carry something harmful | Known modules are typed. Models are checked. `update_module_config` and `revert_space` ask first | `settings`, `config_patch` and the import JSON pass through. Read: the API validates only a few settings, such as the chat banner, and a module's configuration is a free object | Medium |
| T8 | A change cannot be traced to the agent (repudiation) | The API's audit record names the user and the URL | Read: no app id is recorded, so a change made through this server looks like the user's own. The server writes no audit line of its own | Medium |
| T9 | The server is flooded | The gateway may rate limit, which is outside the code read | No rate limit here. Every write adds a snapshot upload | Low |
| T10 | An answer, or a skip, comes from something other than the user | An answer works once, only for the same tool, arguments, user and question text | The answer and `skip-confirmation` both come from the client. A client that answers or skips for the user cannot be told apart. The API still applies the user's rights | Low |
| T11 | The agent reaches another space | Space comes from metadata and is checked to be readable for the token's user. `target_space_id` is checked for form and readability | The one-space rule is design intent. Read: the API requires manager rights on the target, and that check is what protects it | Low |
| T12 | A read tool discloses configuration | The API requires roles for some reads, such as listing MCP servers, and applies them to the token's user | `get_space` returns the instructions. `get_space_access` lists people | Low |
| T13 | The server runs without sign-in | It binds to loopback only | None | Low |
| T14 | Sessions use memory, or an answer reaches the wrong pod | The chart runs one replica. The Unique client starts a new session when one is lost | The server is stateful so that MCP Hub can be asked, and the records that make an answer single-use are in memory. More than one replica needs the gateway to keep a session on one pod. Many open sessions use memory | Low |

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

**What did not hold, and what holds now.**

1. **The user is named by the caller, not proven to the API.** The gateway checks the app key, and an app
   can act for any user. The services then trust the user and company in the headers, and `x-app-id` is
   only attribution. The server is therefore part of the chain that authenticates the user. It now takes
   the user from the verified token, so the token path below is the only one.

   ```mermaid
   flowchart LR
       token["Sign-in token<br/>verified by the server"] -- "names the user" --> id["User id sent to the API"]
       meta["Request metadata<br/>set by the caller"] -. "ignored for the user,<br/>used only for the space" .-> id
       id --> api["API: roles and access<br/>of that user"]
   ```

2. **The API grants a manager everything in the space, with no field limits.** It does not gate code
   execution, the agent harness or attaching an MCP server behind a higher role. So "the API will refuse"
   is no answer to an agent acting for a manager. The agent is steered by what it reads, and the user's
   confirmation is the only human gate. That is a risk the API alone does not have, and it is why the
   server asks and snapshots. This is mitigated, not closed: a person can approve without taking the
   question in, and `skip-confirmation` comes from the client.
3. **The API cannot tell an agent from a person.** Its audit record names the user and not the app, so a
   change made through this server is attributed to the user. This is open.

**Conclusion.** The API is the authorization boundary, and this server never grants more than it would to
the same, verified user. The server adds two things the API cannot: a way back, and a person in front of
a change the agent proposed. Those are guardrails against an agent, not against a malicious user, and
they are worth keeping as such. The boundary is only as strong as the user id the API is told, which is
now the token's. Because an app key can act for any user, that key is the secret to protect.

## 6. Recommended work

| Priority | Action | Closes | Status |
|---|---|---|---|
| P0 | Take user and company from the verified token, as `kb-mcp` does. Keep the metadata only for the space | T1, T2 | Done |
| P0 | Treat the app key as able to act for any user: restrict who can read it, rotate it, and confirm with the gateway owner whether keys can be scoped to the routes this server calls, and whether "all users" reaches other companies | T3 | Open |
| P1 | Ask before the writes that widen powers or cannot be undone | T4, T5 | Done, through `mcp-elicitation`, for MCP Hub and `2026-07-28` clients. The server is stateful for it |
| P1 | Return `snapshot_saved` in every write result, and refuse the high-impact writes when it is false. Restrict the snapshot folder to the people who may read every space's configuration | T6 | Open |
| P1 | Add an audit log line per write: the verified user, the space, the tool, the outcome and the snapshot id | T8 | Open |
| P2 | Add rate limiting, as `world-check-mcp` does with `RateLimitSettings` | T9 | Open |
| P2 | Keep the single-use answer records in a store the replicas share before scaling past one replica | T14 | Open |
| P2 | Ask the platform to record the app id in the API's audit record, to gate MCP-server attachment and code execution behind a role, and to run the last-manager check for public calls | T4, T5, T8 | Open |

## 7. Assumptions

- The platform connects to this server with a token for the signed-in user. The server now relies on
  that, as `kb-mcp` does. If a deployment used one service token for everyone, every call would be made
  as that one user.
- An unauthenticated caller cannot reach the endpoint. Sign-in is required whenever the server is bound
  beyond loopback, and a request with no token is refused when sign-in is configured.
- MCP Hub drops its generic approval for a tool that declares it asks, and sends
  `skip-confirmation` only when no person has to confirm. This is what the `mcp-elicitation`
  package states. It was not seen in the Hub's code.
- The platform keeps its default of confirming the tools that do not declare they ask and are not
  read-only. An administrator can change it per tool.

## 8. Not verified

| What | Why it matters |
|---|---|
| Whether an app can act for users of other companies, and how keys are scoped, rotated and limited | The owner confirms an app can act for all users. The gateway is outside the code read. This sets how bad T3 is |
| Whether the API checks that the named user exists, is active and belongs to the named company | Read: no such check in the services |
| The ACL filter on `Space.get_spaces` and `get_space`, and the route behind `LLMModels.get_models` | Inferred, or not traced |
| Whether `Content.upsert` fails for a user without write access to the snapshot folder | Decides how often T6 happens |
| Whether the token carries the user and company claims in production, or the identity provider's userinfo is needed | The server handles both. Userinfo needs `ZITADEL_BASE_URL` to be reachable from the pod |
| Whether MCP Hub drops its generic approval for these tools, and when it sends `skip-confirmation` | The package describes it. If the Hub did not drop its approval, a person would confirm twice |
| How the Unique client behaves when a stateful session is lost, for example on a pod restart | Its reference says it starts a new session on a `404`, which was not exercised here |
| Whether the findings can be reproduced against a running deployment | Nothing was run against one |

## Sources

- This service: `mcp/dependencies.py` (`get_caller`, `get_space_id`), `mcp/confirm.py`,
  `mcp/questions.py`, `contexts/*`, `persistence/store.py`, `tests/test_identity.py`,
  `tests/test_asking.py`, `tests/tool_surface.generated.json`.
- `unique_mcp/unique_injectors.py` and `kb-mcp`, which resolve identity from the token.
- `packages/mcp-elicitation`, read in full, and a probe over HTTP of a stateless and a stateful
  server with a client on each protocol era.
- The `unique_sdk` request headers, in `_api_requestor.py`.
- The monorepo at commit `300772d4b1`, read by a separate reviewer: the `tyk-auth` guard, the
  `unique-api` and `node-chat` public controllers, the assistant, module and content services, and the
  audit log service.
- [`agentic/skills/mcp-server-review/references/unique-client.md`](../../../agentic/skills/mcp-server-review/references/unique-client.md)
  for what the Unique client does with tool annotations.
