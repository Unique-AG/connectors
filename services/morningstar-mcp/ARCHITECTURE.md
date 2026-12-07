# Morningstar MCP: architecture

## What it is

Morningstar's MCP server (`https://mcp.morningstar.com/mcp`) takes only `Authorization: Bearer
<morningstar token>`. A user gets that token by sending their username and password to
`POST /token/oauth`, and it lasts 60 minutes. MCP clients such as MCP Hub, Claude or Cursor cannot
do that themselves, so this service sits in between and has two jobs:

1. **OAuth server for the client.** The client signs in here with standard MCP OAuth (DCR + PKCE).
   The user types their Morningstar username and password on our `/sign-in` page.
2. **Per-user proxy.** Every MCP request, for a tool, a resource or a prompt, is forwarded to
   Morningstar's MCP server with that user's own Morningstar token. We have no tools of our own.

```
MCP client ──(our OAuth token)──► morningstar-mcp ──(user's Morningstar token)──► mcp.morningstar.com
                                       │
                                       └── Postgres: clients, codes, our tokens (hashed),
                                           user sign-in (Fernet-encrypted)
```

| Piece | File |
|---|---|
| OAuth server and sign-in page | `mcp/auth/provider.py`, `mcp/auth/login_page.py` |
| Callback allowlist | `mcp/auth/redirects.py` |
| Morningstar token per request, renewal, sign-out | `mcp/auth/tokens.py` (`UpstreamTokens`, `CallerTokenMiddleware`) |
| Proxy to Morningstar | `mcp/server.py` (`_MorningstarProxy`) |
| Stateless or stateful HTTP | `mcp/http.py` (`SessionSettings`, `MCP_STATEFUL_HTTP`) |
| Morningstar HTTP client | `upstream/client.py` (`fetch_token`, `has_mcp_access`, `mcp_client`, `_RenewingBearer`) |
| Encrypted storage | `persistence/auth/store.py`, `persistence/auth/tables.py` |
| Log filters that keep Morningstar's text and caller input out of logs | `telemetry/setup.py` |
| Postgres for the tests | `tests/postgres.py` (every store test runs on SQLite and Postgres) |

## Auth flow

```mermaid
sequenceDiagram
    autonumber
    participant C as MCP client (Hub / Claude / Cursor)
    participant U as User's browser
    participant S as morningstar-mcp
    participant DB as Postgres
    participant MT as Morningstar token API<br/>(UPSTREAM_API_URL)
    participant MM as Morningstar MCP<br/>(UPSTREAM_MCP_URL)

    C->>S: POST /mcp (no token)
    S-->>C: 401 + WWW-Authenticate
    C->>S: POST /register (DCR)
    Note over S: redirect_uri must be loopback, a known client host,<br/>or in MCP_AUTH_EXTRA_REDIRECT_HOSTS
    S->>DB: save client
    C->>U: open /authorize (PKCE challenge, state)
    U->>S: GET /authorize
    S->>DB: save pending sign-in (10 min)
    S-->>U: redirect to /sign-in?request_id=…
    U->>S: GET /sign-in → form + CSRF cookie
    U->>S: POST /sign-in (username, password)
    S->>DB: reserve attempt (lockout after N failures per username)
    S->>MT: POST /token/oauth (Basic auth)
    MT-->>S: Morningstar token (assumed 60 min)
    S->>MM: initialize with token (checks the account has MCP access), then DELETE session
    S->>DB: save sign-in, Fernet-encrypted:<br/>username + token (+ password if MCP_AUTH_STORE_PASSWORD)<br/>→ subject id
    S->>DB: save authorization code (5 min)
    S-->>U: redirect to client callback ?code=…&state=…
    C->>S: POST /token (code + PKCE verifier)
    S-->>C: our access token (+ refresh token only if password is kept)
```

What the user ends up with depends on `MCP_AUTH_STORE_PASSWORD`:

| | `false` (default) | `true` |
|---|---|---|
| Stored, encrypted | username + Morningstar token | username + password + Morningstar token |
| Our access token | ends 1 min before Morningstar's token, no refresh token | 15 min + refresh token (30 days) |
| After ~1 hour | client gets a 401 and the user signs in again | we fetch a new Morningstar token with the stored password |

## Request flow

A tool call, a resource read and a prompt all take this path; a list request takes it too, and
returns what Morningstar lists.

```mermaid
sequenceDiagram
    autonumber
    participant C as MCP client
    participant S as morningstar-mcp
    participant DB as Postgres
    participant MT as Morningstar token API
    participant MM as Morningstar MCP

    C->>S: POST /mcp tools/call (or resources/read, prompts/get), Bearer <our token>
    Note over S: request id, caller-token redaction, HTTP metrics, then host/origin guard, CORS
    S->>DB: look up hash(our token) → subject (401 if unknown/expired)
    Note over S: caller-token redaction, tool-call lines, call metrics → RateLimit (per subject)
    S->>DB: CallerTokenMiddleware: load + decrypt sign-in for subject
    alt Morningstar token ends within 60 s and password stored
        S->>MT: POST /token/oauth (one fetch per user at a time)
        S->>DB: save renewed token
    else token ended and no password stored
        S->>DB: sign user out
        S-->>C: "Your Morningstar sign-in has ended. Sign in again."
    end
    Note over S,MM: new upstream session for every request
    S->>MM: initialize, list (find the tool, resource or prompt; cached 5 min),<br/>then the call, Bearer <user's Morningstar token>
    alt Morningstar answers 401/403
        S->>MT: renew once with stored password, retry the call
        Note over S: refused again, or no password → sign user out
    end
    MM-->>S: result
    S-->>C: result (unexpected errors masked; a failed list in our own words)
```

## Things to be careful about

**Secrets and data**

- **We hold users' Morningstar credentials.** The token, and the password when
  `MCP_AUTH_STORE_PASSWORD=true`, are only as safe as `MCP_AUTH_ENCRYPTION_KEY`. The database alone
  is not enough to read them: usernames are stored as a keyed hash and everything else is
  encrypted.
- **Changing the encryption key signs everyone out.** The purge deletes every sign-in the old key
  sealed. Nothing else breaks, but every user has to sign in again.
- **Switching `MCP_AUTH_STORE_PASSWORD` from `true` to `false`** signs out every user whose
  password was stored, and refresh tokens issued before the switch stop working. That is
  intended.
- **Each pod applies the key and `MCP_AUTH_STORE_PASSWORD` it runs with.** During a rollout that
  changes either, old and new pods share the database: each one's purge signs out what the
  other wrote, and an old pod still keeps passwords. Change them with a rollout that replaces
  every pod before users sign in again, or expect sign-ins made during it to end once more.
- **Never log Morningstar's error text or what a caller asked for.** Its bodies and reason
  phrases can name the user, so `_status_error` builds messages from the status code alone, a
  failed list reaches the client in our own words, and the server uses
  `mask_error_details=True`. `telemetry/setup.py` filters library lines that would quote them:
  the MCP client's, SQLAlchemy's result rows and FastMCP's resource URIs, whatever
  `LIBRARY_LOG_LEVELS` says. Keep it that way. Leaking them breaks the CID logging rule.
- **The shared httpx client has cookies turned off** (`open_upstream`). Every user's sign-in uses
  that client, so a cookie would carry over to the next user's request. Don't remove that.

**Deployment config**

- **The callback allowlist is strict.** The deployment's chat or MCP Hub callback host must be in
  `MCP_AUTH_EXTRA_REDIRECT_HOSTS` (`mcpConfig.auth.extraRedirectHosts`). Without it,
  registration fails with `invalid_redirect_uri`. Taking a host off also stops codes going to
  clients that registered before.
- **`UPSTREAM_API_URL` is per region** (EMEA, US or APAC). The token host has to match the region
  the deployment's users belong to.

**Behaviour**

- **Unverified Morningstar assumptions.** The token response body is undocumented (we accept OAuth
  JSON or plain text). The 60-minute lifetime is hardcoded and never read from the response. The
  401 vs 403 for an account without MCP access is also a guess. Confirm all three with a real
  account. If the token really lasts less than 60 minutes, users get failures that look random.
- **A 403 counts as a refused token.** Morningstar's MCP server gives no other signal, so a 401
  or 403 renews the token once and, refused again, signs the user out.
- **Latency.** Every request opens a fresh upstream session, and a tool call does initialize,
  tools/list and tools/call against Morningstar. A token renewal adds a call to the token API,
  which retries up to 5 times with up to 30 s waits. MCP Hub kills a tool call at 30 s, so a slow
  Morningstar plus a renewal can hit that limit.
- **Username lockout cuts both ways.** After `MCP_AUTH_MAX_FAILED_SIGN_INS` (10) failures in 15
  minutes, the username is refused. Anyone who knows a username can lock that user out for the
  window.
- **More than one replica.** The lock that stops one user's token being renewed twice is
  in-process (`KeyedLocks`). With several pods, two can fetch a new token for the same user at
  the same time. Last write wins, so nothing breaks, but Morningstar sees two sign-ins. The purge
  runs on every pod, which is fine because it is idempotent.
- **An ended sign-in always becomes a 401.** Clients only start the sign-in flow on a 401, never
  on a tool error. That is why an ended sign-in deletes the user's stored data and revokes their
  tokens, so the next request gets the 401.

**Sessions and elicitation**

- **Stateless by default.** Any replica serves any request, but the server cannot ask the client
  anything during a call, so a Morningstar tool that asks the user for input (elicitation)
  fails with an error.
- **`MCP_STATEFUL_HTTP=true`** (`mcpConfig.server.stateful`) keeps a session per client, so the
  question reaches the user and the answer gets back. A session belongs to the user who opened
  it: another user's token with its id gets a 404. Sessions live in the pod's memory, so the
  chart refuses to render with more than one replica or with any autoscaler (HPA, KEDA or
  event-based), and a restart ends them. Clients on the 2026-07-28 protocol still cannot answer one: the proxy does not turn the
  question into that version's input-required result.

**Known gaps**

- **Only tool calls are rate limited.** `RateLimitMiddleware` in `mcp-observability` handles tool
  calls only, so resource reads and prompts are not limited.
- **The shared telemetry logs the URI a caller reads** (`mcp-observability`'s call metrics, as a
  log field and a metric label). That is a change to the shared package, not to this service.
- **Lists are cached for 5 minutes and shared by every user** (FastMCP's `ProxyProvider`). Every
  call, read and prompt still carries only its caller's token.
- **The migration job's network policy also allows Morningstar's hosts**, because the base chart
  gives hook jobs the same egress as the app.
