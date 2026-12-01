# EDGAR MCP

An MCP server that answers questions about US public companies from the SEC's EDGAR: who a
company is, what it filed, its reported financials, what a filing says, and who owns it. Every
record taken from a filing links to that filing on sec.gov.

EDGAR data is public and needs no API key. The SEC asks every client to name itself in its
User-Agent and to stay under 10 requests a second, counted across every machine a company runs.

## Who uses it, and for what

[`docs/how-firms-use-edgar.md`](docs/how-firms-use-edgar.md) describes how banks, hedge funds and
asset managers use EDGAR filings. [`docs/agent-use-cases.md`](docs/agent-use-cases.md) turns that
into questions an agent should answer with this server's tools, each with what a good answer
contains, so they double as a test plan.

## Run it locally

```bash
cp .env.example .env   # set SEC_USER_AGENT, and DATABASE_URL to a local Postgres
uv sync
uv run alembic upgrade head
uv run edgar-mcp       # http://127.0.0.1:8000/mcp, without sign-in
```

Keep `SEC_REQUESTS_PER_SECOND` at 2 or less while developing.

## Settings

`.env.example` lists every variable. The ones particular to this server:

| Variable | Default | |
|---|---|---|
| `SEC_USER_AGENT` | none, required | `Company Name admin@company.com` |
| `SEC_REQUESTS_PER_SECOND` | `2` | This deployment's share of the SEC's 10 a second |
| `SEC_MAX_CONCURRENT_REQUESTS` | `4` | SEC requests in flight at once |
| `SEC_TOOL_WAIT_SECONDS` | `20` | How long a request waits for its turn before the call answers that the SEC is busy. A tool call waits no longer than its 25 s deadline leaves, so a value above 25 changes nothing for it |
| `SEC_THROTTLE_PAUSE_SECONDS` | `600` | How long every request waits after the SEC answers 403 or 429 |
| `SEC_LEASE_SECONDS` | `90` | How long after its slot a turn left by a process that died is given back |
| `RESPONSE_CACHE_MAX_BYTES` | `2000000000` | Size of the Postgres cache of SEC answers, gzipped |
| `MCP_TOOLS` | the five core tools | The tools to register, comma-separated |
| `MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW` | `30` | Tool calls per user per window |

## How it calls the SEC

- **Cache first.** Every answer is cached in Postgres (`sec_response_cache`), gzipped, for as
  long as its kind of URL allows: a filing never changes, a filing list does. A cull every 15
  minutes deletes what expired and keeps the cache under `RESPONSE_CACHE_MAX_BYTES`.
- **One budget per deployment.** The limiter lives in Postgres (`sec_pacer`,
  `sec_request_leases`), so every process and pod shares it: request starts are spaced
  `1 / SEC_REQUESTS_PER_SECOND` apart by the database's clock, with at most
  `SEC_MAX_CONCURRENT_REQUESTS` in flight. A call that would wait past `SEC_TOOL_WAIT_SECONDS`,
  or past what its 25 s deadline leaves, answers that the SEC is busy instead.
- **Throttled means stop.** A 403 or 429 pauses every request of the deployment for
  `SEC_THROTTLE_PAUSE_SECONDS`, and is logged as an error. A call already waiting for its turn
  answers busy instead of sending.
- **A crashed process blocks briefly.** A process that dies mid-request leaves its leases
  behind. The next request reclaims them after `SEC_LEASE_SECONDS` (90), 3 times the 30 s
  timeout, since that timeout bounds each read rather than the whole answer.
- **One fetch per URL.** Calls in a process that want the same URL share one request.

## Financials: the nightly companyfacts load

Financial figures will be answered from Postgres, never fetched from the SEC per question; the
tools that read them come in a later change. This section covers the load that fills the tables.

The SEC recompiles `companyfacts.zip` (about 1.4 GB, every company's XBRL facts) nightly. After
03:30 New York time, and at startup when no load has succeeded since, one process claims the load
in `company_facts_load`, downloads the file to `COMPANY_FACTS_DOWNLOAD_DIR`, writes each company
whose entry changed into `company_facts`, and deletes the file. A failed load is tried again an
hour later. The `edgar_mcp_company_facts_last_success_timestamp_seconds` metric says when one last
succeeded.

The download is one SEC request: it takes a turn of the pacer like any other, and gives it back
once the SEC answers, so the minutes the body takes to stream hold none of the deployment's turns.

Companies are walked one at a time from the ZIP's directory, and read and written a chunk of about
8 MB at a time, so memory never holds the file. Each entry's CRC-32 is checked before it is
stored. A deflated entry is stored as a gzip body that copies its deflate stream, rather than
compressing it again, and the few stored (uncompressed) entries are gzipped. The first load of all
20,629 companies takes seconds, and the table is about the ZIP's size.

Locally, set `COMPANY_FACTS_ZIP_PATH` to a copy downloaded once, so the server never downloads
it.

## find_company: finding a filer

`find_company` is a lookup, not a source: it turns a name into the ticker or CIK the other tools
take, and its records carry no link.

- It ranks the SEC's ticker file: an exact ticker, then an exact CIK, then a name that starts with
  the query, then one that contains it. Case and punctuation are ignored. A fund's share-class
  ticker matches too, and since the SEC lists no fund names, a fund is named after the trust that
  files for it.
- At most 10 filers are answered, and a note says when more matched.

## list_filings: a company's filings

`list_filings` reads the SEC's `submissions` JSON, which lists a company's filings newest first:
its newest thousand or so in the file itself, the rest in older pages that each cover a range of
filing dates.

- `company` is a ticker (`AAPL`, `BRK.B`, the fund `VTSAX`) or a CIK (`320193`, `0000320193`). A
  ticker is looked up in the SEC's ticker file, then in its fund file. A CIK is taken as it is,
  and the SEC's answer says whether it exists.
- A form matches its amendments too (`10-K` lists `10-K/A`), and `10-K/A` lists only amendments.
  `SC 13D` and `SCHEDULE 13D`, the name since December 2024, list each other, as do the 13G names.
- A call reads the newest filings, then older pages, newest first, only while `since` and `until`
  reach into them, and at most 3 of them. It stops at the first matching filing past `limit`.
- `next_cursor` names a filing by filing date and accession number: the last one listed when the
  call stopped at `limit`, otherwise the last one read. The next call skips every filing up to and
  including it, so filings filed on the same day are
  neither listed twice nor skipped. An older page it skips whole does not count against the 3, so
  each call moves on.
- `form_counts` counts every form in the filings read, whatever the filters. A note says when
  older pages were not read.
- A filing's `items` are the 8-K items it reports, with a null `title` for a code the SEC's 8-K
  table doesn't list. Other forms' codes, such as a Form D's exemptions, are left out.

## Routes

| Path | |
|---|---|
| `/mcp` | MCP over streamable HTTP, behind Zitadel sign-in |
| `/ready` | 200 while Postgres answers, 503 otherwise |
| `/probe`, `/health`, `/metrics` | Liveness, health and Prometheus metrics |
