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

## Use-case evals

`evals/` runs the 40 use cases of `docs/agent-use-cases.md` against a server you have running,
with every tool in `MCP_TOOLS`, `MCP_AUTH_MODE=none` and the company facts loaded. Each run writes
`evals/runs/<time>-<mode>/` (gitignored) with `summary.md` and `results.json`, and exits 1 when a
case fails. `--cases 1,4-7` runs a subset.

```bash
uv run poe eval-tools                        # no model: about 100 calls, a few minutes
uv run poe eval-agent --cases 1-10           # Cursor's headless agent, graded in code
uv run poe eval-agent --model cursor-grok-4.6-high
```

`eval-tools` calls each case's tools directly and checks what they return: the records are there,
in order, with sec.gov links, within 25 seconds (the MCP Hub ends a tool call at 30) and
100 kB. A few figures that no later filing changes are checked exactly, so a parsing error shows
as a wrong number rather than a plausible one.

`eval-agent` asks each question to `cursor-agent -p` (by default `grok-4.7-medium-fast`, two
at a time) and grades the run from its events, with no model as judge: the calls it made and
their arguments, the number of edgar calls against a budget, phrases the answer must contain,
and that every sec.gov link it gives came from a tool result of the same run. The agent works
in `~/.cache/edgar-mcp-evals/cursor-workspace`, where the runner enables `edgar` alone and
denies shell and file writes. Cursor keeps that per workspace, so your own MCP servers stay as
they are elsewhere. Log in once with `cursor-agent login`. A case costs the agent roughly 50k to
150k input tokens, most of them read from Cursor's cache.

The agent run is graded on what the use case asks for, not on the figures, which change. Read the
answers of failed cases in `results.json`: a failure can be a strict pattern as well as a bad
answer.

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
- **One User-Agent per deployment.** The SEC's 10 a second is per company, across all its
  machines, and it throttles by IP. Give each deployment its own `SEC_USER_AGENT`, naming the
  company and the deployment, such as `Example Corp edgar-mcp-prod admin@example.com`, with a
  mailbox someone reads, so the SEC can tell which deployment sent a request. Keep all of a
  company's SEC traffic at 10 a second or below: every deployment's `SEC_REQUESTS_PER_SECOND`
  plus whatever else the company sends the SEC. A deployment run for another company names
  that company and its contact: its requests are that company's, not ours.
- **Throttled means stop.** A 403 or 429 pauses every request of the deployment for
  `SEC_THROTTLE_PAUSE_SECONDS`, and is logged as an error. A call already waiting for its turn
  answers busy instead of sending.
- **A crashed process blocks briefly.** A process that dies mid-request leaves its leases
  behind. The next request reclaims them after `SEC_LEASE_SECONDS` (90), 3 times the 30 s
  timeout, since that timeout bounds each read rather than the whole answer.
- **One fetch per URL.** Calls in a process that want the same URL share one request.

## Financials: the nightly companyfacts load

`get_financials` and `find_metrics` answer financial figures from Postgres. Beside the daily
ticker files, which turn a ticker into a CIK (`company_tickers.json`, and
`company_tickers_mf.json` for a fund-shaped ticker the first lacks), `get_financials` reads the
SEC per question only for a company with a filing the nightly file lacks (see "Same day"). A
deployment serves them only when `MCP_TOOLS` lists them. This section covers the load that fills
the tables, then how `get_financials` picks a figure.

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

A company that filed a 10-K, 10-Q, 20-F or 40-F the nightly file lacks is answered from its live
facts instead (see "Same day" below). The server finds such filings by reading the SEC's feed of
the latest filings every `COMPANY_FACTS_SAME_DAY_POLL_SECONDS` (10 minutes, at least 60 seconds) for each
of the four forms, amendments included, and keeps the list in memory: the server runs one replica,
and a restart polls again at once. A poll reads each form back to the newest filing the last poll
held, one request a form on most polls, and keeps the filings it held that have since left the
feed, back to three days before the nightly file. The first poll after a start reads back that
far, at most 20 pages (2,000 filings) a form, and logs a warning when it stops there. A page after
the first that fails ends the read, and the next poll reads back as far again. A page of the feed
is cached a minute, so no poll reads one an earlier poll cached.

### How get_financials picks a figure

A company's companyfacts JSON holds every figure once for each filing that reported it: Apple's
FY2024 revenue is in its FY2024 10-K and again in the next two. `get_financials` turns that into
one figure per fiscal period, each linked to the filing it comes from.

#### Fiscal periods

"The last 3 years" means the company's own last 3 fiscal years, found from its filings, not from
one concept. A duration of about a year from a 10-K, 20-F or 40-F, or about a quarter from a 10-Q,
counts; 52- and 53-week years and 16-week quarters included.

- **A filing's own period** is its latest end, never after it was filed, among the ends that carry
  at least a fifth as many of its facts as its most reported end. A stray fact, such as a dividend declared for the next quarter
  or a calendar-year benefit cost at a June year-end, makes no period.
- **A period no filing has as its own** counts when two filings or more report it, it ends one
  period before a period that counts, and one period or more after the own period before it: a
  year before XBRL began, or one a company reported only in later filings, as after a bankruptcy.
- **Each period takes the latest filing that reports it**, so a restatement replaces the original
  and a figure a later 10-K repeats links to that 10-K. The notes say so.

A figure at a date answers its period only for a concept most of whose figures are at a date, as
a balance's are. A flow such as net income or dividends paid that a filing tagged at a date
answers nothing.

A metric without a figure for one of the periods shows as a gap in `missing`; an older year never
stands in for it.

#### Which concept answers

A metric is an alias or one XBRL concept. For an alias, the concept that answers the company's
latest period is its own: the first in the alias's order, passing over one that answers no other
of the company's last five periods while another does, since that one is a stray fact. Its
figures answer every period it has, and the alias's other concepts, in order, fill only the
periods it lacks. So a company that moved to another concept is answered across the move, and
the notes say which concept answered which periods.

**Part tagged as the whole.** For `revenue`, a later concept's figure for the same period, in the
same unit, that is at least 3 times a positive figure answers instead: the first concept held a
part, as a railroad that tagged one segment's revenue as `Revenues` (BNSF: $105M against $23.4B
of contract revenue). A figure 1,000 or 1,000,000 times the first, within 1%, is the same figure
tagged in the wrong scale, and the first stays. Other aliases' concepts are different measures, not
parts of one another, so they never swap.

A concept reported in more than one unit is read in its main unit, the one with the latest
figure, and a period that only has another unit, as when a foreign filer changed currency, is
answered in that one, with a note.

#### Aliases

Each alias lists its concepts from the most to the least exact. A fallback that measures
something else, such as net income after preferred dividends or cash including restricted cash,
adds a note. Banks and lenders: contract revenue leaves out interest income (ASC 606), so at a bank
it covers fees alone. A company counts as a bank or lender when, in one of the periods asked for,
interest income (operating, or net) is above zero, in the contract revenue's unit, and at least the
contract revenue, or at least a quarter of it in a bank-format income statement, one that reports
non-interest income. Then `revenue` leaves the contract concepts out for every period asked for
and, with nothing left, says to ask for interest income and non-interest income. A company whose
interest income is below its contract revenue, and which reports no non-interest income, keeps its
revenue.

A company counts as a bank in `quarterly` and `ttm` when it does in a quarter asked for, or a quarter
a trailing twelve months sums, or in a fiscal year one of those quarters falls in. So a derived
fourth quarter, which no 10-Q reports, does not hide the rule.

#### Derived figures

`quarterly` gives the company's 10-Q quarters and, as the fourth, each fiscal year end that comes
within 300 days of a 10-Q quarter, so a company that files no 10-Qs has no quarters. `ttm` gives
the trailing twelve months to each of those quarters. A figure no filing reports as such is
computed here, carries `derived: true`, and says how in `derivation`:

- **A fourth quarter** is the 10-K's fiscal year less the nine months to the third quarter that
  start with it, each as last filed. A balance is the 10-K's, at the year end.
- **A quarter a 10-Q gives only from the year's start**, as cash flows are, is its six or nine
  months less the previous 10-Q's three or six from the same start.
- Both parts are in one unit: the main one, or for a period it can't derive, as before a change
  of currency, another unit both parts were reported in.
- **A trailing twelve months** is the fiscal year when it ends at one, a balance as at its end,
  and otherwise the sum of the four quarters to it, reported or derived, in one unit, each
  starting where the one before ends, at most two days later, and spanning a year. When a company
  changed concept inside the year, so that no one concept has all four quarters, the quarters as
  merged across concepts sum it, and `derivation` names the concepts in order.
- **Share counts** and ratios are never derived, since they don't add up: `missing` says so, as
  `not_derived`, also when no figure at all comes back, as for a count reported only in 10-Qs
  asked as a trailing twelve months. Per-share figures add up only roughly, and their `derivation` says so.

A derived figure links to the filing of the longer period, or of the latest quarter it sums,
which shows a different figure than the one served. So its title ends in "(derived)", and its
`derivation` names the filing of the figure subtracted, or every filing the sum draws on.

A derived figure whose parts disagree is left out, as `not_derived` in `missing`, and so is a
trailing twelve months that sums one:

- **One part was restated after the other was filed**: the longer period as last filed by the
  shorter one's last filing differs from it as last filed, or the shorter period as last filed by
  the longer one's last filing does. A version of a period counts when it starts within 7 days
  of the fiscal year's, as the nine months a fourth quarter takes may. Figures within 0.1% of each other
  are the same figure, rounded. A business sold or a stock split restates the year in later 10-Ks, while the nine
  months come from 10-Qs filed before, or the other way round.
- **A trailing twelve months whose quarters disagree with the year to date**: the quarters inside
  the latest quarter's six or nine months, as last filed, don't sum to it within 0.1%, or within
  a rounding unit a quarter (up to a million, as the figures are presented), since a
  10-Q can restate the year to date without restating the quarters before it. Per-share figures
  are not checked, as they don't add up exactly.
- **A per-share figure whose parts were filed on both sides of a jump in shares outstanding**
  (see "Stock splits"), as reported quarters filed before and after a split are.

On the 1,500 largest filers, this leaves out about 5% of derived fourth-quarter revenue and EPS
and 3% of derived 10-Q cash flow quarters. Of 53 negative fourth-quarter revenues it leaves out
45; most of the 8 left are insurers' and banks' investment losses.

#### Statements

`statement` asks for a fixed list of aliases: 12 for `income` and `balance_sheet`, 8 for
`cash_flow`. Company facts don't say which figures a company puts on which statement, so a line may
be missing or differ from the one presented, and a note says so.

#### Stock splits

A jump in shares outstanding of 1.8 to 100 times between two cover pages may be a stock split, a
reverse split or a large share issuance, as in a merger. Below that is ordinary buying back and
issuing, and above it a cover page misstated its unit. A split restates the per-share figures of
the filings after it, a share issuance doesn't, and company facts can't tell the two apart: a
quarter of the jumps on the 1,500 largest filers have ratios that are not round, mostly mergers.
So a note names the jump with its ratio, as any of the three, when the filings of share or
per-share figures fall on both sides of it. The tag for a split's ratio is not used: filers
repeat it on every later period that mentions an old split.

A cover date's count is the one last filed for it, which corrects it, and its filing is the first
that gave it. A filing may fall before a jump when it was filed before the filing of the later
cover page, and after it when filed after that of the earlier one, so a filing made between the
two counts as either side.

#### Same day

The nightly file lags a filing by up to a day, and lacks some for longer: one filed after hours,
or one the SEC hasn't added days later, as with some IFRS 20-F and 40-F filings. A company whose recent filing
in the feed has no figure in the nightly file, by its accession number, is read live from the
SEC's API, one request cached for an hour, and its `as_of` is the time of that read.

- The live facts must hold each such filing that is not an amendment. When they don't, nothing is
  cached, the nightly file answers with a note that the SEC's company facts don't include the
  filing, and the next call asks again. The SEC's API lagged a 40-F with full XBRL by nine hours
  and more on 2026-11-30, and a 20-F by 70 hours.
- An amendment often restates no figures, so it adds none to the SEC's data. The live facts
  answer without it, and a note says they hold nothing from it. Cached live facts fetched before
  the newest such filing was accepted, an amendment included, are fetched again.
- Live facts the SEC doesn't give, that don't fit the model, or that hold no facts at all leave the
  nightly file to answer, with a note.
- A company without a figure in the nightly file whose live facts lack its filing too is in
  `missing` as `not_in_company_facts`, and so is one whose live facts couldn't be read, with a
  message that says to try again shortly.

Each figure still links to the filing it comes from, so a figure read live links to the new
filing.

#### Limits

One call gives at most 150 figures, companies × metrics × periods, a statement counting as its
metrics, which keeps an answer near 80 kB. Each company's JSON is parsed in a worker thread: the
25 largest take about a second.

### How get_metric_across_companies picks a figure

The SEC's frames hold one concept's figure for every company for a calendar period. An alias reads
one frame per US GAAP concept: the SEC builds none for IFRS concepts, so IFRS filers are missing,
and the notes say to use `get_financials` for them. Per company, the first of the alias's concepts
answers, as in `get_financials`, except:

- **Part tagged as the whole**: for `revenue`, the same rule as `get_financials` (see "Which concept
  answers").
- **Zero or negative revenue**: for `revenue`, a later concept's positive figure answers instead,
  as when the first concept holds a stray zero.
- **Net income rescaled**: a later concept's net income that is the first's times or divided by
  1,000 or 1,000,000, within 1% inclusive, answers instead. A proxy statement's pay-versus-performance table tags net
  income in thousands or millions where the 10-K has units, and a frame takes the last figure filed.
- **Repeated figures**: a subsidiary that files with its parent gets the parent's figure under the
  parent's name in the frame. Of the companies with the same name, date and figure, the listed one,
  or else the one whose filings carry its own CIK, is kept.

**Checked.** A frame holds the last figure filed for each period, from any form: 1,786 of 5,734
net incomes for 2025 come from proxy statements, some a thousand times off (Medline at $1.157
trillion). So from the top of the order down, each company's figure is replaced by the one
`get_financials` takes from its loaded company facts for the same fiscal period, its 10-K, 10-Q,
20-F or 40-F, and carries `checked: true`. A quarter `get_financials` derives, as a cash flow
from the year to date, keeps its `derived` and `derivation`, and its title ends in "(derived)",
since its filing shows the longer period. A figure that changes goes back into the order, so the
walk goes on until `limit` figures hold, and they are ranked by their final figures. A company
`get_financials` counts as a bank (see "Aliases") is left out of a revenue ranking only when no
revenue is left once its fee-only concepts are set aside; a net-of-interest revenue is checked and
shown. For any other metric, a bank without a figure stays in, unchecked. A figure stays the frame's, with `checked: false`, when
company facts are not loaded yet, the company is not in them, they have no figure for that period,
they are in another unit (a foreign filer's own currency), or fewer than 3 seconds of the call are
left. Only the figures shown are checked, so a company whose frame figure is too small can be
missing from the top. On the local data, 100 checked figures take 2 to 3 seconds.

- **Smallest first**: `asc` for `revenue` leaves out zero and negative figures, which a shell
  company or a fund reports.
- **Calendar fit**: the SEC fits each company's own fiscal year or quarter to the calendar period,
  so a fiscal year ending from late June of that year to late June of the next counts.
- **Filings still due**: while a period's filing deadline has not passed, a note says companies that
  have not filed yet are missing.

## get_filing: reading a filing

`get_filing` reads one filing from its index page and documents on sec.gov, through the same
cache and pacer as every SEC request. The index page gives the form, dates, 8-K items and each
document's type. The main document is split into Items (10-K, 10-Q and 8-K); any other document,
such as an exhibit, is read whole, and `documents` lists only the files that can be read as text.

- Without `section`, `document` or `find` it lists the sections and documents.
- A page holds 20,000 characters. `next_cursor` continues the section and a match's `cursor`
  opens the page that holds it. A cursor is stateless: it holds the accession, file, section and
  offset, so the same cursor always opens the same page.
- The page read is the one record of `pages`, and each match is a record too, each with a title
  that names the filing, the part and the page, and the document's URL. Unique's citation
  extractor cites a titled, linked record of a list, so each page and match is its own source.
- A section that is not in the document answers `reason: section_not_found`, not an error, and
  `find` given with it searches nothing.
- A section holds an Item's text where it really is. Many banks and energy companies file 10-Ks
  whose Items 7 and 8 only point to a "Financial Section" or to page numbers. The Items are found
  so:
  1. In a 10-K, a `Form 10-K Cross-Reference Index` table: each Item is the pages it lists, and
     the next two steps are skipped. A printed page number is matched to the document's
     own page breaks (a `break-before` or `break-after` style, in any case) by the page footers,
     and only when at least 10 footers, and 60% of them, agree on one offset.
  2. The Item headings in the body. A heading for several Items, such as `Items 1 and 2. Business
     and Properties`, is one section, which `section` finds by any of its Items. A body that never
     says `Item` (Morgan Stanley) is split where its table of contents rows, which give an Item,
     link to.
  3. Then, in a 10-K, a short Item (1,500 characters or less) that says `incorporated by
     reference`, `reference is made to`, `set forth in`, `refer to … page N` and the like: its
     section is its own text, then the pages it names, or, for Items 7 and 8, the page the
     contents list gives for the MD&A or the auditor's report. Those lines leave the Item they
     were filed under, so Item 16 no longer holds the whole Financial Section.
- An Item that points to the annual report filed as Exhibit 13, or to the proxy statement, gets a
  note that says where to read it. Another short Item gets a note that names the longest section.
- `find` matches a straight or curly quote as either, a dash as any dash or none, and any run of
  spaces as one. A phrase that would match empty text, such as `--`, is refused. With `section`
  it searches only that section; without it, it searches the whole document, text before the
  first Item included, and names the section that holds each match. The first 10 matches are
  listed, and a note says when nothing matched or how many did past 10.
- A page's URL ends with the last anchor the document links to from inside itself, such as a
  table of contents entry, between the start of the part of the section that holds the page and
  the page, so a citation opens at its part. Without one there, it is the document's URL.
- A tool argument that fails answers a `ToolError` with `from None`, and the tool does not trace
  its arguments, so an accession, section or file name never reaches a span or a log line.

### Notes to the financial statements

A 10-K, 10-Q, 20-F or 40-F with XBRL lists its notes after its Items, as `note:1`, `note:2` and
on, and `section="note:3"` reads one. Each is the SEC's page for that note, `R{n}.htm`, listed in
the filing's `FilingSummary.xml`, without the SEC's wrapper around the page.

- A note is a `Notes` report of `FilingSummary.xml`. The SEC files its own disclosures there
  too: pay versus performance, insider trading, cybersecurity and the clawback of compensation.
  Those under an `http://xbrl.sec.gov/` role, those with the SEC's title under the filer's own
  role (Microsoft), and reports that render a part of another (a `ParentRole`) are left out.
- `note:N` is the Nth note in the SEC's list. That is often, but not always, the filing's own
  Note N (a lettered note, a note in two parts, a schedule such as Nvidia's Schedule II), so a
  note's page is titled by its title only, and a listing note says to cite it so.
- From 2011 to about 2015 the SEC gave a report no category, only its kind in its long name, such
  as `108 - Disclosure - Income Taxes`. A note is then a `Disclosure` that is not a policy, a
  table or a detail (`(Policies)`, `(Tables)`, `(Details)` and the like at the end).
- A 10-K, 10-Q, 20-F or 40-F that lists no notes gets a note that says so: an amendment may have
  none, and a filing from before about 2011 has no `R{n}.htm` page for them (2010's summaries
  list `R{n}.xml` pages only, and older filings have no summary).
- A note's length is null in `sections`: it is known only once the note is read.
- A note's cursor reads the note, from the main document's filing summary, even with `document`
  set to an exhibit.
- Every read of the main document lists the notes, so `sections` is the same on every call. That
  is one more request, `FilingSummary.xml`, on a filing's first call.
- The list is kept a year per filing (`notes:{accession}:v2`), and so is an empty list, for a
  filing without a `FilingSummary.xml`. A body that is not a whole `FilingSummary.xml`, or that
  does not parse, is not cached: it is parsed, in a worker thread, before it is.
- When the SEC fails that request, an Item is still read: the answer lists no notes and a note
  says to try again. Nothing is cached, so the next call asks again. Only a `note:` asked for
  fails.

## find_company: finding a filer

`find_company` is a lookup, not a source: it turns a name into the ticker or CIK the other tools
take, and its records carry no link.

- It ranks the SEC's ticker file: an exact ticker, then an exact CIK, then a name that starts with
  the query, then one that contains it. Case and punctuation are ignored. A fund's share-class
  ticker matches too, and since the SEC lists no fund names, a fund is named after the trust that
  files for it.
- Unless a ticker or CIK matched exactly, or more than 10 listed filers matched, the SEC's name
  lookup (EDGAR full-text search's `keysTyped`) adds filers without a listed ticker, such as
  investment managers, private companies and people, after the listed ones. It gives at most 10.
- At most 10 filers are answered. A note says when more matched, when filers without a ticker
  were not searched, and when the name lookup failed.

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

### Successor issuers

A holding-company reorganization can move a ticker to a new CIK: in 2026 `XOM` moved from Exxon
Mobil Corp (CIK 34088) to ExxonMobil Holdings Corp (CIK 2115436). Most of the new filer's
history starts at the reorganization, and most of what came before is under the old CIK, which
keeps no ticker. Not all of it: a successor can file a registration statement before its
succession report, and its first reports can carry the predecessor's figures as comparatives.
EDGAR's data names no predecessor, and the filing's text names it in words that don't resolve to
a CIK ("the successor registrant of ExxonMobil's common stock").

So a filer is taken for a new registrant by succession when it filed an 8-K12B or 8-K12G3 and no
10-K, 10-Q, 20-F or 40-F before it, and all its filings fit in the `submissions` file. Most
reorganizations keep the old CIK, which has reports from before and isn't one. For such a filer,
`list_filings` adds a note that links the form, gives the date it was filed (the succession can
take effect a few days earlier), and says the earlier history may be under the predecessor's CIK, which `find_company` finds by name. `get_financials` adds the same note for a
company with fewer periods than asked for, at the cost of one `submissions` request each, cached
for half an hour.

## search_filings: full-text search

`search_filings` reads EDGAR full-text search (`efts.sec.gov`), which covers filings since 2001.
The server registers it only when `MCP_TOOLS` lists it.

- `query`: `"a phrase"` in quotes, `OR` between alternatives, `-word` to leave one out; every
  other word must occur.
- A hit is a document, the main one or an exhibit, most relevant first, not newest first. The SEC
  pages 100 at a time and only the first 10,000: past that `total_is_exact` is false and a note
  says to narrow the search. A call answers at most 50 hits.
- `companies` matches any entity a filing lists, so an insider's Form 4 or a holder's Schedule 13G
  about the company comes back too. A hit's `company` is the asked company the filing lists;
  without `companies` it is the first entity the SEC lists, which can be the insider, the holder
  or the subject company. `filers` lists every entity, with `role` null, since the search does not
  say which filed. The ticker comes from the SEC's ticker file by CIK, and the name is the one the
  search lists, without the tickers it adds.
- `forms` matches a form's amendments too. A form listed with its own amendment (`10-K` and
  `10-K/A`) is searched as the form alone, since the SEC would otherwise answer the amendments
  only. An amendment listed with another form (`10-K` and `8-K/A`) is refused: the SEC answers
  nothing for it.
- With `since` and no `until`, the search ends on the day, in UTC, of its first page, and its
  cursor keeps that day.
- An XML document (Forms 3, 4 and 5, Schedules 13D and 13G, N-PORT) is cited by the page the SEC
  renders from it, and `document` stays the raw file, which `get_filing` reads.
- The cursor holds the next offset, the end date and a fingerprint of the search, never the
  query.
- A failed search answers that the search is unavailable, never `no_matches`.
- Search pages are cached 30 minutes and name lookups 24 hours, in `sec_response_cache`. The typed
  query or name sits in plain text in the cache key, which is the URL, and in the cached body,
  where the SEC repeats it, until it expires and the next cull, at most 15 minutes later. No log
  line or span carries it: the tool traces no arguments, raises an argument error `from None`,
  and the SEC error warning logs only the kind, status, host, content type and body size. A
  failed search answers a `ToolError` raised `from None`, so the SEC error under it, whose URL
  holds the query, is in no exception chain a log line or span could carry.

### How get_institutional_holdings picks a 13F

- A quarter is a calendar quarter (`2026-Q3`), from 1993 to 9996. Without one, the latest quarter
  a 13F-HR reports, amendments included, is read. The manager's newest 13F-HR and 13F-NT filings
  are listed, 4 a call and at most 2 calls, until the oldest one read was filed before the end of
  the quarter after that latest quarter, so no older filing can report a later one. An original
  or an amendment filed late for an old quarter does not end the read. When the 2 calls end
  first, the answer is `not_searched`.
- A 13F-HR is due 45 days after the quarter. The filings from the quarter's end to 50 days later
  are read first, which reaches a bank's report of years ago in a few submissions pages. The
  filings since then are read newest first for later amendments, at most 2 list_filings calls of
  3 older pages each, about 6 pages or 2 MB for a bank. When they run out, a note gives the dates
  not read; list_filings lists them.
- `no_matching_filings` only follows a read of every filing in range. Otherwise the answer is
  `not_searched`, with the dates not read.
- A restatement amendment replaces the quarter's report: the newest one is read. An amendment that
  only adds holdings does not; it is named in `notes` and the original is read. An amendment
  without an XML cover page, or whose cover names no amendment type, is named too, since its type
  is unknown. Without the original or a restatement, no amendment is answered as the quarter's
  report: the notes name them, and say they add holdings only when every one does. The reason is
  `no_matching_filings` only once every filing in range was read, else `not_searched`.
- For a quarter without a report, the note names the manager's latest quarter, and says a quarter
  after it is due 45 days after its end, or the next business day when that falls on a weekend or
  on Presidents' Day, the one federal holiday that can follow it.
- A 13F-NT notice means the manager's holdings are in another manager's 13F-HR. Without a quarter,
  the latest own report is read and a note says the notices began; for a quarter with only a
  notice, the answer is `no_matching_filings` with a note.
- Values are shown in dollars. A filing made before 2023-01-03 reported thousands and is
  multiplied by 1000, with a note. Some later filers still write thousands: when at least 65% of
  the share rows (no options) imply a price under $1, a note says the values may be 1,000 times
  too small. Nothing is rescaled on that evidence. Below 65% the share proves nothing, as
  edgartools found on the SEC's data sets.
- The chosen filing's cover page is read too. A note says when the manager left out positions it
  asked the SEC to keep confidential, when it is a combination report (other managers, named,
  report part of its holdings), and when the summary page's row count or total value differs
  from the information table, which the answer is read from.
- A position is a row of the information table, not a security: the same security can repeat,
  split by investment discretion or by the other managers it is reported for.
- Each position is a citation record: its `title` names the manager, form, quarter and security,
  and its `url` is the filing's index page. Unique merges records with the same title and link,
  so a security that repeats adds its discretion and other managers to the title, then its row
  number in the filing when that is still not unique (about a fifth of a bank's rows).
- A filing without a structured information table (before 2013, or on paper) answers
  `not_structured`; `get_filing` reads it.
- The cursor holds the filing's accession number and the next offset. It opens the same page of
  the same filing. A restatement filed since then replaces that filing as the quarter's report,
  so the cursor is refused, and the call must start again without it.

### How get_fund_holdings picks a report

- `fund` is a share class's ticker or a series id, read through the SEC's feed of that series'
  own filings (one request instead of one per fund a trust files), or the ticker or CIK of a
  trust that files for one fund, read through its filing list.
- Without a quarter, the latest report is the newest original N-PORT-P. On a trust's filing list
  it is the original for the latest period, the later filed of a tie, so an original filed late
  for an old period is not the latest. An amendment can correct an old report, so it is not the
  latest.
- The cursor holds the report's accession number and the next offset, and opens the same page of
  the same report. A cursor from an answer without a quarter keeps its report when a newer
  original is filed between pages: the later page reads the report the first page read, found
  among the fund's 40 newest N-PORT filings, which the call lists anyway, so it costs no extra
  request. A note says a newer report was filed and to call again without the cursor for it. A
  cursor from an answer for a quarter is passed with that quarter, and pages only through the
  report that quarter's call finds.
- A quarter is a calendar quarter. A fund's fiscal quarter can end in any of its months, so a
  report whose period falls in the quarter is the quarter's. A fund files it within 60 days of
  that month's end.
- On a series' feed, which gives no periods, the filings from the quarter's start to 75 days
  after its end are candidates. Originals are read before amendments, newest first, at most 3.
  The newest original still counts when it was filed later, and so does the oldest original
  filed in the quarter after that window, which a late report comes before. Any other original
  filed then is left unread, and the answer is `not_searched` rather than "no report".
- On a trust's filing list, which gives each filing's period, the filings of that window are read
  first, then later amendments, as get_institutional_holdings reads them, under the same budget.
- When there is no report for the quarter, the answer keeps the fund's name, series id and
  tickers and says why: the report is not due or not filed yet (with the fund's latest period),
  the quarter comes before the fund's first report, or the series files no N-PORT-P at all, as a
  money market fund files Form N-MFP instead. `no_matching_filings` only follows a read of every
  filing in range. A series' feed holds its 40 newest filings, so a quarter before them is
  `not_searched`, with the date the feed reached, as is a feed of 40 amendments, whose original
  is older.
- The original report is returned, or an amendment, said so in `notes`, when the original is
  older than the filings read. An NPORT-P/A for the same period, filed later or on the same
  day, is named in `notes`. Its period comes from a trust's filing list, or from the index page of each of the
  series' first 3 later amendments. Any more are named as unchecked.
- A trust files for several funds when its newest period has more than one original report, or
  when it filed more than 6 originals in 400 days, since one fund files 4 a year and its funds
  can end their quarters in different months. The answer is `several_funds` and asks for the
  fund's ticker or series id. The filing list read is capped at 40, and the count says "at
  least" when it reaches the cap. Revisit the cadence when monthly N-PORT goes public.
- Each holding is a citation record: its `title` names the fund, form, period, issuer and
  identifier (CUSIP, ISIN, ticker or the fund's own id), with its row number in the report when
  that still repeats or when the name already reads like another row's numbered title, and its
  `url` is the filing's index page.
- A holding not in dollars has its `currency` and the `exchange_rate` the report used. A
  derivative without an issuer is named by its title, and `N/A` in a report is null. A category
  the report writes as `OTHER` keeps the fund's description, e.g. `OTHER: REIT`. For a future or a
  swap, `value_usd` is its unrealized gain or loss, and a note says so.
- The series feed is kept 30 minutes, the ticker file a day, a report a year. A page the SEC sends
  instead of the feed or a report is not kept, nor a report that does not parse whole: it is
  parsed in a worker thread before it is cached.
- `pct_of_net_assets` is in percent. A holding without a value in the report has a null
  `value_usd`.
## get_insider_transactions: insider trades

`get_insider_transactions` reads the Forms 3, 4 and 5 that `list_filings` finds for a company, one
request each, newest first. A call reads up to `filings` forms. `next_cursor` is `list_filings`'
cursor, so filings filed on the same day are neither repeated nor skipped.

- Each row is one citation: its title names the insiders, code, shares and date, and is unique
  with its link, the form's URL, which together make the citation. `filings` holds each form once, with its insiders, remarks and the texts of the
  footnotes its rows point to.
- Above about 80 kB, measured in UTF-8 bytes on the whole answer, it stops at the last whole form under it, with
  `next_cursor` and a note. The forms it read past that point are cached, so the next call reads them without a
  request.
- A form in which the company is the insider, not the issuer, is left out and counted in the notes.
- A form with no ownership XML, such as one filed on paper, or one whose XML does not parse, is
  counted in the notes. A body without an `<ownershipDocument>` element is not cached. One that
  has it but does not parse stays cached for a year and is counted on every call that reads it.
- An amendment has `amends_filed`, the filing date of the form it amends. It replaces the rows it
  restates in that form of the same insiders; rows it does not restate still stand.
- `owned_after` is what one ownership line holds after the row, not the insider's total.
  Holdings reported without a transaction are left out and counted in the notes.
- `filings_matching` counts the Forms 3, 4 and 5 in the dates asked in the filing list pages read.
  It is a lower bound when older pages were not read, and a note says so.
- Codes: `S` sale, `P` purchase, `A` grant, `M` exercise, `F` shares withheld to pay an exercise
  price or tax, `G` gift. `code_meaning` spells out every code.
- `as_of` is when the filing list was fetched; it is reused for up to 30 minutes.

## get_beneficial_owners: holders of more than 5%

`get_beneficial_owners` reads the Schedules 13D and 13G that `list_filings` finds for a company
and lists each holder's latest, largest stake first.

- A call reads at most 25 such filings, one request each: a structured filing's `primary_doc.xml`,
  or a free-text filing's index page for the holder's name. That is about 13 s of the call's 25 s,
  which the ticker file, the submissions file and up to 3 older filing list pages also draw on.
- With no `since` it reads the newest filings whatever their age: a 13G holder whose stake is
  stable may not have filed for years. With `since`, a note says that older holders are left out.
- Filings under the company's own account, whose accession numbers start with its CIK, are read
  last, with the reads left over: for a company that holds 5% of others, such as a bank, most are
  about its own stakes. Some are about the company itself, such as a founder's filed through it.
  A note counts those not read, and those that name another company as the subject.
- 13D holders may seek to influence the company; 13G holders are passive. A 13D is amended on any
  material change. Since 2024-09-30 a 13G is amended within 45 days after a quarter in which the
  stake changed materially; before that, once a year if it had changed. A holder whose latest
  filing reports under 5% no longer reports.
- A filing before 2024-12-18 is free text: it is listed with `structured: false` and no percent,
  and `get_filing` reads its stake. It may report an exit.
- A holder keeps its newest filing per class of stock (the class title up to its par value, with
  a class or series named after it, as in `Common Stock (Class A)`, kept, and the same class
  whether it is named before or after the title, as in `Class A Common Stock`). A note says when the
  listed holders report on different classes. A holder whose name appears
  under two CIKs, such as after a reorganisation, is listed under both, with a note.
- A joint filing is one record. `reporting_persons` lists each person with its own amount, and
  `stake_basis` says where the record's stake comes from: one person, one position all persons
  report with readable amounts, the 13G's own total in Item 4, or, when persons differ and no
  total is a number, the largest person's. Persons' amounts can overlap (a parent counts its funds' shares), so the
  group may hold more than the largest.
- A body that does not parse as a Schedule 13D or 13G is not cached and counts as unread.
- A title names the holder, the company, the form and the filing date, and the class of stock
  when the holder is listed for more than one.

## Routes

| Path | |
|---|---|
| `/mcp` | MCP over streamable HTTP, behind Zitadel sign-in |
| `/ready` | 200 while Postgres answers, 503 otherwise |
| `/probe`, `/health`, `/metrics` | Liveness, health and Prometheus metrics |
