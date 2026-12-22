<!-- confluence-page-id: 1800962147 -->
<!-- confluence-space-key: PUBDOC -->

## User Connection Flow

Everything starts when a user connects to the MCP server. This triggers OAuth authentication. Once tokens are stored, the chat and messaging tools are immediately available.

Deployments with transcript capture enabled have an additional per-user step after this flow — creating the Microsoft Graph subscription. See [Recordings & Transcripts — Subscription lifecycle](https://unique-ch.atlassian.net/wiki/spaces/PUBDOC/pages/2399993877/Recordings+Transcripts+-+Technical+Manual#Subscription-lifecycle).

```mermaid
%%{init: {'theme': 'neutral', 'themeVariables': { 'fontSize': '14px' }}}%%
flowchart LR
    subgraph Connection["User Connects to MCP Server"]
        Connect["User opens MCP client"]
        MCPEndpoint["GET /mcp"]
    end

    subgraph Auth["OAuth Authentication"]
        Redirect["Redirect to Microsoft"]
        Consent["User grants permissions"]
        Callback["Callback with auth code"]
        Exchange["Exchange for tokens"]
        Store["Store encrypted tokens"]
    end

    subgraph Ready["Ready"]
        Issue["Issue opaque MCP tokens"]
        Tools["Chat and messaging tools available"]
    end

    Connect --> MCPEndpoint
    MCPEndpoint --> Redirect
    Redirect --> Consent
    Consent --> Callback
    Callback --> Exchange
    Exchange --> Store
    Store --> Issue
    Issue --> Tools
```

```mermaid
%%{init: {'theme': 'neutral', 'themeVariables': { 'fontSize': '14px' }}}%%
sequenceDiagram
    autonumber
    actor User
    participant MCPClient as MCP Client
    participant TeamsMCP as Teams MCP Server
    participant EntraID as Microsoft Entra ID
    participant DB as PostgreSQL

    User->>MCPClient: Connect to MCP server
    MCPClient->>TeamsMCP: GET /mcp
    TeamsMCP->>MCPClient: Redirect to Microsoft login
    MCPClient->>EntraID: OAuth authorization request
    EntraID->>User: Show consent screen
    User->>EntraID: Grant permissions
    EntraID->>TeamsMCP: Redirect with auth code
    TeamsMCP->>EntraID: Exchange code for tokens<br/>(using CLIENT_SECRET)
    EntraID->>TeamsMCP: Microsoft access + refresh tokens
    Note over TeamsMCP: Microsoft tokens NEVER sent to client<br/>Encrypted and stored on server only
    TeamsMCP->>DB: Store encrypted Microsoft tokens
    TeamsMCP->>MCPClient: Issue opaque JWT tokens<br/>(MCP access + refresh tokens)

    Note over User,MCPClient: Chat and messaging tools are now available
```

**OAuth Scopes Required:** See [Microsoft Graph Permissions](./permissions.md) for detailed justification.

**Important:** Microsoft access and refresh tokens are **never sent to the client**. They are received by the server, encrypted, and stored securely. After the Microsoft OAuth flow completes, the server issues **opaque JWT tokens** to the client for MCP authentication.

## Microsoft OAuth Setup Flow

The following sequence shows the complete Microsoft OAuth authentication flow with detailed token handling:

```mermaid
sequenceDiagram
    participant User
    participant Client as MCP Client
    participant TeamsMCP as Teams MCP Server
    participant EntraID as Microsoft Entra ID
    participant GraphAPI as Microsoft Graph API

    Note over TeamsMCP, EntraID: App Registration Required
    Note over TeamsMCP: CLIENT_ID + CLIENT_SECRET<br/>configured from app registration

    User->>Client: 1. Connect to MCP Server
    Client->>TeamsMCP: 2. GET /mcp (OAuth request)
    TeamsMCP->>EntraID: 3. OAuth redirect with CLIENT_ID<br/>+ required scopes + PKCE
    EntraID->>User: 4. Login & consent prompt
    User->>EntraID: 5. Sign in + grant permissions
    EntraID->>TeamsMCP: 6. Authorization code (callback)
    TeamsMCP->>EntraID: 7. Exchange code for tokens<br/>(using CLIENT_ID + CLIENT_SECRET)
    EntraID->>TeamsMCP: 8. Microsoft access & refresh tokens
    
    Note over TeamsMCP: Microsoft tokens NEVER sent to client<br/>Encrypted and stored on server only
    
    TeamsMCP->>Client: 9. Issue opaque JWT tokens<br/>(MCP access + refresh tokens)
    
    Note over TeamsMCP: Server uses Microsoft tokens internally
    
    TeamsMCP->>GraphAPI: 10. API calls with Microsoft access token
    GraphAPI->>TeamsMCP: 11. Teams transcript data
```

## Microsoft Token Refresh Flow

Microsoft tokens are refreshed **on-demand** when the Graph API returns a 401 error:

```mermaid
sequenceDiagram
    autonumber
    participant GC as Graph Client
    participant MW as Token Refresh Middleware
    participant MS as Microsoft Token API
    participant DB as Database

    GC->>MW: API Request with stored token
    MW->>MS: Forward request to Graph API
    MS-->>MW: 401 InvalidAuthenticationToken

    Note over MW: Token expired, initiate refresh

    MW->>DB: Retrieve encrypted refresh token
    DB-->>MW: Encrypted refresh token
    MW->>MW: Decrypt refresh token

    MW->>MS: POST /oauth2/v2.0/token<br/>(grant_type=refresh_token)
    MS-->>MW: New access + refresh tokens

    MW->>MW: Encrypt new tokens
    MW->>DB: Store encrypted tokens

    MW->>MS: Retry original request<br/>with new access token
    MS-->>MW: Success response
    MW-->>GC: Return success
```

## Transcript Capture Flows

When `UNIQUE_INTEGRATION=enabled`, the server also runs a webhook-driven capture pipeline: a Microsoft Graph subscription per user, lifecycle-notification renewal, and asynchronous transcript and recording ingestion into the Unique knowledge base. Those sequence diagrams live with the feature they belong to:

- [Ingestion pipeline](https://unique-ch.atlassian.net/wiki/spaces/PUBDOC/pages/2399993877/Recordings+Transcripts+-+Technical+Manual#Ingestion-pipeline)
- [Subscription lifecycle](https://unique-ch.atlassian.net/wiki/spaces/PUBDOC/pages/2399993877/Recordings+Transcripts+-+Technical+Manual#Subscription-lifecycle)

## Chat Flows

The Chat Module exposes a **synchronous request/response** tool surface. Each tool call is handled inline — there is no queue or background worker, and nothing is stored in Unique.

Each tool targets a chat or channel by id: `list_*` tools return identifiers that the caller passes to subsequent `get_*_messages` or `send_*_message` calls. See also: [Tools Reference](./tools.md).

### Chat Read Flow

The read flow applies to both personal chats (`list_chats` → `get_chat_messages`) and team channels (`list_teams` → `list_channels` → `get_channel_messages`). The diagram below shows the personal chat variant; the channel variant substitutes `list_teams`/`list_channels` for `list_chats` and queries `/teams/{teamId}/channels/{channelId}/messages` instead of `/chats/{chatId}/messages`.

```mermaid
%%{init: {'theme': 'neutral', 'themeVariables': { 'fontSize': '14px' }}}%%
sequenceDiagram
    autonumber
    participant MCPClient as MCP Client
    participant TeamsMCP as Teams MCP Server
    participant MSGraph as Microsoft Graph API

    Note over MCPClient,MSGraph: Step 1 — discover the target ID

    MCPClient->>TeamsMCP: list_chats (limit?)
    TeamsMCP->>MSGraph: GET /me/chats?$expand=members,lastMessagePreview&$orderby=...
    MSGraph->>TeamsMCP: Page of chats (id, chatType, topic, members, lastMessagePreview)
    TeamsMCP->>MCPClient: chats[], hasMore

    Note over MCPClient,MSGraph: Step 2 — fetch messages by ID

    MCPClient->>TeamsMCP: get_chat_messages (chatId, limit, includeSystemMessages?)
    TeamsMCP->>MSGraph: GET /chats/{chatId}/messages?$top=limit&$orderby=...
    MSGraph->>TeamsMCP: First page of messages

    alt excludeSystemMessages = true and page short
        loop Follow @odata.nextLink until limit user messages collected
            TeamsMCP->>MSGraph: GET next page (via @odata.nextLink)
            MSGraph->>TeamsMCP: Next page of messages
        end
    end

    TeamsMCP->>MCPClient: messages[] (id, title, from, body, webUrl, ...)
```

**Key points:**

- `list_chats` reads one page of `/me/chats`. `limit` is the page size, bounded at 25 because Graph serves no more in one response when `members` is expanded (see [chat-list](https://learn.microsoft.com/en-us/graph/api/chat-list?view=graph-rest-1.0&tabs=http)).
- Graph does not support server-side `messageType` filtering on message endpoints. When `excludeSystemMessages=true`, the server pages through results client-side until the requested number of user messages is collected.
- Message bodies are returned as Graph sends them (`body.contentType` plus raw `body.content`), with `mentions`, `attachments`, `reactions`, `deletedDateTime` and `replyToId` alongside. The `get_channel_messages` path is identical but targets `/teams/{teamId}/channels/{channelId}/messages`.

### Chat Search Flow

`search_messages` queries the **Microsoft Search API** (`POST /search/query` on Graph v1.0) and hydrates every hit with its full message body.

```mermaid
%%{init: {'theme': 'neutral', 'themeVariables': { 'fontSize': '14px' }}}%%
sequenceDiagram
    autonumber
    participant MCPClient as MCP Client
    participant TeamsMCP as Teams MCP Server
    participant MSGraph as Microsoft Graph API

    MCPClient->>TeamsMCP: search_messages (query, offset, size)
    TeamsMCP->>MSGraph: POST /search/query<br/>{ entityTypes: ['chatMessage'], from: offset, size: size }
    MSGraph->>TeamsMCP: hitsContainers[{ hits[], moreResultsAvailable }]

    Note over TeamsMCP: Map hits to rows. Container is derived from the ids the hit<br/>carries: teamId AND channelId → channel, chatId → chat,<br/>neither → unknown (logged as a shape, never inferred)

    Note over TeamsMCP: Hydration and container names run in parallel,<br/>each capped at 3 calls at a time and bounded at 15 seconds
    par Hydrate every hit (one extra Graph call per hit)
        loop For each hit (up to 3 in parallel)
            alt teamId and channelId present
                TeamsMCP->>MSGraph: GET /teams/{teamId}/channels/{channelId}/messages/{id}
                MSGraph->>TeamsMCP: Full message (body, attachments, ...)
                Note over TeamsMCP: On any failure (403 / 404 / 429 / parse):<br/>return the row without content (no error)
            else chatId present
                TeamsMCP->>MSGraph: GET /chats/{chatId}/messages/{id}
                MSGraph->>TeamsMCP: Full message (body, attachments, ...)
                Note over TeamsMCP: On any failure (403 / 404 / 429 / parse):<br/>return the row without content (no error)
            else no addressable id
                Note over TeamsMCP: Skip the call and return the row without content
            end
        end
    and Name each distinct container, at most once
        TeamsMCP->>MSGraph: GET /chats/{chatId}?$expand=members (per distinct chat)
        TeamsMCP->>MSGraph: GET /teams/{teamId}/channels/{channelId} (per distinct channel)
        TeamsMCP->>MSGraph: GET /me/joinedTeams (once, only if any channel hit)
        Note over TeamsMCP: On any failure, or once the budget is spent (call skipped):<br/>leave that name null (no error)
    end

    TeamsMCP->>MCPClient: messages[], returnedCount, moreResultsAvailable
```

**Key points:**

- Pagination uses `offset`/`size` on the request body and `moreResultsAvailable` on the response — **not** `@odata.nextLink`. The caller advances `offset` by `returnedCount` and stops when `moreResultsAvailable` is `false` or `returnedCount` is `0`.
- Every hit is returned. The Search API's `entityTypes: ['chatMessage']` covers chats and channels with no sub-filter, and the hit carries no container type, so scoping to one kind is the caller's job — each row reports the container it can prove.
- Container classification uses only the two identifiers Microsoft documents on a `chatMessage`. A chat hit arrives with `channelIdentity: {}`, so the object's presence proves nothing: `channel` requires both `teamId` and `channelId`. A hit with neither shape is reported as `unknown` and logged as a key-presence shape (never ids) rather than guessed at.
- Hydration is unconditional and issues one additional Graph call per addressable hit. Concurrency is capped at 3 to avoid Graph throttling, and the pass as a whole is bounded at 15 seconds. Any failed fetch falls back to a row without `content` rather than failing the page (logged at `warn`), so a tenant lacking admin consent for `ChannelMessage.Read.All` gets bodyless channel rows. A hit that is a reply inside a channel thread is also always bodyless: Graph addresses a reply under its parent post and the search index does not name the parent, so no id here can fetch it.
- A search hit is an Exchange projection of the message: the sender arrives as a mailbox `emailAddress` and the link as an Outlook Web `webLink`, so both those spellings and the Teams-native ones (`from.user`, `webUrl`) are read. Hydration only fills a gap, never overwriting a field the hit provided, except `title` (the fetched message's title, built from the whole body, replaces the hit-derived one), `webUrl` (the fetched message's Teams link replaces the hit's when the message has one, which a chat message always does and a channel post does when Graph sends it; otherwise the hit's link stays) and `createdDateTime` (the hit's is the index time, so the fetched timestamp replaces it when present).
- Each row names its container (`chatName`, or `teamName` + `channelName`) so the agent can say where a message was posted without showing ids. Lookups are per distinct container, not per hit, and each is made at most once. A lookup that fails, or that is skipped because the 15-second budget is spent, leaves the name `null`.
- See [Tools Reference](./tools.md) for the full `search_messages` parameter list.

### Chat Send Flow

The send flow applies to personal chats (`send_chat_message`) and team channels (`send_channel_message`). The caller must first obtain the target ID via a `list_*` call.

```mermaid
%%{init: {'theme': 'neutral', 'themeVariables': { 'fontSize': '14px' }}}%%
sequenceDiagram
    autonumber
    participant MCPClient as MCP Client
    participant TeamsMCP as Teams MCP Server
    participant MSGraph as Microsoft Graph API

    Note over MCPClient,MSGraph: Step 1 — discover the target ID (if not already known)

    MCPClient->>TeamsMCP: list_chats / list_teams + list_channels
    TeamsMCP->>MSGraph: GET /me/chats or GET /me/joinedTeams + GET /teams/{id}/channels
    MSGraph->>TeamsMCP: chats[] / teams[] + channels[]
    TeamsMCP->>MCPClient: IDs and display names

    Note over MCPClient,MSGraph: Step 2 — send the message by ID

    alt Personal chat
        MCPClient->>TeamsMCP: send_chat_message (chatId, message)
        TeamsMCP->>MSGraph: POST /chats/{chatId}/messages<br/>{ body: { contentType: 'text', content: message } }
        MSGraph->>TeamsMCP: Created message (id)
        TeamsMCP->>MCPClient: { id }
    else Team channel
        MCPClient->>TeamsMCP: send_channel_message (teamId, channelId, message)
        TeamsMCP->>MSGraph: POST /teams/{teamId}/channels/{channelId}/messages<br/>{ body: { contentType: 'text', content: message } }
        MSGraph->>TeamsMCP: Created message (id, webUrl)
        TeamsMCP->>MCPClient: { id, webUrl }
    end
```

**Key points:**

- Only plain-text messages are supported (`contentType: 'text'`). Rich HTML or adaptive cards are not sent.
- `send_channel_message` returns a `webUrl` linking directly to the posted message in Teams. `send_chat_message` returns only the message `id`.
- The entire flow is synchronous — the tool returns only after Graph confirms the message was created.

## Related Documentation

- [Architecture](./architecture.md) - System components and infrastructure
- [Security](./security.md) - Encryption, PKCE, and threat model
- [Microsoft Graph Permissions](./permissions.md) - Required scopes and least-privilege justification
- [Recordings & Transcripts - Technical Manual](https://unique-ch.atlassian.net/wiki/spaces/PUBDOC/pages/2399993877/Recordings+Transcripts+-+Technical+Manual) - Subscription lifecycle and transcript ingestion flows

## Standard References

- [Microsoft Graph API](https://learn.microsoft.com/en-us/graph/overview) - Graph API overview
- [Microsoft Graph Webhooks](https://learn.microsoft.com/en-us/graph/webhooks) - Webhook documentation
- [Microsoft Graph Subscriptions](https://learn.microsoft.com/en-us/graph/api/subscription-post-subscriptions) - Subscription API reference
