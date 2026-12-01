from datetime import date
from datetime import datetime
from datetime import UTC
import re

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import Filer
from edgar_mcp.contexts.companies import main_tickers
from edgar_mcp.contexts.companies import resolve_cik
from edgar_mcp.contexts.filings import EIGHT_K_ITEM_TITLES
from edgar_mcp.contexts.filings import EightKItem
from edgar_mcp.contexts.filings import InvalidCursorError
from edgar_mcp.contexts.search.cursor import decode_cursor
from edgar_mcp.contexts.search.cursor import encode_cursor
from edgar_mcp.contexts.search.cursor import SearchPosition
from edgar_mcp.contexts.search.cursor import SearchSpec
from edgar_mcp.telemetry import SEC_SEARCH_FAILURES
from edgar_mcp.upstream import SEARCH_PAGE_SIZE
from edgar_mcp.upstream import SEARCH_WINDOW
from edgar_mcp.upstream import SearchHit
from edgar_mcp.upstream import SearchPage
from edgar_mcp.upstream import SearchSource
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

# "Apple Inc.  (AAPL)  (CIK 0000320193)", "PIMCO FUNDS (DELAWARE)  (CIK 0000810893)": the SEC
# puts two spaces before the tickers and the CIK, and one inside a name.
_DISPLAY_SUFFIX = re.compile(r"\s{2,}\([^)]*\)")
_DISPLAY_CIK = re.compile(r"\(CIK (\d+)\)\s*$")


class MixedFormsError(Exception):
    """Amendments listed with other forms, which the SEC's search can't combine."""

    def __init__(self, *, amendments: list[str], others: list[str]) -> None:
        super().__init__(
            f"Search {', '.join(amendments)} apart from {', '.join(others)}: the SEC's search "
            "can't combine amendments with other forms. A form matches its own amendments, so "
            f"`{amendments[0][:-2]}` includes `{amendments[0]}`."
        )


class SearchUnavailableError(Exception):
    """The SEC's full-text search failed, which is never "nothing matched"."""

    def __init__(self, error: UpstreamError) -> None:
        super().__init__(
            f"The SEC's full-text search is unavailable ({error}). Try again shortly, or use "
            "list_filings to browse a company's filings by form and date."
        )


async def search_filings(
    *,
    upstream: Upstream,
    query: str,
    companies: list[str],
    forms: list[str],
    since: date | None,
    until: date | None,
    limit: int,
    cursor: str | None,
) -> SearchFilingsResult:
    """Documents of SEC filings whose text matches `query`, most relevant first, from `cursor`."""
    ciks = sorted({await resolve_cik(upstream=upstream, company=company) for company in companies})
    spec = SearchSpec(
        query=query, ciks=ciks, forms=_searchable_forms(forms), since=since, until=until
    )
    position = (
        decode_cursor(cursor, spec=spec)
        if cursor
        else SearchPosition(offset=0, until=until or (datetime.now(UTC).date() if since else None))
    )
    offset = position.offset
    if offset >= SEARCH_WINDOW:
        raise InvalidCursorError
    first_page = offset - offset % SEARCH_PAGE_SIZE
    pages: list[SearchPage] = []
    for page_offset in range(first_page, min(offset + limit, SEARCH_WINDOW), SEARCH_PAGE_SIZE):
        try:
            answer = await upstream.full_text_search(
                query,
                ciks=ciks,
                forms=spec.forms,
                since=since,
                until=position.until,
                offset=page_offset,
            )
        except UpstreamError as error:
            SEC_SEARCH_FAILURES.inc()
            # Not chained: the SEC error under it names the URL, whose query is the user's text.
            raise SearchUnavailableError(error) from None
        pages.append(answer.value)
        if len(answer.value.hits.hits) < SEARCH_PAGE_SIZE:
            break
    hits = [hit for page in pages for hit in page.hits.hits]
    selected = hits[offset - first_page : offset - first_page + limit]
    tickers = await main_tickers(upstream=upstream)
    asked = set(ciks)
    total = pages[0].hits.total
    reachable = min(total.value, SEARCH_WINDOW)
    next_offset = offset + len(selected)
    return SearchFilingsResult(
        # A document the SEC lists without a filer can't be linked or read.
        hits=[_hit(hit, companies=asked, tickers=tickers) for hit in selected if hit.source.ciks],
        total=total.value,
        total_is_exact=total.relation == "eq",
        next_cursor=encode_cursor(spec, SearchPosition(offset=next_offset, until=position.until))
        if selected and next_offset < reachable
        else None,
        reason="no_matches" if total.value == 0 else None,
        notes=_notes(
            total_is_exact=total.relation == "eq", past_end=not selected and total.value > 0
        ),
    )


def _searchable_forms(forms: list[str]) -> list[str]:
    """`forms` without an amendment whose form is listed too. The SEC reads a listed `X/A` as
    "amendments only" for every form listed, so `10-K` with `10-K/A` would answer 10-K/As alone.
    """
    asked = {form.strip().upper() for form in forms}
    kept = sorted(form for form in asked if not form.endswith("/A") or form[:-2] not in asked)
    amendments = [form for form in kept if form.endswith("/A")]
    others = [form for form in kept if not form.endswith("/A")]
    if amendments and others:
        raise MixedFormsError(amendments=amendments, others=others)
    return kept


def _hit(hit: SearchHit, *, companies: set[int], tickers: dict[int, str]) -> FilingHit:
    source = hit.source
    accession, _, file = hit.id.partition(":")
    filers = _filers(source)
    # An insider's Form 4 lists the insider first, a Schedule 13G its subject company.
    chosen = next((filer for filer in filers if filer.cik in companies), filers[0])
    cik = chosen.cik
    company = CompanyRef(cik=cik, name=chosen.name, ticker=tickers.get(cik))
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
    page = f"{folder}/{source.xsl}/{file}" if source.xsl else f"{folder}/{file}"
    document_type = source.file_type or source.form
    return FilingHit(
        title=f"{chosen.name} {source.form}, {source.file_date.isoformat()}"
        + (f" ({document_type})" if document_type != source.form else ""),
        company=company,
        filers=filers,
        accession=accession,
        form=source.form,
        filed=source.file_date,
        period=source.period_ending,
        items=[EightKItem(code=code, title=EIGHT_K_ITEM_TITLES.get(code)) for code in source.items],
        document=file,
        document_type=document_type,
        description=source.file_description,
        url=page,
        filing_url=f"{folder}/{accession}-index.htm",
    )


def _filers(source: SearchSource) -> list[Filer]:
    names: dict[int, str] = {}
    for display_name in source.display_names:
        if match := _DISPLAY_CIK.search(display_name):
            names[int(match.group(1))] = _DISPLAY_SUFFIX.sub("", display_name).strip()
    return [Filer(cik=int(cik), name=names.get(int(cik), cik), role=None) for cik in source.ciks]


def _notes(*, total_is_exact: bool, past_end: bool) -> list[str]:
    notes = [
        "Hits are documents, most relevant first, not newest first. Read one with get_filing "
        "and its `find` to see the passage."
    ]
    if not total_is_exact:
        notes.append(
            f"More than {SEARCH_WINDOW:,} documents match, and the SEC pages only the first "
            f"{SEARCH_WINDOW:,}. Narrow the search with companies, forms or dates."
        )
    if past_end:
        notes.append("The cursor is past the last document the SEC pages.")
    return notes


class FilingHit(BaseModel):
    """A document of a filing that matched the search."""

    title: str = Field(
        description="`company`, form, date and the matching document's type, e.g. "
        "`Apple Inc. 10-K, 2026-11-03 (EX-23.1)`."
    )
    company: CompanyRef = Field(
        description="With `companies`, the one of them the filing lists; otherwise the first "
        "entity the SEC lists, which for an insider's form or a Schedule 13D or 13G can be the "
        "insider, the holder or the subject company."
    )
    filers: list[Filer] = Field(
        description="Every entity the filing lists, in the SEC's order; `role` is null, as the "
        "search does not say which is the filer."
    )
    accession: str = Field(
        description="The filing's accession number, which get_filing takes with the company."
    )
    form: str = Field(description="The filing's form, e.g. `10-K`, `10-K/A`, `8-K`.")
    filed: date = Field(description="When it was filed.")
    period: date | None = Field(description="The period it reports on, when the SEC gives one.")
    items: list[EightKItem] = Field(description="For an 8-K, the items it reports; else empty.")
    document: str = Field(
        description="The file that matched, e.g. `aapl-20260926.htm`; get_filing reads it as "
        "`document`."
    )
    document_type: str = Field(
        description="The SEC's type of that file, e.g. `10-K` for the main document, `EX-99.1`."
    )
    description: str | None = Field(description="The SEC's description of the file, if any.")
    url: str = Field(description="The matching document on sec.gov.")
    filing_url: str = Field(description="The filing's index page on sec.gov, listing every file.")


class SearchFilingsResult(BaseModel):
    hits: list[FilingHit] = Field(description="The matching documents, most relevant first.")
    total: int = Field(description="How many documents match, as the SEC counts them.")
    total_is_exact: bool = Field(
        description="False when more than 10,000 match: `total` is then a lower bound."
    )
    next_cursor: str | None = Field(
        description="Pass it as `cursor`, with the same query and filters, for the next hits; "
        "null when there are no more."
    )
    reason: str | None = Field(description="`no_matches` when nothing matched; otherwise null.")
    notes: list[str] = Field(description="How to read the result.")
