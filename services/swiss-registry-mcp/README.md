# swiss-registry-mcp

Serves two Swiss sources over streamable HTTP with optional Zitadel sign-in: the commercial
register through [Zefix](https://www.zefix.ch), and the notices of the Swiss Official Gazette of
Commerce (SHAB/SOGC), by company and by the people they name.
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
| `find_persons` | The people the notices since 2002 name `last_name`, `first_name`: per candidate the origin, residences with their years, first and last year, the companies and whether they sat on each board, at most 30, with `total_candidates` |
| `get_person_mandates` | One candidate's roles, by `origin` and, to pick between people who share it, `residence`, which a caller who knows it passes on the first call: per company its UID and status and the periods, each with its roles, `on_board`, from and to dates and `ended_by` (`exit_notice`, `company_deletion` or null) |
| `get_board_history` | Who held a role at one company by UID, optionally between `date_from` and `date_to`: board members first, then managers and signatories, at most 100, with `total_holders` |

Every tool that names a legal form takes `language` (`de`, `fr`, `it`, `en`) for it, and
`list_company_publications` takes it for the titles. Every list in a company's entry stops at 20
and says how many there are.

Zefix's public data holds no share capital, no canton and no board members. The cantonal register
excerpt, which `register_excerpt_url` links to, has the board and the signatories. A SHAB notice
states the capital and the board changes it records.

The person tools read those changes on demand, from no index of their own:

- They search the phrases `"last, first"` and `"last, Dr. first"` with the first given name
  only, as a notice writes a person, in the live notices and in the archive. A phrase search
  finds no other title, such as `Prof. Dr.` or `Dr. med.`. `get_person_mandates` first searches
  each phrase together with each of the first three places of the origin (`"last, first"
  "place"`, which the APIs read as both), so a common name reads that person's notices first,
  and the name alone after.
  `get_board_history` searches the company's UID and CH-ID. Each call sends at most 250
  requests, retries included, within 45 seconds, Zefix lookups included, and reads at most 4
  notices at once. `get_person_mandates` keeps 40% of the requests and of the seconds for the Zefix
  lookups of the person's companies. A notice that fails to fetch or to read counts as failed alone.
  `notes` says what the cap left unread or unchecked, and which source failed to list.
- A live notice belongs to the company in its structured `<company><uid>`, never to a UID in its
  text, which is often the auditor's. An archive notice belongs to the company its closing line
  names, and starts after the closing line before it when a PDF holds several. A search by UID
  also finds every company that UID audits; those notices are dropped.
- Notices with the same last name, given names and set of origin places are one person
  wherever they live. Two residences, each in more than one notice, split them when, in one
  year, one company lists one and another company the other, unless one is a move: the old residence came first and, once the
  new one appears, is printed at most a year late, in an exit notice, or by a company whose
  first notice of them is an exit: each repeats the residence a company registered. A village written with its municipality, `Adorf (Bdorf)`,
  is the same place as Adorf, and as Bdorf when a notice writes Bdorf alone and none names
  another village of Bdorf. A `residence` passed to `get_person_mandates` matches by this
  rule, without diacritics. A residence that
  fits two such people goes with the one it
  shares a company with, matched by name when an old notice gives only the CH-ID, and else
  stays apart. A part split off this way never joins another, and a variant that
  fits two parts joins neither. A variant joins only when it also
  shares a residence in the same years, one notice of each there at most a year apart: a
  shorter list of given names
  (`Hans` fits `Hans Rudolf`, an initial fits its name, `Hans Peter` never fits `Hans Rudolf`)
  or an origin whose places are all among the other's (`Zürich` fits `Lumnezia und Zürich`).
  A variant that could belong to two people joins neither. Each candidate lists its `joins` with their basis, `possible_conflation` for
  people of the same first given name and a fitting origin in the same place at the same time,
  and `possible_split` for people who fit but lived elsewhere, such as the same person after a
  move. Each warning list names at most 5 people and counts the rest. A rename
  (`[bisher: Old, Name]`) ends the old name's roles of the person whose origin the rename line
  gives, and a company's deletion in Zefix ends every role there. A Swiss branch's notices
  count toward its head office, whose people it lists. `places_fit` in
  `contexts/persons/identity.py` decides whether two origins fit. `get_person_mandates` also tests
  an asked-for origin for equality, to pick one of several people who fit, and its notes name
  the others and what picks each out.
- `PERSON_LOOKBACK_YEARS` (10 by default) is how far back a person is shown. `find_persons` and
  `get_person_mandates` leave out a person with no role open or ended within that many years,
  and one who passes keeps every older role; `get_board_history` leaves out a holder whose last
  role ended before it. `notes` give how many were left out, never who.
- A French notice may write a person as `Last1 Last2 First` with no comma. The parser has no
  list of first names, so it takes the first word (or the first two after a particle) as the last
  name and marks the split as guessed. `find_persons` and `get_person_mandates` then split a
  guessed name where the searched last name ends, when the searched first name follows it, and
  match the last name by its letters, so a hyphen and a space are the same. Identity compares the
  last name's letters exactly, which keeps two people apart only when their names split
  differently: `Muster Beispiel, Alpha` and `Muster, Beispiel Alpha` both come out as `Muster`,
  `Beispiel Alpha`, and join when origin and residence fit too. `get_board_history` has no
  searched name and keeps the guess.
- A role no notice ends is not proven current, and a role taken before 2002 that no later notice
  mentions is missing. Notices that name people in running prose rather than under a heading are
  read per language as `PROSE_COVERAGE` in `contexts/persons/notices.py` says; `notes` names the
  languages read only in part or not yet. A prose sentence over 8,000 characters is not parsed,
  so a person it names shows in `unparsed`.
- A notice that names the person but has no entry for them, or only one whose name the parser
  split by guess, is quoted in `unparsed`: at most 10 passages of about 500 characters, for the
  calling model to read.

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

The person tools also send `keyword` and `rubrics=HR`. The live API holds the notices from
3 September 2018 on.

## The SHAB archive

`https://www.shab.ch/api/v1` serves the notices from 2002 to 31 August 2018, the day before the
live API starts. It takes no credentials and is not documented. The MCP calls two routes:
`GET /archive/public?tenant=shab&keyword=...`, whose rows give an id, a `heading` (`hr` for the
commercial register), a title and the publication time, and `GET /archive/{id}/pdf?tenant=shab`,
the notice as a PDF with a text layer, which `pypdf` reads. What it does that a reader would not
guess:

- It ignores `uids` and `language`. A UID (`CHE-123.456.789`) or a CH-ID in the dotted form its
  text uses (`CH-123.4.567.890-1`) works as a keyword. Notices before about 2014 carry only the
  CH-ID, so the MCP searches both.
- Each notice closes with a line that pairs its archive id with its company's ID:
  `(00000001 / CH-…)` until 2009, `/ CHE-… / 00000002` after. A PDF may hold other notices, each
  opened by ■.
- An id may carry a suffix, as in `1000001_conflict`.
- A date range past its last notice returns every notice rather than none, so the MCP also
  filters the rows by date.

## Data sources and terms

Every result carries a `source` line that names where its data comes from:

- Zefix (Swiss Federal Office of Justice). Its data has no legal effect: only the certified
  register extract and the SHAB publication are binding.
- SHAB on amtsblattportal.ch. A result is not an official publication. Each notice also carries
  `pdf_url`, `GET /publications/{id}/pdf`, the signed PDF that is the binding form.
- The SHAB archive on shab.ch, for the person tools' notices from 2002 to August 2018. Their
  `source` names both SHAB hosts and Zefix, which gives each company's status and deletion date.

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
| `SHAB_ARCHIVE_API_URL` | `https://www.shab.ch/api/v1` | The archive, with the same timeouts and retries as `SHAB_*`. The chart's egress allows `www.shab.ch` |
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

Each host has its own client, at most 5 connections, and refuses a body past 2 MiB.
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

`tests/offline_server.py` answers Zefix and SHAB with fixed placeholder data through one
`httpx2.MockTransport`, which picks the fake by host, so every tool is tested through a real
FastMCP `Client`. The archive has no fake there: `tests/test_persons.py` routes
`shab-archive.example.com` to its own, whose PDFs `pdf_of` writes.
