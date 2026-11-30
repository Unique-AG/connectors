from collections import Counter
from datetime import date
from datetime import datetime
from datetime import timedelta

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyNotFoundError
from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import resolve_cik
from edgar_mcp.contexts.filings.eight_k_items import EIGHT_K_ITEM_TITLES
from edgar_mcp.contexts.filings.models import EightKItem
from edgar_mcp.contexts.filings.models import FilingRef
from edgar_mcp.upstream import FilingColumns
from edgar_mcp.upstream import Submissions
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

# Older filings come in pages of up to a few thousand each; a call reads at most this many.
_MAX_OLDER_PAGES = 3


async def list_filings(
    *,
    upstream: Upstream,
    company: str,
    forms: list[str] | None,
    since: date | None,
    until: date | None,
    limit: int,
) -> ListFilingsResult:
    """A company's filings, newest first, filtered by form and filing date. A form matches its
    amendments too (`10-K` matches `10-K/A`). Reads the company's newest filings, and its older
    pages only while the filters reach back into them.
    """
    cik = await resolve_cik(upstream=upstream, company=company)
    try:
        answer = await upstream.submissions(cik)
    except UpstreamError as error:
        if error.status == 404:
            raise CompanyNotFoundError(company) from error
        raise
    submissions = answer.value
    wanted = {form.strip().upper() for form in forms} if forms else None
    pages = [submissions.filings.recent]
    older = sorted(submissions.filings.files, key=lambda page: page.filing_to, reverse=True)
    matches = _matching(pages[0], cik=cik, wanted=wanted, since=since, until=until)
    while len(matches) <= limit and older and len(pages) <= _MAX_OLDER_PAGES:
        page, older = older[0], older[1:]
        if since is not None and page.filing_to < since:
            older = []
            break
        if until is not None and page.filing_from > until:
            continue
        columns = (await upstream.submissions_page(page.name)).value
        pages.append(columns)
        matches += _matching(columns, cik=cik, wanted=wanted, since=since, until=until)
    more_pages = any(
        (since is None or page.filing_to >= since) and (until is None or page.filing_from <= until)
        for page in older
    )
    company_ref = CompanyRef(
        cik=cik,
        name=submissions.name,
        ticker=submissions.tickers[0] if submissions.tickers else None,
    )
    filings = [_filing_ref(row, company=company_ref) for row in matches[:limit]]
    form_counts = Counter(form for columns in pages for form in columns.form)
    return ListFilingsResult(
        company=company_ref,
        filings=filings,
        more_before=_more_before(matches, limit=limit, more_pages=more_pages),
        form_counts=dict(form_counts.most_common()),
        reason="no_matching_filings" if not filings else None,
        as_of=answer.fetched_at,
        notes=_notes(
            submissions=submissions,
            wanted=wanted,
            form_counts=form_counts,
            covered_from=min(min(page.filing_date, default=date.max) for page in pages),
            more_pages=more_pages,
        ),
    )


class _Row(BaseModel):
    cik: int
    accession: str
    form: str
    filed: date
    period: date | None
    items: str
    document: str
    description: str


def _matching(
    columns: FilingColumns,
    *,
    cik: int,
    wanted: set[str] | None,
    since: date | None,
    until: date | None,
) -> list[_Row]:
    rows: list[_Row] = []
    for index, form in enumerate(columns.form):
        filed = columns.filing_date[index]
        if wanted is not None and form.removesuffix("/A") not in wanted and form not in wanted:
            continue
        if (since is not None and filed < since) or (until is not None and filed > until):
            continue
        rows.append(
            _Row(
                cik=cik,
                accession=columns.accession_number[index],
                form=form,
                filed=filed,
                period=columns.report_date[index],
                items=columns.items[index],
                document=columns.primary_document[index],
                description=columns.primary_doc_description[index],
            )
        )
    return rows


def _filing_ref(row: _Row, *, company: CompanyRef) -> FilingRef:
    folder = f"https://www.sec.gov/Archives/edgar/data/{row.cik}/{row.accession.replace('-', '')}"
    codes = [code.strip() for code in row.items.split(",") if code.strip()]
    return FilingRef(
        title=f"{company.name} {row.form}, {row.filed.isoformat()}",
        accession=row.accession,
        form=row.form,
        filed=row.filed,
        period=row.period,
        items=[EightKItem(code=code, title=EIGHT_K_ITEM_TITLES.get(code, "")) for code in codes],
        description=row.description or None,
        url=f"{folder}/{row.accession}-index.htm",
        document_url=f"{folder}/{row.document}" if row.document else f"{folder}/",
    )


def _more_before(matches: list[_Row], *, limit: int, more_pages: bool) -> date | None:
    if len(matches) > limit:
        return matches[limit].filed
    if more_pages and matches:
        return matches[-1].filed - timedelta(days=1)
    return None


def _notes(
    *,
    submissions: Submissions,
    wanted: set[str] | None,
    form_counts: Counter[str],
    covered_from: date,
    more_pages: bool,
) -> list[str]:
    notes: list[str] = []
    if more_pages:
        notes.append(
            f"form_counts covers the filings since {covered_from.isoformat()}; the company has "
            "older ones. Pass `until` to read further back."
        )
    if wanted:
        unseen = sorted(
            form
            for form in wanted
            if not any(filed.removesuffix("/A") == form for filed in form_counts)
        )
        if unseen:
            notes.append(
                f"{submissions.name} has filed no {', '.join(unseen)}"
                f"{' in the filings read' if more_pages else ''}. form_counts lists the forms it "
                "has filed."
            )
    return notes


class ListFilingsResult(BaseModel):
    company: CompanyRef = Field(description="The filer.")
    filings: list[FilingRef] = Field(description="The filings that match, newest first.")
    more_before: date | None = Field(
        description="Set when more matching filings may exist before the oldest listed: pass it "
        "as `until` to list them."
    )
    form_counts: dict[str, int] = Field(
        description="Every form in the filings read, with how many, whatever the filters, most "
        "frequent first."
    )
    reason: str | None = Field(
        description="`no_matching_filings` when nothing matched the filters; otherwise null."
    )
    as_of: datetime = Field(
        description="When the list was fetched from the SEC; it is reused for up to 30 minutes."
    )
    notes: list[str] = Field(description="How to read the result.")
