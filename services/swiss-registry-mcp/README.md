# swiss-registry-mcp

Serves two Swiss sources over streamable HTTP with optional Zitadel sign-in: the commercial
register through [Zefix](https://www.zefix.ch), and a company's notices in the Swiss Official
Gazette of Commerce (SHAB/SOGC).
The Zefix tools are ported from
[`mcp-server-zefix`](https://github.com/johnphilipp/mcp-server-zefix) (MIT): see
[`NOTICE.md`](NOTICE.md).

## Tools

| Tool | What it returns |
|---|---|
| `search_companies` | One page of companies by name, UID or CH-ID, legal form and canton, with `has_more`, and `total` once no more match (null when Zefix's 500-row limit ends paging with matches left) |
| `get_company_by_uid` | A company's entry: status, seat, address, legal form, purpose, auditors, takeovers, earlier names, head office and branches |
| `get_company_by_chid` | The same, by CH-ID |
| `get_company_structure` | The head office and one page of branches with their addresses, from the UID of either |
| `list_legal_forms` | Every legal form with the id `search_companies` filters by |
| `list_company_publications` | One page of a company's SHAB notices by UID, newest first: date, number, id, kind (sub-rubric) and title, with `total` and `has_more`. `page_size` 1 to 25, default 10 |
| `get_company_publication` | One notice's text from `offset`, `max_chars` 1 to 10,000 (default 4,000) per call, with `total_chars` and `next_offset` (null at the end), the journal number and date, and the nominal and paid-in capital when the notice records them |

Every tool that names a legal form takes `language` (`de`, `fr`, `it`, `en`) for it, and
`list_company_publications` takes it for the titles. Every list in a company's entry stops at 20
and says how many there are.

Zefix's public data holds no share capital, no canton and no board members. The cantonal register
excerpt, which `register_excerpt_url` links to, has the board and the signatories. A SHAB notice
states the capital and the board changes it records.

## The public Zefix API

`https://www.zefix.ch/ZefixREST/api/v1` is the API the zefix.ch website calls. It takes no
credentials and is not documented, so it may change without notice. What it does that a reader
would not guess:

- It ignores a search's `offset`. The MCP asks for `offset + limit` rows and cuts the page from
  them, so `offset + limit` stops at 500.
- It does not count the matches. `total` is only given once `has_more` is false.
- It answers 404 to a search with no match, which the MCP reads as an empty page.
- It filters by register office, not by canton. Valais has three offices.
- It has served our own `User-Agent`, the service's name and version. Should it start
  refusing non-browser clients, the fallback is the official API below, not a spoofed browser.

The official API, `https://www.zefix.admin.ch/ZefixPublicREST/api/v1`, needs credentials from
zefix@bj.admin.ch and names its fields differently. It also carries the capital and the canton.
The MCP does not call it.

## The public SHAB API

`https://amtsblattportal.ch/api/v1` takes no credentials. The MCP calls two routes:
`GET /publications`, always with `publicationStates=PUBLISHED` (without it the API answers 401)
and `tenant=shab`, filtered by `uids`, and `GET /publications/{id}/xml`, whose path is built from
a UUID only. It answers 400 to a page that reaches past its first 10,000 rows, so the MCP
refuses a `page` where `(page + 1) * page_size` passes 10,000. The notice body is XML, parsed
with `defusedxml`. Only commercial register notices carry a prose text; any other notice reads as
its values, one `path: value` per line.

Both tools are bounded because a company's whole history is large: a client refuses the 1.76 MB
that a company with a long history comes to in one result, and one notice runs to 124,000
characters.

## Data sources and terms

Every result carries a `source` line that names where its data comes from:

- Zefix (Swiss Federal Office of Justice). Its data has no legal effect: only the certified
  register extract and the SHAB publication are binding.
- SHAB on amtsblattportal.ch. A result is not an official publication. Each notice also carries
  `pdf_url`, `GET /publications/{id}/pdf`, the signed PDF that is the binding form.

The MCP stores no notice and no company data. Only the list of legal forms is cached, in memory.
Open terms questions, such as passing on the portal operator's quality remarks, are tracked internally.

## Configuration

| Variable | Default | |
|---|---|---|
| `ZEFIX_API_URL` | `https://www.zefix.ch/ZefixREST/api/v1` | The only host the MCP calls. It follows no redirect |
| `ZEFIX_TIMEOUT_SECONDS` | `30` | Each phase of one attempt: connect, each read, write, a free connection |
| `ZEFIX_TOTAL_TIMEOUT_SECONDS` | `45` | One request with all its retries. The legal forms get at most 10 s, and a search or detail then answers without their names |
| `ZEFIX_RETRY_*` | shared defaults; the chart sets 3 attempts and 10 s | Retries on 429 and 503. The search is a POST, so it is retried on 429 only |
| `SHAB_API_URL` | `https://amtsblattportal.ch/api/v1` | It follows no redirect either |
| `SHAB_TIMEOUT_SECONDS` | `30` | |
| `SHAB_TOTAL_TIMEOUT_SECONDS` | `45` | One request with all its retries |
| `SHAB_RETRY_*` | shared defaults; the chart sets 3 attempts and 10 s | Retries on 429 and 503 |
| `MCP_AUTH_MODE` | `zitadel` (chart), `none` (`.env.example`) | `none` serves on loopback only. See `.env.example` for the `ZITADEL_*` variables |
| `ZITADEL_JWT_SIGNING_KEY` | | Signs the tokens the MCP issues and encrypts the sign-ins in Postgres, at least 32 characters and the same on every replica: `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Changing it signs every user out |
| `ZITADEL_ORG_ID` | | Restricts sign-in to one organisation. The id token must then carry `urn:zitadel:iam:user:resourceowner:id` |
| `MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW` | `60` | Per-user tool calls allowed per sliding window when auth is enabled |
| `MCP_RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding window length in seconds for per-user rate limiting when auth is enabled |
| `DATABASE_URL` | | The Postgres the sign-ins are kept in, or `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `DB_PASSWORD`. Read in every mode, but only Zitadel sign-in connects |
| `PG_DATABASE_SSL_MODE` | | `disable` to `verify-full`. The chart sets `verify` |
| `DB_SSL_ROOT_CERT` | | The CA that verifies the server. The chart mounts the CA secret `swiss-registry-mcp-pg-cluster-ca` (CloudNativePG cluster `swiss-registry-mcp-pg-cluster`) at `/etc/postgresql-ca/ca.crt`. Another cluster needs an overlay that sets `volumes` and `volumeMounts` for its own CA secret. Without the file, `verify-ca`, `verify` and `verify-full` check the server against the system trust store, and `require` encrypts without authenticating it |

Each API has its own client, at most 5 connections, and refuses a body past 2 MiB.
`get_company_structure` reads at most 2 branch details at once, so one call leaves connections
to other callers. The legal
forms are fetched on first use and kept until the process restarts.

In the chart, an overlay sets `mcpConfig.app.publicBaseUrl` (`MCP_BASE_URL`), `mcpConfig.zitadel.baseUrl`
and `clientId` (`ZITADEL_*`) and, if it wants, `mcpConfig.rateLimit`. The first two are mandatory: Helm
fails without them. `ZITADEL_JWT_SIGNING_KEY` comes from a Secret through `extraEnvSecrets`.

## Persistence

The Zitadel sign-ins are kept in Postgres, in the `kv_store` table, so a restart or a second
replica keeps everyone signed in. The MCP stores nothing else there. The chart's migration hook
runs `alembic upgrade head` before each release, which creates the table. The app itself never
creates a table. While it runs, the server deletes the expired sign-ins once an hour.

In the chart, `postgresql.connection` supplies the database: the base chart sets `DATABASE_URL`
and `PG_DATABASE_SSL_MODE` from it, in the pod and in the migration job. With
`networkPolicy.enabled`, set `postgresql.connection.host` so the base chart opens Postgres
egress. With `connection.url` alone it renders none, because the host sits inside the secret.
Then set `postgresql.networkPolicyEgressManaged: true` and add a Postgres rule under
`networkPolicy.egress[]`.

## Run locally

```bash
cp .env.example .env
uv run swiss-registry-mcp   # http://127.0.0.1:8000/mcp
```

## Docker

Build from the repository root:

```bash
docker build -f services/swiss-registry-mcp/deploy/Dockerfile -t swiss-registry-mcp .
```

## Tests

`tests/offline_server.py` answers both APIs with fixed placeholder data through one
`httpx2.MockTransport`, which picks the fake by host, so every tool is tested through a real
FastMCP `Client`.
