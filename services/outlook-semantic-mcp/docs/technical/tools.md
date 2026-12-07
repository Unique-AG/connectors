<!-- confluence-page-id: 2061238285 -->
<!-- confluence-space-key: PUBDOC -->

The Outlook Semantic MCP Server registers only the tools listed in [`MCP_TOOLS`](../operator/configuration.md#MCP_TOOLS). Which tools may be listed depends on the deployment mode (`MCP_BACKEND`) and debug settings.

!!! warning "Mode A (`microsoft_graph_and_unique_api`) only tools"
    `verify_inbox_connection`, `reconnect_inbox`, `delete_inbox_data`, and `sync_progress` are **only available when `MCP_BACKEND=microsoft_graph_and_unique_api`**. The server refuses to start in `microsoft_graph` mode if `MCP_TOOLS` lists them.

!!! warning "Debug-Mode Tools"
    `run_full_sync`, `pause_full_sync`, `resume_full_sync`, `restart_full_sync`, and `admin_ops` are **only available when `MCP_BACKEND=microsoft_graph_and_unique_api` AND `MCP_DEBUG_MODE=enabled`**, and only when they are listed in `MCP_TOOLS`. They do not appear for standard deployments or in `microsoft_graph` mode. **Note:** Listed debug tools are exposed to **all** connected MCP users, not just operators. Do not leave debug mode enabled in production.

## Tool Overview

| Tool | Category | Mutating | Mode |
|------|----------|----------|------|
| [`search_emails`](#search_emails) | Email Search | No | Both |
| [`fetch_next_search_pages`](#fetch_next_search_pages) | Email Search | No | Both |
| [`open_email`](#open_email) | Email Search | No | Both |
| [`draft_email`](#draft_email) | Draft Creation | Yes | Both |
| [`update_draft_email`](#update_draft_email) | Draft Editing | Yes | Both |
| [`add_attachments_to_draft_email`](#add_attachments_to_draft_email) | Draft Editing | Yes | Both |
| [`remove_attachments_from_draft_email`](#remove_attachments_from_draft_email) | Draft Editing | Yes | Both |
| [`lookup_contacts`](#lookup_contacts) | Contact Lookup | No | Both |
| [`list_categories`](#list_categories) | Mailbox Utilities | No | Both |
| [`list_mailboxes_and_directories`](#list_mailboxes_and_directories) | Mailbox Utilities | Yes | Both |
| [`verify_inbox_connection`](#verify_inbox_connection) | Subscription Management | No | Mode A only |
| [`reconnect_inbox`](#reconnect_inbox) | Subscription Management | Yes | Mode A only |
| [`delete_inbox_data`](#delete_inbox_data) | Subscription Management | Yes | Mode A only |
| [`sync_progress`](#sync_progress) | Sync Monitoring | No | Mode A only |
| [`run_full_sync`](#run_full_sync) | Full Sync Control (debug only) | Yes | Mode A only |
| [`pause_full_sync`](#pause_full_sync) | Full Sync Control (debug only) | Yes | Mode A only |
| [`resume_full_sync`](#resume_full_sync) | Full Sync Control (debug only) | Yes | Mode A only |
| [`restart_full_sync`](#restart_full_sync) | Full Sync Control (debug only) | Yes | Mode A only |
| [`admin_ops`](#admin_ops) | Diagnostics (debug only) | No | Mode A only |
| [`list_calendars`](#list_calendars) | Calendar | No | Both |
| [`search_calendar_events`](#search_calendar_events) | Calendar | No | Both |
| [`check_availability`](#check_availability) | Calendar | No | Both |
| [`suggest_meeting_times`](#suggest_meeting_times) | Calendar | No | Both |
| [`respond_to_invite`](#respond_to_invite) | Calendar | Yes | Both |
| [`create_event`](#create_event) | Calendar | Yes | Both |
| [`update_event`](#update_event) | Calendar | Yes | Both |
| [`cancel_event`](#cancel_event) | Calendar | Yes | Both |

!!! warning "Calendar tools"
    A calendar tool is registered only when it is listed in `MCP_TOOLS`. Listing any of them turns calendar on. They query Microsoft Graph live (no calendar ingest). `respond_to_invite` notifies immediately; create, update, and cancel wait for in-chat confirmation. See [Calendar](#Calendar).

**Mutating** means the tool writes data to at least one of the following:

- **Outlook mailbox** — creates or modifies data in Microsoft Graph (e.g. a draft email or a webhook subscription)
- **Internal database** — persists or removes state managed by this server (e.g. subscription records, sync state, folder cache)
- **Unique knowledge base** — indexes or removes email content from the knowledge base used for search

| Tool | What it mutates |
|------|----------------|
| `draft_email` | Creates a draft message in the user's Outlook mailbox via Microsoft Graph |
| `update_draft_email` | Replaces the subject, body, or recipient lists of an existing draft via Microsoft Graph |
| `add_attachments_to_draft_email` | Adds attachments to an existing draft via Microsoft Graph |
| `remove_attachments_from_draft_email` | Deletes attachments from an existing draft via Microsoft Graph, after the user confirms |
| `list_mailboxes_and_directories` | Refreshes the folder cache in the internal database by re-fetching the folder tree from Microsoft Graph |
| `reconnect_inbox` | Creates or renews the Microsoft Graph webhook subscription and writes the subscription record to the internal database |
| `delete_inbox_data` | Cancels the Microsoft Graph webhook subscription and deletes the subscription record, folder cache, root scope, and all ingested email content from the Unique knowledge base |
| `run_full_sync` | Triggers ingestion of all mailbox emails into the Unique knowledge base and updates sync state in the internal database |
| `pause_full_sync` | Updates the sync state to `paused` in the internal database |
| `resume_full_sync` | Updates the sync state to resume ingestion in the internal database |
| `restart_full_sync` | Resets sync state in the internal database and re-triggers full ingestion into the Unique knowledge base |
| `respond_to_invite` | Notifies the organizer of accept / tentative / decline via Microsoft Graph |
| `create_event` | Creates an event on the chosen mailbox calendar; invitations are sent immediately |
| `update_event` | Patches an existing event; attendees are notified immediately |
| `cancel_event` | Cancels an event and notifies attendees (not a silent delete) |

### Citations

`search_emails` and `fetch_next_search_pages` return their emails under `results`, and `search_calendar_events` its events under `events`, each with a `title` (the subject, or `(no subject)` when it has none) and its Outlook link (`outlookWebLink` for an email, `webLink` for an event). `open_email` returns the email's `title` and `webLink` at the top level, and leaves out the top-level `title` when it has no `webLink`. Conduct (`unique-cli mcp`) cites each email and event by that title and link. An event without a `webLink`, or an opened email without one, is not cited. `create_event` and `update_event` also return the event's `subject` and `webLink`, so their descriptions tell the agent not to cite them: they confirm a write, they are not sources. The tools send the module's default content, one JSON text item of the result, so Unique AI does not cite them.

---

## Email Search

### `search_emails`

Search emails and return pages of results with partial content. The tool behaviour and input schema differ by deployment mode.

**Available in:** Both modes

Results never contain full email bodies. Each result's `text` holds the semantically matched passages and/or the first ~255 characters of the body (`bodyPreview`). Call [`open_email`](#open_email) with a result's `openEmailParams` to read an email in full.

Results are paged. Each backend request — one per semantic search, and one per KQL query × mailbox (× folder in `directories`) — returns one entry in `pages`. The server sets every page size, at most 50 per page and 150 results per response; a semantic page holds matched passages ranked by relevance, for up to 4 pages. Further pages are fetched with [`fetch_next_search_pages`](#fetch_next_search_pages).

---

#### Mode A: `microsoft_graph_and_unique_api`

Runs two searches in parallel — semantic search against the Unique knowledge base and a KQL keyword search against Microsoft Graph — then merges and deduplicates the results. Both query arrays are required and must address the same user question.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `uniqueSemanticSearchQueries` | array (1–3) | Yes | Semantic searches. Up to 3 entries from different angles for a targeted question; exactly one for an overview or listing question. |
| `msGraphKeywordSearchQueries` | array (1–3) | Yes | KQL keyword searches addressing the same question. |

Each entry in `uniqueSemanticSearchQueries`:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `search` | string | Yes | Natural-language search query |
| `mailbox` | email | No | Scope to one mailbox. When omitted all accessible mailboxes are searched. |
| `conditions` | array | No | Structured filters. Multiple condition objects are OR-combined; fields within one object are AND-combined. |

Each entry in `msGraphKeywordSearchQueries`:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `kqlQuery` | string | Yes | KQL query string. See [KQL reference](#KQL-reference) below. |
| `mailbox` | email | No | Scope to one mailbox. When omitted, the query runs once per accessible mailbox. |
| `directories` | string[] | No | Folder names or IDs. The query runs once per resolved folder. |

Each object in `conditions` (applies to `uniqueSemanticSearchQueries` entries only) may include:

| Field | Type | Description |
|-------|------|-------------|
| `dateFrom` | `{ value: string, operator }` | ISO 8601 UTC — emails received on or after this date |
| `dateTo` | `{ value: string, operator }` | ISO 8601 UTC — emails received on or before this date |
| `fromSenders` | `{ value: string, operator }` or `{ value: string[], operator: "in" \| "notIn" \| "containsAny" }` | Filter by sender. Use `contains` for domain matching (e.g. `"google.com"`), `containsAny` for a list. |
| `toRecipients` | `{ value: string, operator }` or array form | Filter by To recipient |
| `ccRecipients` | `{ value: string, operator }` or array form | Filter by CC recipient |
| `directories` | `{ value: string[], operator: "in" \| "notIn" }` | Folder IDs from `list_mailboxes_and_directories`, or well-known names: `"Inbox"`, `"Sent Items"`, `"Drafts"`, `"Archive"`, `"Outbox"`, `"Clutter"`, `"Conversation History"`. Note: `"Deleted Items"`, `"Junk Email"`, and `"Recoverable Items Deletions"` are not synchronized and return no results. |
| `hasAttachments` | `{ value: "true" \| "false", operator }` | Filter by attachment presence. Value is a string, not a boolean. |
| `isRead` | `{ value: "true" \| "false", operator }` | Filter by read state (`"false"` for unread). Value is a string, not a boolean. |
| `flagStatus` | `{ value: "flagged" \| "complete" \| "notFlagged", operator }` | Filter by follow-up flag. Emails without a flag can carry an empty value, so express "not flagged" as `notEquals: "flagged"`, never `equals: "notFlagged"`. |
| `categories` | `{ value: string, operator }` or array form | Category labels from `list_categories` |

**Available operators:**

- Singular: `equals`, `notEquals`, `greaterThan`, `greaterThanOrEqual`, `lessThan`, `lessThanOrEqual`, `contains`, `notContains`, `isNull`, `isNotNull`, `isEmpty`, `isNotEmpty`
- Array: `in`, `notIn`, `containsAny` (email fields only — expands to OR of `contains` filters)

**Example (Mode A):**

```json
{
  "uniqueSemanticSearchQueries": [
    {
      "search": "quarterly report from Alice",
      "conditions": [
        {
          "fromSenders": { "value": "alice@example.com", "operator": "equals" },
          "dateFrom": { "value": "2024-01-01T00:00:00Z", "operator": "greaterThanOrEqual" }
        }
      ]
    },
    {
      "search": "Q1 budget summary",
      "conditions": [
        {
          "fromSenders": { "value": "alice@example.com", "operator": "equals" }
        }
      ]
    }
  ],
  "msGraphKeywordSearchQueries": [
    {
      "kqlQuery": "from:alice@example.com subject:\"quarterly report\" received>=2024-01-01"
    }
  ]
}
```

---

#### Mode B: `microsoft_graph`

Searches the mailboxes directly through Microsoft Graph `$search` with KQL queries. No semantic search is performed. Only `msGraphKeywordSearchQueries` is accepted.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `msGraphKeywordSearchQueries` | array (1–3) | Yes | KQL keyword searches. |

Each entry uses the same `kqlQuery`, `mailbox`, and `directories` fields as described in Mode A above.

**Example (Mode B):**

```json
{
  "msGraphKeywordSearchQueries": [
    {
      "kqlQuery": "from:alice@example.com subject:\"quarterly report\" received>=2024-01-01"
    }
  ]
}
```

---

#### KQL reference

Microsoft Graph sorts `$search` results by sent date, newest first — not by relevance — and returns at most 1,000 results per query and mailbox across all pages.

Supported KQL property filters for `kqlQuery`:

| Filter | Example | Notes |
|--------|---------|-------|
| `from:<email>` | `from:alice@example.com` | Sender SMTP, display name, or domain |
| `to:<email>` | `to:bob@example.com` | To recipient |
| `cc:<email>` | `cc:alice@example.com` | CC recipient |
| `participants:<email>` | `participants:alice@example.com` | Any of from/to/cc/bcc |
| `subject:<words>` | `subject:"budget report"` | Words in subject |
| `body:<words>` | `body:proposal` | Words in body |
| `received>=YYYY-MM-DD` | `received>=2024-01-01` | Received on or after |
| `received<=YYYY-MM-DD` | `received<=2024-03-31` | Received on or before |
| `hasAttachment:true\|false` | `hasAttachment:true` | Has attachments |
| `isRead:true\|false` | `isRead:false` | Read state (`false` for unread) |
| `category:"label"` | `category:"Important"` | Outlook category |
| `kind:email` | `kind:email` | Message type |

Syntax rules:
- No space between property and value: `from:alice@example.com` not `from: alice@example.com`
- Boolean operators must be uppercase: `AND`, `OR`, `NOT`
- Suffix wildcards only: `report*`, not `*report`
- Phrases in double quotes: `subject:"quarterly report"`
- Do NOT use `folder:` — it is not supported; use `directories` instead
- There is no KQL property for follow-up flags (`flag:`, `flagStatus:` are stripped)

**Read state and flags by mode:** read-state filtering works in both modes — in Mode A, put it in both backends (the `isRead` condition on semantic entries and `isRead:` in the KQL query) so the merged results do not mix read and unread mail. Flag filtering (`flagStatus`) works only in Mode A, on the semantic side; Mode B cannot filter by flag.

Semantic `isRead` and `flagStatus` are ingested metadata, refreshed by live catch-up only when the message's `lastModifiedDateTime` changes, so they can lag the mailbox. KQL `isRead:` is evaluated live by Graph.

---

#### Return shape (`search_emails` and `fetch_next_search_pages`)

```typescript
{
  success: boolean;
  message?: string;           // error description when success is false
  status?: string;            // informational subscription/backend status
  syncWarning?: string;       // search_emails in Mode A only — present when ingestion is incomplete or in error state. Always display to the user before showing results.
  searchNotes?: string;       // informational notes (e.g. unrecognised folders excluded, throttled mailboxes, unknown cursors). Display to the user after results.
  hasMore?: boolean;          // true when at least one page has status "hasMore" or "deferred"; throttled and failed pages do not count
  pages?: Array<{
    backend: "Unique" | "MsGraph";
    query: string;            // KQL query or semantic search text
    mailbox?: string;
    folder?: string;
    status: "hasMore" | "deferred" | "complete" | "ceilingReached" | "throttled" | "failed" | "expired" | "accessRevoked";
    cursorId?: string;        // pass to fetch_next_search_pages: next page (hasMore), page not run yet (deferred) or retry (throttled, failed)
    retryAfterSeconds?: number; // throttled only
  }>;
  results?: Array<{
    uniqueContentId?: string;     // Unique KB content ID. Present for semantic-backend results only.
    isDraft: boolean;             // true when the message is an unsent draft; openEmailParams.bodyContentType is then "html"
    msGraphMessageId: string;     // Microsoft Graph message ID, the same as openEmailParams.id. Present for results of both backends.
    backend: "Unique" | "MsGraph"; // which backend returned this result
    folderId: string;              // internal folder ID — do not display to users
    title: string;                 // email subject, or "(no subject)"
    from: string;                  // sender email address
    receivedDateTime?: string | null; // ISO 8601
    text: string;                  // "## Semantically Matched Content" and/or "## Preview" — never the full body
    outlookWebLink: string;        // direct URL to open in Outlook Web — use as link target when non-empty
    sourceMailbox?: string | null; // mailbox this email belongs to
    openEmailParams: {             // pass directly to open_email without modification
      id: string;                  // live Graph message id, for results of both backends
      mailbox?: string;
      parentFolderId?: string;
      idIsImmutable?: boolean;
      bodyContentType?: "html";    // set only when isDraft is true; otherwise the body is plain text
      uniqueContentId?: string;    // semantic match: open_email also returns these chunks
      chunkIds?: string[];
    };
  }>;
}
```

**Page statuses:**

| Status | Meaning | Agent action |
|--------|---------|--------------|
| `hasMore` | Page delivered, more results exist | Call `fetch_next_search_pages` with `cursorId` |
| `deferred` | The request did not run because the response was full (150 results) | Call `fetch_next_search_pages` with `cursorId` |
| `complete` | The request returned everything it matched. A semantic search is also `complete` after its 4th page | — |
| `ceilingReached` | Stopped at 1,000 results (the Microsoft Graph `$search` limit) | Tell the user results are capped; narrow the search |
| `throttled` | Microsoft returned HTTP 429 after one automatic retry | Retry once with the same `cursorId` after `retryAfterSeconds`, then report partial results |
| `failed` | Temporary error (5xx, network), or a nextLink that cannot be followed. Without `cursorId` it cannot be retried | Retry once with the same `cursorId`, then report partial results |
| `expired` | Microsoft Graph no longer accepts the stored continuation, or served the first page again instead of the next one | Run the search again |
| `accessRevoked` | Access to the mailbox was lost since the search started | Do not retry |

The results are complete only when every page is `complete`. `hasMore: false` alone does not mean complete.

**Page sizes and fan-out:**

Each semantic entry is one request. Each KQL query runs once per full-access mailbox, and once per folder when `directories` is set (at most 10 folders per query), so one call can start dozens of Graph requests. Every one of them gets its own entry in `pages`; none is dropped.

One response holds at most 150 results (`maxResultsPerResponse`). Page sizes are shrunk to fit before anything is fetched, so nothing fetched is thrown away:

- Every query of a call gets an equal share: `floor(150 / (semantic queries + KQL queries))`. A semantic search asks for `min(50, share)` passages. The KQL queries pool what the semantic searches leave.
- The Graph requests split that pool equally, at least 5 each: `min(50, floor(pool / running))`, where `running = min(requests, floor(pool / 5))`. Requests that do not fit are `deferred`: they come back as cursors with that same page size and run when the agent follows them. Requests are taken round-robin across the queries, so deferral holds back the last mailboxes and folders of every query rather than whole queries.
- Examples: one query over six folders runs six requests of 25 (150 results). Three semantic searches and one KQL query over three mailboxes give 37 passages per semantic search and 13 emails per mailbox. Two queries over 30 mailboxes run 30 requests of 5 and defer 30.
- `fetch_next_search_pages` takes the cursors in the order passed while their page sizes add up to at most 150. The rest come back unchanged as `deferred`.
- The agent cannot choose page sizes; there is no `limit` parameter. A page holds at most 50 emails or passages.
- Semantic search ranks every passage in scope, so page 1 holds the most relevant passages and each next page less relevant ones; it never runs out on a real mailbox. A semantic request is therefore `complete` after 4 pages, or earlier when a page comes back empty.
- A semantic page often holds fewer passages while more exist: Unique splits the page size between a vector and a full-text search, pages each on its own and merges them. The same passage can come back on a later page from the other search; it is dropped there. A later page can still add new passages of an email returned earlier.
- Graph copies `$top` into the `@odata.nextLink`, and the nextLink is stored and followed exactly as Graph returned it. A shrunk first page therefore keeps its smaller size on later pages; the agent follows the cursor more times to get the rest.
- The agent picks the cursors to follow from `pages` (by `mailbox` and `folder`), or follows all of them when it cannot tell where the answer is.

**Usage notes:**

- Pass the `openEmailParams` object from a result directly to `open_email`. It addresses the live Microsoft Graph message for results of both backends. A draft sets `bodyContentType` to `"html"`; every other message is plain text. `uniqueContentId` and `chunkIds`, when present, make `open_email` also return the matched ingested passages.
- Targeted questions: up to 3 queries per backend, follow cursors only when the answer is not found yet. Overview or listing questions: one query per backend, then follow every cursor until `hasMore` is false.
- If `syncWarning` is present (Mode A only), display it to the user and call `sync_progress` to check ingestion status — results may be incomplete.
- If `searchNotes` is present, display it to the user after showing results.
- Well-known system folder names (`"Inbox"`, `"Sent Items"`, `"Drafts"`) can be used directly in `directories` — no need to call `list_mailboxes_and_directories` for those.
- For custom folders, call `list_mailboxes_and_directories` first to obtain folder IDs.

---

### `fetch_next_search_pages`

Fetch the next page of results, or retry a throttled or failed page, for searches started with `search_emails`.

**Available in:** Both modes

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `cursorIds` | string[] (1–20) | Yes | `cursorId` values copied from `pages` of a previous `search_emails` or `fetch_next_search_pages` response. |

**Return shape:** same as [`search_emails`](#return-shape-search_emails-and-fetch_next_search_pages).

**Usage notes:**

- One response holds at most 150 results. Cursors are fetched in the order passed until their page sizes would exceed that; the rest come back unchanged with status `deferred`.
- Cursors are stored server-side (`search_cursors` table) and scoped to the user. The agent only sees the id. Unknown ids, ids of another user, and ids older than 30 days are reported in `searchNotes`.
- Cursor rows are immutable: each page gets a new id, and following an id again returns the same page. A throttled or failed page keeps its id so it can be retried without skipping results.
- The same email can appear on pages of different requests; `msGraphMessageId` identifies it.
- With [sensitivity exclusions](../operator/configuration.md#Sensitivity-exclusions) set, excluded mail is dropped from each page after Graph returns it. A page can therefore come back with fewer results than its size, or none, and still carry a cursor. `searchNotes` says how many emails were withheld and under which labels.

---

### `open_email`

Retrieve the full content of an email by its ID returned from `search_emails` or `fetch_next_search_pages`. Search results only carry passages and previews, so this is how the agent reads an email's body.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `id` | string | Yes | Microsoft Graph message id. Use `openEmailParams.id`. |
| `mailbox` | email | No | Use `mailbox` from that object when present. With `DELEGATED_ACCESS_SCAN=disabled`, any mailbox other than the user's own is refused. |
| `parentFolderId` | string | No | Use `parentFolderId` from that object when present. Without it, a `mailbox` message is read from `/users/{mailbox}/messages/{id}`. |
| `idIsImmutable` | boolean | No | Use `idIsImmutable` from that object when present. |
| `bodyContentType` | `"text"` \| `"html"` | No | `"html"` when the message is a draft. Omit for plain text. |
| `uniqueContentId` | string | No | Ingested content id from a semantic match. When set, the matched chunks are returned in `chunks`. Offered only with `MCP_BACKEND=microsoft_graph_and_unique_api`, the only backend whose search returns it. |
| `chunkIds` | string[] | No | Ids of those matched chunks. Pass them through with `uniqueContentId`. Offered only with `MCP_BACKEND=microsoft_graph_and_unique_api`. |

**Return shape:**

```typescript
{
  success: boolean;
  status?: string;
  message?: string;
  title?: string;              // email subject, or "(no subject)"; absent when webLink is null
  webLink?: string | null;     // opens the email in Outlook on the web; null when no link could be built
  emailData?: {
    id: string;
    title: string;             // email subject, or "(no subject)"
    metadata: unknown | null;  // includes isDraft and attachments (name, size, isInline)
    text: string;              // live body. Plain text, or HTML when bodyContentType is "html"
    bodyContentType: "text" | "html";
    chunks?: string;           // matched ingested passages, including attachment text, when uniqueContentId was passed
  };
}
```

**Usage notes:**

- Always pass the `openEmailParams` object from a `search_emails` result directly as the tool input — do not construct these parameters manually and do not drop `uniqueContentId` or `chunkIds` (present only with `MCP_BACKEND=microsoft_graph_and_unique_api`). The tool reads the live message from Microsoft Graph. A draft's object sets `bodyContentType` to `"html"`, and `emailData.text` is then that HTML. Every other message is plain text.
- With `MCP_BACKEND=microsoft_graph_and_unique_api`, when `uniqueContentId` and `chunkIds` are set, `emailData.chunks` holds those matched ingested passages, including attachment text. The live body stays in `text`. If the ingested email cannot be read from Unique, or it was ingested again and none of the matched chunks remain, the body is still returned and `chunks` is left out.
- With `DELEGATED_ACCESS_SCAN=disabled` the server works with the signed-in user's own mailbox only. A `mailbox` other than the user's own email address or user principal name (compared case-insensitively) returns `success: false` with a message, before any Microsoft Graph call. See [Configuration — DELEGATED_ACCESS_SCAN](../operator/configuration.md#DELEGATED_ACCESS_SCAN).
- When Microsoft Graph answers 404 or 400 (the email was deleted or moved in Outlook, or the params come from an older search, such as a Unique content id), the tool returns `success: false` and a `message` telling the agent to run `search_emails` again.
- A message with a sensitivity excluded by [`EXCLUDED_SENSITIVITY_LABELS` or `EXCLUDED_LEGACY_SENSITIVITY`](../operator/configuration.md#Sensitivity-exclusions), or whose sensitivity cannot be read while one is set, returns `success: false` and a `message` naming the label as configured (its id, with a note that its name is not known, when it is configured by id; or saying it could not be read) and telling the agent the user can read the email in Outlook. No content of it is returned.
- `webLink` is the Outlook on the web link of the email. For a shared or delegated mailbox it is the classic OWA link built from the message RestId (see `BuildWebLinksCommand`), because the link Graph returns for those mailboxes does not always open. Link the subject to it when it is set; otherwise show the subject as plain text.
- The `text` field in `emailData` contains the full email body from Graph. This is distinct from the `text` field in search results, which contains only matched passages and/or a short preview.
- `metadata.isDraft` tells whether the message is an unsent draft. Read a draft with this tool before editing it with [`update_draft_email`](#update_draft_email), and edit `text`, not `chunks`. `metadata.attachments` lists the attachments (file name and `isInline`; inline ones are signature images and the like). [`remove_attachments_from_draft_email`](#remove_attachments_from_draft_email) skips inline ones unless `includeInline` is true.

---

## Draft Creation

### `draft_email`

Create a draft email in the connected Outlook mailbox. The draft is saved to the Drafts folder but **not sent** — the user must open it in Outlook and send manually.

Supports two modes selected by `recipientsData.type`:

- **`"draft"`** — fresh draft with explicit recipients (personal or shared mailbox)
- **`"reply"`** — reply-all draft for an existing email; Graph pre-fills all original recipients (personal or shared mailbox)

**Common input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `content` | string | Yes | Email body in Markdown. Paragraphs, bold, italic, lists, links, blockquotes, and inline code are supported. Raw HTML is escaped, not rendered. |
| `mailbox` | string (UPN) | No | Shared mailbox to create the draft in (e.g. `"support@company.com"`). Omit to use the signed-in user's own mailbox. With `DELEGATED_ACCESS_SCAN=disabled`, any mailbox other than the user's own is refused. |
| `attachments` | array | No | Files to attach |
| `attachments[].fileName` | string | Yes | File name including extension (e.g. `"report.pdf"`) |
| `attachments[].data` | string | Yes | File content URI. Two schemes supported (see below) |
| `recipientsData` | object | Yes | Discriminated union — see below |

**`recipientsData` — fresh draft (`type: "draft"`):**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `type` | `"draft"` | Yes | |
| `subject` | string | Yes | Subject line |
| `toRecipients` | array | Yes | Primary recipients |
| `toRecipients[].email` | string (email) | Yes | Recipient email address |
| `toRecipients[].name` | string | No | Recipient display name |
| `ccRecipients` | array | No | CC recipients (same shape as `toRecipients`) |

**`recipientsData` — reply-all draft (`type: "reply"`):**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `type` | `"reply"` | Yes | |
| `inReplyToMessageId` | string | Yes | `msGraphMessageId` from `search_emails` or `open_email`. Graph pre-fills all original recipients — do not pass `toRecipients` or `ccRecipients`. |

**Attachment data URI schemes:**

| Scheme | Format | Description |
|--------|--------|-------------|
| Unique KB | `unique://content/{contentId}` | File from the Unique knowledge base |
| Inline base64 | `data:[mediatype];base64,<data>` | Base64-encoded content with explicit MIME type |

!!! warning "Attachment scheme availability"
    The `unique://content/{contentId}` scheme only works when `UNIQUE_ATTACHMENTS=enabled` (the default) and `UNIQUE_SERVICE_AUTH_MODE=cluster_local`. With `UNIQUE_ATTACHMENTS=disabled` the tool does not offer it and fails such an attachment. In external auth mode the Unique ingestion service cannot resolve internal content URIs. Use the `data:[mediatype];base64,<data>` scheme instead.

**Return shape:**

```typescript
{
  success: boolean;
  message: string;
  draftId?: string;             // Microsoft message ID (present when success is true)
  idIsImmutable?: boolean;      // whether draftId is an immutable ID (true for reply drafts of an immutable id)
  webLink?: string;             // link to open draft in Outlook (present when success is true and Graph returned one)
  attachmentsFailed?: Array<{
    fileName: string;
    reason: string;
  }>;
}
```

**Usage notes:**

- Use `lookup_contacts` to resolve recipient email addresses before calling this tool.
- If attachments partially fail, the draft is still created and `draftId` is returned alongside the `attachmentsFailed` list.
- The `webLink` in the response opens the draft directly in Outlook Web.
- With `DELEGATED_ACCESS_SCAN=disabled` the server works with the signed-in user's own mailbox only. A `mailbox` other than the user's own email address or user principal name (compared case-insensitively) returns `success: false` with a message, before any Microsoft Graph call. See [Configuration — DELEGATED_ACCESS_SCAN](../operator/configuration.md#DELEGATED_ACCESS_SCAN).
- For shared mailbox reply drafts: in Outlook Web the reply appears in the **Drafts** folder rather than inline in the thread — this is expected Outlook Web behaviour. The draft sends correctly regardless. In Outlook desktop the reply appears and sends normally.

---

## Draft Editing

Available in both modes. These tools edit an unsent draft that already exists, whether it was created with `draft_email` or written by the user in Outlook. The agent finds a draft with [`search_emails`](#search_emails) restricted to the `Drafts` folder (results carry `isDraft: true`), then passes the draft's target fields to the edit tool. [`update_draft_email`](#update_draft_email) also needs the live HTML, which the agent reads with [`open_email`](#open_email).

All three tools take the same target fields:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `draftId` | string | Yes | Microsoft Graph message ID of the draft: `openEmailParams.id` from a `search_emails` result with `isDraft: true`, or the `draftId` returned by `draft_email`. |
| `idIsImmutable` | boolean | No | `openEmailParams.idIsImmutable` from the search result, or the `idIsImmutable` returned by `draft_email`. |
| `mailbox` | string (UPN) | No | Shared mailbox that holds the draft (`openEmailParams.mailbox` when set). Omit for the signed-in user's own mailbox. With `DELEGATED_ACCESS_SCAN=disabled`, any mailbox other than the user's own is refused. |
| `parentFolderId` | string | No | `openEmailParams.parentFolderId` from the search result when set. Without it, a `mailbox` draft is reached through `/users/{mailbox}/messages/{id}`, which Microsoft Graph refuses when access to the shared mailbox is granted per folder. With it, every request goes through `/users/{mailbox}/mailFolders/{parentFolderId}/messages/{id}`. |

Before changing anything, every tool reads the message from Microsoft Graph and refuses — leaving it untouched — when it is no longer a draft (for example because it was already sent) or cannot be read.

With `DELEGATED_ACCESS_SCAN=disabled` the server works with the signed-in user's own mailbox only. A `mailbox` other than the user's own email address or user principal name (compared case-insensitively) returns `success: false` with a message, before any Microsoft Graph call. See [Configuration — DELEGATED_ACCESS_SCAN](../operator/configuration.md#DELEGATED_ACCESS_SCAN).

### `update_draft_email`

Edit the subject, body, and recipients of an existing draft.

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `subject` | string | No | Replacement subject. Omit to keep it. |
| `content` | string | No | Replacement HTML body, stored unchanged. It replaces the **whole** body, including styles, tables, the signature, the quoted thread, and `cid:` images. Omit to keep it. |
| `toRecipients` | array | No | Replacement To list (at least one entry). Replaces the whole list. Omit to keep it. |
| `ccRecipients` | array | No | Replacement CC list. Replaces the whole list; an empty array removes every CC recipient. Omit to keep it. |

At least one of `subject`, `content`, `toRecipients`, or `ccRecipients` is required. Only the fields passed are sent to Graph, as a `PATCH` on the draft's message path: `/me/messages/{id}`, `/users/{mailbox}/messages/{id}` or `/users/{mailbox}/mailFolders/{parentFolderId}/messages/{id}`, as the target fields select.

**Return shape:**

```typescript
{
  success: boolean;
  message: string;
  draftId?: string;   // present when success is true
  webLink?: string;   // link to open the draft in Outlook
}
```

**Usage notes:**

- Because `content` replaces the whole body, the agent reads the draft with `open_email` (`openEmailParams` sets `bodyContentType` to `"html"`, so `text` is HTML) and edits that HTML, keeping everything the user did not ask to change. `chunks` are matched passages, not the body to write back. The server does not convert Markdown. A body written from scratch drops fonts, tables, the HTML signature, the quoted thread, and inline images.
- A draft created earlier in the conversation is opened as `{ id: draftId, idIsImmutable, bodyContentType: "html" }`, with the values `draft_email` returned and the `mailbox` passed to it, rather than through search.
- This tool does not touch attachments.

### `add_attachments_to_draft_email`

Attach files to an existing draft. The files already on the draft stay.

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `attachments` | array | Yes | Files to attach. Same `fileName` / `data` shape and URI schemes as `draft_email`. |

**Return shape:**

```typescript
{
  success: boolean;   // true when at least one attachment was added
  message: string;
  attachmentsFailed?: Array<{ fileName: string; reason: string }>;
}
```

**Usage notes:**

- Adding a file whose name is already on the draft attaches a second copy. To replace a file, remove the old one first.
- The `unique://content/{contentId}` scheme has the same availability restriction as in `draft_email`.

### `remove_attachments_from_draft_email`

Remove attachments from an existing draft, by file name.

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `fileNames` | string[] | Yes | File names to remove, as listed in `metadata.attachments` from `open_email`. Matching ignores case. Inline attachments (`isInline: true`) are skipped. |
| `includeInline` | boolean | No | Set true only when the user explicitly asked to remove an inline image. Otherwise those attachments stay, because the body still references them. |

**Confirmation:** the user is asked to confirm the removal in an MCP elicitation prompt that names the draft and the files, because a removed attachment cannot be restored. If the user declines, or the client cannot show the prompt, nothing is removed. No tool parameter skips the prompt; only a client that already had the user approve the call can, as described in [Confirmation](#Confirmation). After the user accepts, the tool reads the draft again and removes nothing if it is no longer a draft, because the prompt can stay open long enough for the user to send it from Outlook.

If a requested name is not on the draft, nothing is removed and the response lists the draft's actual attachment names. A name that matches only an inline image is left in place unless `includeInline` is true, and the response says so. `success` is true only when every requested attachment was removed.

**Return shape:**

```typescript
{
  success: boolean;   // true when every requested attachment was removed
  message: string;
  removed?: string[];
  failed?: Array<{ fileName: string; reason: string }>;
}
```

---

## Contact Lookup

### `lookup_contacts`

Search for contacts by name across the Microsoft People API and the connected inbox. Use this to resolve recipient addresses before creating a draft.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `name` | string (min 2 chars) | Yes | Name or partial name to search for |

**Return shape:**

```typescript
{
  contacts: Array<{
    name: string;
    email: string;
    source: "people_api" | "inbox";
    similarityScore: number;
  }>;
  message?: string;
}
```

**Usage notes:**

- Results come from two sources: the Microsoft People API (colleagues, frequent contacts) and emails found in the synced inbox.
- `similarityScore` ranks results by name similarity — use this to surface the best match.

---

## Mailbox Utilities

These tools return metadata needed to build filters for `search_emails`. They do not manage or modify mailbox data.

### `list_categories`

List all Outlook mail categories available for the user.

**Input parameters:** None

**Return shape:**

```typescript
{
  success: boolean;
  message: string;
  status?: string;
  categories?: string[];        // category display names
  count?: number;
}
```

**Usage notes:**

- Category names returned here can be passed to the `categories` filter in `search_emails`.

---

### `list_mailboxes_and_directories`

List all Outlook mailboxes and their folder trees available to the user. With `DELEGATED_ACCESS_SCAN=disabled` only the user's own mailbox is listed, and search covers only that mailbox.

**Available in:** Both modes

**Input parameters:** None

**Return shape:**

```typescript
{
  success: boolean;
  message: string;
  status?: string;
  mailboxes?: Array<{
    email: string | null;
    displayName: string | null;
    isOwn: boolean;            // true for the user's own primary mailbox
    folders: Array<{
      id: string;              // pass to directories filter in search_emails
      displayName: string;
      children: Array<...>;    // recursive — same shape
    }>;
  }>;
}
```

**Usage notes:**

- Folder `id` values can be passed to the `directories` filter in `search_emails` to narrow results to a specific folder.
- The folder tree is synced from Microsoft Graph and reflects the user's current mailbox structure. Calling this tool syncs the caller's folder tree first, in both modes.
- Folder filtering via `directories` works in both modes. In Mode B it narrows each KQL query in `msGraphKeywordSearchQueries` to the listed folders.
- Well-known system folder names (`"Inbox"`, `"Sent Items"`, `"Drafts"`, etc.) can be used directly in `search_emails` without calling this tool first.
- When `DELEGATED_ACCESS_SCAN` is enabled, the `mailboxes` array includes delegated mailboxes alongside the user's own mailbox. The `isOwn` field is `true` for the user's primary mailbox and `false` for delegated ones. Folder IDs from delegated mailboxes can be passed to the `directories` condition in `search_emails` to narrow results to a specific folder in a delegated mailbox.

---

## Subscription Management

!!! note "Mode A (`microsoft_graph_and_unique_api`) only"
    `verify_inbox_connection`, `reconnect_inbox`, and `delete_inbox_data` are only available when `MCP_BACKEND=microsoft_graph_and_unique_api`. They cannot be listed in `MCP_TOOLS` in `microsoft_graph` mode because no webhook subscriptions are created.

### `verify_inbox_connection`

Check the status of the inbox connection and Microsoft Graph webhook subscription.

**Input parameters:** None

**Return shape:**

```typescript
{
  status: "active" | "expiring_soon" | "expired" | "not_configured";
  message: string;
  subscription: {
    id: string;
    expiresAt: string;
    minutesUntilExpiration: number;
    createdAt: string;
    updatedAt: string;
  } | null;
}
```

| Status | Meaning | Action |
|--------|---------|--------|
| `active` | Subscription is valid | None required |
| `expiring_soon` | Expires within 15 minutes | Renewal is automatic; no action needed |
| `expired` | Subscription has lapsed | Call `reconnect_inbox` |
| `not_configured` | No subscription exists | Call `reconnect_inbox` |

---

### `reconnect_inbox`

Re-establish the Microsoft Outlook inbox subscription when expired or not configured.

**Input parameters:** None

**Return shape:**

```typescript
{
  success: boolean;
  message: string;
  subscription: {
    id: string;
    expiresAt: string;
    minutesUntilExpiration: number;
    status: "created" | "already_active" | "expiring_soon";
  } | null;
}
```

**Usage notes:**

- Safe to call even if a subscription already exists — it will return `already_active` without creating a duplicate.
- When a new subscription is created (status: `created`), a full sync is triggered automatically. If the subscription is `already_active` or `expiring_soon`, no full sync is triggered.

---

### `delete_inbox_data`

Permanently delete all synced email data from Unique and cancel the Microsoft Graph subscription. This stops future email ingestion and removes all previously ingested email content for your inbox from the Unique knowledge base.

**Input parameters:** None

**Return shape:**

```typescript
{
  success: boolean;
  message: string;
  subscription: {
    id: string;
    status: "removed" | "not_found";
  } | null;
}
```

**Usage notes:**

- This is a destructive operation: all previously ingested email content for the user is permanently removed from the Unique knowledge base, and no new emails will be ingested.
- To resume ingestion after deletion, call `reconnect_inbox`.

---

## Sync Monitoring

!!! note "Mode A (`microsoft_graph_and_unique_api`) only"
    `sync_progress` is only available when `MCP_BACKEND=microsoft_graph_and_unique_api`. There is no sync pipeline in `microsoft_graph` mode.

### `sync_progress`

Check the current state of the full email sync and live catch-up pipeline. Call this after a `syncWarning` is returned by `search_emails`, or to monitor initial sync progress after connecting.

**Input parameters:** None

**Return shape:**

```typescript
{
  state: "error" | "running" | "finished";
  message: string;
  userEmail: string;
  syncStats?: {
    fullSyncState: "ready" | "running" | "waiting-for-ingestion" | "paused" | "failed";
    liveCatchUpState: "ready" | "running" | "failed";
    runAt: string | null;           // last completion time
    startedAt: string | null;       // last start time
    expectedTotal: number | null;   // total emails at sync start
    skippedMessages: number;        // filtered out by inbox filters
    scheduledForIngestion: number;  // successfully uploaded
    failedToUploadForIngestion: number;
    filters: {
      retentionWindowInDays: number;
      ignoredBefore: string;       // ISO 8601 UTC cutoff — emails before this date are excluded
      ignoredSenders: string[];
      ignoredContents: string[];
    };
    dateWindow: {
      newestReceivedEmailDateTime: string | null;
      oldestReceivedEmailDateTime: string | null;
      newestLastModifiedDateTime: string | null;
    };
  } | null;
  ingestionStats?: {
    failed: number;
    finished: number;
    inProgress: number;
  } | { state: "error" } | null;
  debugData?: {                   // only present when MCP_DEBUG_MODE=enabled
    providerUserId: string;
    userProfileId: string;
    subscriptionId: string;
  } | null;
}
```

**Usage notes:**

- `state: "running"` means the full sync is actively fetching and uploading. Search results will be partial until `state: "finished"`.
- `scheduledForIngestion` counts emails uploaded to Unique; `ingestionStats.finished` counts those confirmed processed by the knowledge base.
- `failedToUploadForIngestion` emails were skipped after retries — check operator logs for details.
- `syncStats.liveCatchUpState: "failed"` indicates the live catch-up pipeline stalled. Recovery is automatic — the `INGESTION_LIVE_CATCHUP_RECOVERY_CRON` scheduler resets it within 5 minutes. No user-callable tool exists for this outside `MCP_DEBUG_MODE`; users should wait and operators can monitor pod logs.

---

## Debug-Mode Tools

The following tools are only available when `MCP_DEBUG_MODE=enabled` is set in the server configuration and the tool is listed in `MCP_TOOLS`. They are intended for operators diagnosing sync issues, not for end users.

!!! note "Mode A (`microsoft_graph_and_unique_api`) only"
    These tools are only available when `MCP_BACKEND=microsoft_graph_and_unique_api` AND `MCP_DEBUG_MODE=enabled`, and only when listed in `MCP_TOOLS`.

### `run_full_sync`

Trigger a full re-sync of the Outlook mailbox into the knowledge base. Skips if a sync was run recently.

**Input parameters:** None

**Return shape:** `{ success: boolean; message: string }`

**Usage notes:** Use `sync_progress` to monitor progress after triggering.

---

### `pause_full_sync`

Pause an in-progress full sync. The current batch finishes before the sync stops.

**Input parameters:** None

**Return shape:** `{ success: boolean; message: string }`

**Usage notes:** Use `resume_full_sync` to continue from where the sync paused.

---

### `resume_full_sync`

Resume a paused full sync from the point it was paused.

**Input parameters:** None

**Return shape:** `{ success: boolean; message: string }`

---

### `restart_full_sync`

Restart the full sync from scratch, discarding all previous progress.

**Input parameters:** None

**Return shape:** `{ success: boolean; message: string; version?: string }`

**Usage notes:** This is destructive — all sync progress counters and the next-page cursor are reset. Use only when recovering from a corrupted sync state.

---

### `admin_ops`

Run a diagnostic on the caller's own mailbox. Its description tells the AI assistant not to call it; an operator calls it directly.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `tool` | object | Yes | The operation: `{ type: "sync_diagnostics", params: {} }` or `{ type: "search_recall_check", params: { cases } }` |

- **`sync_diagnostics`** compares the messages in Microsoft Graph with the files ingested into the Unique knowledge base. It returns `messageIdsSkippedBecauseOfFilters`, `messageIdsFoundInMicrosoftButNotFoundInUnique` and `messageIdsFoundInUniqueButNotFoundInMicrosoft`.
- **`search_recall_check`** takes 1 to 20 `cases`, each `{ id, graphFilter?, graphSearch?, search }`. For each case it lists the messages Microsoft Graph returns for `graphFilter` or `graphSearch`, runs `search` as `search_emails` would, and reports which Graph messages the search missed. Each result has `id`, `checkStatus` (`success` or `failure`), `accuracy`, `stats` (`graphEmailsCount`, `searchEmailsCount`, `missedEmailsCount`, `foundEmailsCount`) and, on failure, `missedMessages` with whether each missed message exists in Unique and its ingestion state.

**Usage notes:** Read-only. Both operations read the user's mailbox and the Unique knowledge base.

---

## Confirmation

`create_event`, `update_event`, `cancel_event`, and `remove_attachments_from_draft_email` ask the user to confirm in an MCP elicitation prompt, and declare it with `_meta["unique.app/mcp-server/asks-confirmation"] = true` on their tool definition. A client that already had the user approve the call, as MCP Hub does, sends `_meta["unique.app/mcp-server/skip-confirmation"] = true` on `tools/call`, and the tool acts without a second prompt. Any other value, or no key, means the tool asks. The key travels in the call's `_meta`, which the model cannot set.

When the prompt is skipped, the tool acts only on what the call names exactly. For one date of a recurring meeting, `update_event` and `cancel_event` then need `applyTo`. Without it they change nothing and return the question, this occurrence or the entire series, for the agent to ask in chat. A client that cannot show a prompt and does not send the key gets nothing changed.

---

## Calendar

**Available in:** Both modes, only for the calendar tools listed in `MCP_TOOLS`. Live Graph query-through — no calendar ingest, webhooks, or calendar tables. Shared-mailbox **profiles** never call these tools.

`respond_to_invite` notifies the organizer immediately — there is no confirmation prompt. `create_event`, `update_event`, and `cancel_event` notify other people after in-chat confirmation. There is no draft state. Confirmation is Accept / Decline on the prompt — there is no extra checkbox. For a recurring `update_event` or `cancel_event`, the prompt also asks this occurrence or the entire series, unless the call passed `applyTo`. `cancel_event` notifies attendees; it is not a silent delete. See [Confirmation](#Confirmation).

If a calendar tool returns `consentRequired: true`, Graph denied calendar permission on the signed-in user's own mailbox (usually missing `Calendars.ReadWrite.Shared`). Ask the user to reconnect Outlook so they run Microsoft OAuth again. Do not call `reconnect_inbox` — that only renews the mail webhook. Do not send them to `/auth/authorize` — that is the MCP OAuth start URL for clients, not a user reconnect. See [Configuration — Calendar tools](../operator/configuration.md#Calendar-tools) and [Permissions](./permissions.md).

Do not display `calendarRef`, `eventRef`, `calendarId`, or `eventId`. Pass `calendarRef` (from `list_calendars`) and `eventRef` (from `search_calendar_events`) through unchanged — never assemble one from parts.

### ID namespaces

Graph calendar and event IDs belong to **one mailbox**. Every calendar path is rooted at `/me`, which the delegated token resolves to the signed-in user, so all ids these tools hand out come from `/me/calendars` and resolve back under `/me/calendars`.

That includes calendars somebody shared with the user: Graph stores an accepted share as a local copy in the recipient's own mailbox, so it lists and resolves under `/me` like any other calendar. There is no mailbox to carry alongside the id — the token already names it, which is why `calendarRef` and `eventRef` hold ids only.

`ownerEmail` / `ownerName` are display and filtering — who the calendar belongs to. They are not routing, and a calendar with `isOwn: false` is still read under `/me`.

### `list_calendars`

List Outlook calendars the signed-in user can access: their own, and calendars shared with them that they accepted.

**Input parameters:** None

**Return shape:**

```typescript
{
  success: boolean;
  message: string;
  calendars?: Array<{
    calendarRef: { calendarId: string }; // pass through unchanged; never display
    name: string;
    ownerEmail: string | null;  // SMTP of the owner; on isOwn true this is the signed-in user
    ownerName: string | null;
    isOwn: boolean;             // false when the calendar is shared with the user
    isDefaultCalendar: boolean; // true for the mailbox's primary calendar
    canEdit: boolean;
    canViewPrivateItems: boolean;
  }>;
  consentRequired?: true;
}
```

**Usage notes:**

- Primary calendars are listed first. Holiday and birthday calendars appear too — skip those by name.
- Shared calendars have `isOwn: false` and `isDefaultCalendar: false` and still hold meetings. Do not skip every `isDefaultCalendar: false` calendar.
- For meetings between people, pass every `isDefaultCalendar: true` `calendarRef` and every `isOwn: false` `calendarRef` to `search_calendar_events`.
- `ownerEmail` on a calendar with `isOwn: true` is the signed-in user SMTP — use it in `check_availability` and `suggest_meeting_times` `attendees` when they want to attend.

---

### `search_calendar_events`

Search events in a time window across calendars returned by `list_calendars`. Each result includes the full plain-text body; there is no second tool to open an event.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `calendars` | array of `calendarRef` (1–50) | Yes | From `list_calendars`. Pass each `calendarRef` through unchanged. Never assemble one from a calendar id you did not get from `list_calendars`. |
| `dateRange` | object | Yes | Prefer `rangeType: "relative"` with a documented range. Absolute `startDateTime` / `endDateTime` must include a timezone offset (`Z` or `±HH:MM`). |
| `attendees` | email[] (max 10) | No | Every listed SMTP must be on the event (organizer or attendee). Exact whole-address match — resolve a name with `lookup_contacts` first. |
| `subject` | `{ startsWith }` or `{ contains }` | No | Exactly one form. Prefer `contains` unless you know how the title begins. |
| `categories` | string[] (max 10) | No | Every listed Outlook category must be on the event. Omit rather than guess. |

Relative `dateRange.range` values: `today`, `tomorrow`, `yesterday`, `thisWeek`, `nextWeek`, `lastWeek`, `thisMonth`, `nextMonth`, `lastMonth`, `thisYear`, `nextYear`, `lastYear`, `next7Days`, `next30Days`, `next90Days`, `past7Days`, `past30Days`. Weeks start Monday. `today` is the whole mailbox-local day (including meetings that already happened).

**Which filters Graph evaluates**

Results are capped. Where a filter runs relative to that cap decides what an empty result proves.

| Filter | Where | Why |
|---|---|---|
| `subject.startsWith` / `subject.contains` | Graph | Narrows **before** the cap. Everything returned is a real match; `searchNotes` reports when more exist. |
| `attendees` | in-process | Graph cannot filter into attendee email addresses. Applied **after** the cap, on what Graph already returned. |
| `categories` | in-process | Graph cannot express the AND of several categories. Applied **after** the cap. |
| window | Graph | Required `startDateTime` / `endDateTime`. |

`attendees` and `categories` are AND filters: every named person or category has to be on the event. An empty result from those filters does not prove the meeting does not exist — matching events may sit outside the fetched set. When `searchNotes` reports a cap, say the answer may be incomplete and offer a narrower window.

**Return shape:**

```typescript
{
  success: boolean;
  message: string;
  events?: Array<{
    title: string;                // subject, or "(no subject)"
    subject: string | null;
    body: string;                 // plain-text agenda; may be truncated — see bodyTruncated
    bodyTruncated: boolean;
    start: { dateTime: string; timeZone: string };
    end: { dateTime: string; timeZone: string };
    location: string | null;
    joinUrl: string | null;       // Teams URL when present; never invent one
    attendees: Array<{ name: string | null; email: string | null; response: string | null; type: string | null }>;
    organizerName: string | null;
    organizerEmail: string | null;
    isCancelled: boolean;
    isAllDay: boolean;
    isPrivate: boolean;
    sensitivity: string | null;   // normal, personal, private, confidential
    categories: string[];
    recurrence: string | null;
    seriesMasterId: string | null; // never display
    type: string | null;          // singleInstance, occurrence, exception, seriesMaster
    showAs: string | null;        // free, tentative, busy, oof, workingElsewhere, unknown
    webLink: string | null;       // the only user-facing URL besides joinUrl
    calendarName: string;
    eventRef: { eventId: string; calendarId: string }; // never display
  }>;
  searchNotes?: string[];         // display after the results
  resolvedWindow?: {
    startDateTime: string;
    endDateTime: string;
    timeZone: string;
    serverCurrentDateTime: string;
    interpretation: string;
  };
  consentRequired?: true;
}
```

**Usage notes:**

- Call `list_calendars` first. Skip holiday and birthday calendars by name.
- If a relative range was used, state `resolvedWindow.interpretation` in the answer.
- Use `webLink` when present; do not invent Outlook URLs.
- Do not use `today` for "when is my next meeting" — that window includes the whole day, so it can return a meeting that already happened. Use `next7Days` (starts now).

---

### `check_availability`

Free/busy for people, distribution lists, or rooms via Graph `getSchedule`. Only `attendees` are checked (at most 20). Include the signed-in user when they want to attend; get their SMTP from `list_calendars` `ownerEmail` on a calendar with `isOwn: true` (prefer `isDefaultCalendar: true`).

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `attendees` | email[] (1–20) | Yes | SMTP addresses to check. |
| `dateRange` | object | Yes | Prefer relative. Must be shorter than 62 days. `thisYear`, `nextYear`, `lastYear`, and `next90Days` are rejected. |
| `intervalMinutes` | integer (5–1440) | No | Length of each availability slot. Default 30. |

**Usage notes:**

- `busyBlocks` are decoded from `availabilityView` (free slots omitted).
- Subject and location on `items` appear only with detail-level permission; private items are redacted.
- Graph error 5006 is returned as a narrow-the-range message (more than 1000 calendar entries in a slot).
- If a relative range was used, state `resolvedWindow.interpretation`.

---

### `suggest_meeting_times`

Ranked free slots via Graph `findMeetingTimes`. Always runs as the signed-in user (the organizer). Include them in `attendees` when they want to attend; omit `attendees` for organizer-only.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `attendees` | email[] | No | People who must be free. |
| `dateRange` | object | Yes | Future window. Prefer relative (`today`, `tomorrow`, `thisWeek`, `nextWeek`, `next7Days`). Must be shorter than 62 days. Past-only ranges are rejected. |
| `durationMinutes` | integer (5–1440) | No | Default 30. |
| `maxCandidates` | integer (1–20) | No | Default 5. |
| `activityDomain` | `"work"` \| `"personal"` \| `"unrestricted"` | No | Default `work` (signed-in user working hours). |
| `isOrganizerOptional` | boolean | No | Default false. |
| `minimumAttendeePercentage` | number (0–100) | No | Default 50. |

**Usage notes:**

- If `emptySuggestionsReason` is present, explain it and suggest widening the window. Do not invent slots.

---

### `respond_to_invite`

Accept, tentatively accept, or decline an invitation. Pass `eventRef` from `search_calendar_events` unchanged. The organizer is notified immediately; there is no confirmation prompt.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `eventRef` | object | Yes | From `search_calendar_events`. Never display it. |
| `response` | `"accept"` \| `"tentativelyAccept"` \| `"decline"` | Yes | Sent immediately. |
| `comment` | string | No | Optional note included with the response. |

---

### `create_event`

Create an event. There is no draft — if attendees are included, invitations are sent immediately after the user confirms.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `subject` | string | Yes | Event title. |
| `startDateTime` | string | Yes | Inclusive start with timezone offset, e.g. `2026-08-26T09:00:00+02:00`. |
| `endDateTime` | string | Yes | Exclusive end with timezone offset. Must be after `startDateTime`. |
| `attendees` | email[] (max 20) | No | Required attendees. Omit for an appointment with no invitations. |
| `location` | string | No | Location display name. |
| `body` | string | No | Agenda as HTML, sent to Outlook unchanged. Use `<p>`, `<br>`, `<strong>`, `<em>`, lists, and links. Fragment only — no document wrappers and no Teams join section. |
| `isOnlineMeeting` | boolean | No | If true, create a Teams meeting and return a join URL. |
| `calendarRef` | object | No | From `list_calendars`. Omit to use the signed-in user default calendar. |
| `transactionId` | string (max 32) | No | Idempotency key. Reuse the same value if this create is retried. |

**Usage notes:**

- All-day events are not supported yet.
- The confirmation names the destination calendar by owner, not mailbox. The user confirms with Accept / Decline on the prompt.
- `canEdit` must be true on the chosen calendar.
- `body` is HTML sent to Graph unchanged (`contentType: HTML`). Do not write Markdown. Graph appends the Teams join HTML when `isOnlineMeeting` is true.

---

### `update_event`

Change an existing event. Pass `eventRef` from `search_calendar_events` unchanged. Attendees are notified immediately after confirmation. For one date of a recurring meeting, `applyTo` names this occurrence or the whole series; without it, the user chooses in the prompt.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `eventRef` | object | Yes | From `search_calendar_events`. |
| `subject` | string | No | Replacement title. |
| `startDateTime` / `endDateTime` | string | No | Replacement times with timezone offset. |
| `attendees` | email[] (max 20) | No | Replaces the entire attendee list. An empty list removes every attendee. |
| `location` | string | No | Replacement location. |
| `body` | string | No | Replacement agenda as HTML, sent to Outlook unchanged. Fragment only. Do not include the Teams join section. Omit to leave the body unchanged. |
| `isOnlineMeeting` | `true` | No | Add a Teams meeting. Omit to leave unchanged. |
| `applyTo` | `"thisOccurrence"` \| `"entireSeries"` | No | For one date of a recurring meeting, only when the user said which. Omit to let the user choose in the prompt. Ignored for a single event or a series master. |

At least one field besides `eventRef` and `applyTo` must be set.

A Teams meeting body is an HTML document Graph already owns. Inside `<body>` the user agenda comes first, then Microsoft's insert: a gray underscore rule, a `div.me-email-text` block (Join Microsoft Teams Meeting link, dial-in, conference ID, Local numbers / Reset PIN / Learn more / Meeting options), and a closing underscore rule. Updating `body` writes the agent's HTML into the user-agenda region only; the Microsoft block is not rewritten, and the agent's HTML is not converted or escaped.

---

### `cancel_event`

Cancel an event and notify attendees. This is not a silent delete. Only the organizer can cancel. Pass `eventRef` unchanged. For one date of a recurring meeting, `applyTo` names this occurrence or the whole series; without it, the user chooses in the prompt.

**Input parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `eventRef` | object | Yes | From `search_calendar_events`. |
| `comment` | string | No | Optional note included on the cancellation. |
| `applyTo` | `"thisOccurrence"` \| `"entireSeries"` | No | For one date of a recurring meeting, only when the user said which. Omit to let the user choose in the prompt. Ignored for a single event or a series master. |

---

### Example prompts

These are user prompts. The assistant should use the named tools and never show internal IDs.

#### What meetings do I have next week?

> What meetings do I have next week?

Use `list_calendars`, then `search_calendar_events` with `dateRange.rangeType: relative` and `range: nextWeek`. Weeks start Monday. State `resolvedWindow.interpretation` in the answer. Show subject, start/end (with timezone), attendees and their response, location and/or Teams `joinUrl`, and the agenda from `body`. Use `webLink` when present; do not invent Outlook URLs.

#### When is my next meeting with XY?

> When is my next meeting with Alex Rivera?

Resolve the name with `lookup_contacts` first. Then `search_calendar_events` with `dateRange.rangeType: relative`, `range: next7Days` (starts now), and `attendees: ['alex.rivera@…']`. Answer with the soonest hit: when, where / join URL, and who else is on it. Widen the range only if that window is empty. Do not use `today` for this question.

#### Create a meeting invite for XY

> Create a 30-minute invite for Alex Rivera tomorrow at 10:00, subject Sync, Teams meeting.

1. Optional: `suggest_meeting_times` or `check_availability` if the time is not already agreed.
2. `create_event` with offset-bearing `startDateTime` / `endDateTime`, `attendees: ["alex@example.com"]`, `isOnlineMeeting: true` if they asked for Teams.
3. The user must confirm. Invitations are sent immediately; there is no draft. If the create is retried, reuse `transactionId`.

Shared-calendar create: `list_calendars`, then pass that `calendarRef` unchanged. The confirmation names the destination by owner, not mailbox.

---

## Related Documentation

- [Full Sync](./flows.md#Full-Sync:-Historical-Email-Ingestion) - Full sync mechanics and states
- [Live Catch-Up](./flows.md#Live-Catch-Up:-Webhook-Driven-Email-Ingestion) - Webhook-driven real-time ingestion
- [Flows](./flows.md) - Sequence diagrams for OAuth, sync, and draft creation flows
- [Permissions](./permissions.md) - Microsoft Graph permissions required by these tools
- [Features — Calendar](./features.md#Calendar) - What is supported, what is not
- [Configuration — Calendar tools](../operator/configuration.md#Calendar-tools) - Operator enablement and re-consent
