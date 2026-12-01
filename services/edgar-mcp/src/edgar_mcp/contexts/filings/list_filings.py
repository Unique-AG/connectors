"""A company's filings from the SEC's `submissions` JSON; the README has the paging rules."""

import base64
from collections import Counter
from collections.abc import AsyncGenerator, Iterator
from contextlib import aclosing
from datetime import date
from datetime import datetime
from typing import Self

from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyNotFoundError
from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.companies import resolve_cik
from edgar_mcp.contexts.companies import succession
from edgar_mcp.contexts.companies import succession_note
from edgar_mcp.contexts.filings.eight_k_items import EIGHT_K_ITEM_TITLES
from edgar_mcp.contexts.filings.models import EightKItem
from edgar_mcp.contexts.filings.models import FilingRef
from edgar_mcp.upstream import Fetched
from edgar_mcp.upstream import FilingColumns
from edgar_mcp.upstream import Submissions
from edgar_mcp.upstream import SubmissionsFile
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

# Older filings come in pages of up to a few thousand each; a call reads at most this many.
_MAX_OLDER_PAGES = 3
# Forms the SEC renamed. Either name lists both: SC 13D became SCHEDULE 13D in December 2024.
_RENAMED_FORMS = {"SCHEDULE 13D": "SC 13D", "SCHEDULE 13G": "SC 13G", "10-K405": "10-K"}


async def list_filings(
    *,
    upstream: Upstream,
    company: str,
    forms: list[str] | None,
    since: date | None,
    until: date | None,
    cursor: str | None,
    limit: int,
) -> ListFilingsResult:
    """A company's filings, newest first, filtered by form (with its amendments) and filing date."""
    read = await read_filings(
        upstream=upstream,
        company=company,
        forms=forms,
        since=since,
        until=until,
        cursor=cursor,
        limit=limit,
    )
    return read.listing


def cursor_after(filing: FilingRef) -> str:
    """The cursor that continues a listing after `filing`."""
    return _Cursor(filed=filing.filed, accession=filing.accession).encode()


async def read_filings(
    *,
    upstream: Upstream,
    company: str,
    forms: list[str] | None,
    since: date | None,
    until: date | None,
    cursor: str | None,
    limit: int,
) -> FilingsRead:
    """list_filings, with how many filings in the pages it read match."""
    cik = await resolve_cik(upstream=upstream, company=company)
    answer = await _submissions(upstream=upstream, cik=cik, company=company)
    submissions = answer.value
    resume = _ResumePoint(_Cursor.decode(cursor) if cursor else None)
    requested = [_RequestedForm.parse(form) for form in forms] if forms else None
    reader = _FilingReader(
        upstream=upstream, cik=cik, submissions=submissions, resume=resume, since=since, until=until
    )
    listed: list[_Row] = []
    cut_short = False
    async with aclosing(reader.rows()) as rows:
        async for row in rows:
            if not _wanted(row.form, row.filed, forms=requested, since=since, until=until):
                continue
            if len(listed) == limit:
                cut_short = True
                break
            listed.append(row)
    company_ref = CompanyRef(
        cik=cik,
        name=submissions.name,
        ticker=submissions.tickers[0] if submissions.tickers else None,
    )
    next_cursor = _next_cursor(listed=listed, cut_short=cut_short, reader=reader)
    form_counts = Counter(form for columns in reader.pages_read for form in columns.form)
    listing = ListFilingsResult(
        company=company_ref,
        filings=[_filing_ref(row, company=company_ref) for row in listed],
        next_cursor=next_cursor,
        form_counts=dict(form_counts.most_common()),
        reason="no_matching_filings" if not listed and next_cursor is None else None,
        as_of=answer.fetched_at,
        notes=_notes(
            submissions=submissions,
            requested=requested,
            since=since,
            form_counts=form_counts,
            reader=reader,
            unread_matches=not listed and next_cursor is not None,
        )
        + _succession_notes(cik, submissions),
    )
    return FilingsRead(
        listing=listing,
        matching=sum(
            _wanted(form, filed, forms=requested, since=since, until=until)
            for columns in reader.pages_read
            for form, filed in zip(columns.form, columns.filing_date, strict=True)
        ),
        every_page_read=not any(
            (since is None or page.filing_to >= since)
            and (until is None or page.filing_from <= until)
            for page in reader.unread_pages
        ),
    )


def cursor_filed(cursor: str) -> date:
    """The filing date a `next_cursor` stopped at: filings filed on or before it may be unread."""
    return _Cursor.decode(cursor).filed


async def _submissions(*, upstream: Upstream, cik: int, company: str) -> Fetched[Submissions]:
    try:
        return await upstream.submissions(cik)
    except UpstreamError as error:
        if error.status == 404:
            raise CompanyNotFoundError(company) from error
        raise


def _wanted(
    form: str,
    filed: date,
    *,
    forms: list[_RequestedForm] | None,
    since: date | None,
    until: date | None,
) -> bool:
    if forms is not None and not any(requested.matches(form) for requested in forms):
        return False
    return (since is None or filed >= since) and (until is None or filed <= until)


def _next_cursor(*, listed: list[_Row], cut_short: bool, reader: _FilingReader) -> str | None:
    """After the last filing listed when more matched, else after the last one read."""
    if cut_short:
        return _Cursor.after(listed[-1]).encode()
    if reader.last_read is not None and reader.unread_pages_in_range():
        return _Cursor.after(reader.last_read).encode()
    return None


def _filing_ref(row: _Row, *, company: CompanyRef) -> FilingRef:
    folder = f"https://www.sec.gov/Archives/edgar/data/{row.cik}/{row.accession.replace('-', '')}"
    return FilingRef(
        title=f"{company.name} {row.form}, {row.filed.isoformat()}",
        accession=row.accession,
        form=row.form,
        filed=row.filed,
        period=row.period,
        items=_eight_k_items(row),
        description=row.description or None,
        url=f"{folder}/{row.accession}-index.htm",
        document_url=f"{folder}/{row.document}" if row.document else f"{folder}/",
    )


def _eight_k_items(row: _Row) -> list[EightKItem]:
    """An 8-K's items from codes such as `2.02,9.01`; other forms' codes are not 8-K items."""
    if not row.form.startswith("8-K"):
        return []
    codes = (code.strip() for code in row.items.split(","))
    return [EightKItem(code=code, title=EIGHT_K_ITEM_TITLES.get(code)) for code in codes if code]


def _succession_notes(cik: int, submissions: Submissions) -> list[str]:
    found = succession(cik, submissions)
    return [succession_note(submissions.name, found)] if found else []


def _notes(
    *,
    submissions: Submissions,
    requested: list[_RequestedForm] | None,
    since: date | None,
    form_counts: Counter[str],
    reader: _FilingReader,
    unread_matches: bool,
) -> list[str]:
    notes: list[str] = []
    covered_from = min(min(page.filing_date, default=date.max) for page in reader.pages_read)
    if reader.unread_pages:
        earlier = "an `until`" if since is None else "a `since` and an `until`"
        notes.append(
            f"form_counts covers the filings since {covered_from.isoformat()}; the company has "
            f"older ones. Pass {earlier} before that day to read further back."
        )
    if unread_matches:
        notes.append(
            "None of the filings read match. Older ones were not read: pass `next_cursor` to "
            "read them."
        )
    if requested:
        unseen = [
            form.name for form in requested if not any(form.matches(filed) for filed in form_counts)
        ]
        if unseen:
            notes.append(
                f"{submissions.name} has filed no {', '.join(sorted(unseen))}"
                f"{' in the filings read' if reader.unread_pages else ''}. form_counts lists "
                "the forms it has filed."
            )
    return notes


class _Row(BaseModel):
    """One filing, as one index across the SEC's columns."""

    cik: int
    accession: str
    form: str
    filed: date
    period: date | None
    items: str
    document: str
    description: str


class _RequestedForm(BaseModel):
    """A form the caller asked for. `10-K` matches its amendments too; `10-K/A` only them."""

    name: str
    base: str
    amendments_only: bool

    @classmethod
    def parse(cls, text: str) -> Self:
        name = text.strip().upper()
        return cls(name=name, base=_base_form(name), amendments_only=name.endswith("/A"))

    def matches(self, form: str) -> bool:
        return _base_form(form) == self.base and (form.endswith("/A") or not self.amendments_only)


def _base_form(form: str) -> str:
    unamended = form.removesuffix("/A")
    return _RENAMED_FORMS.get(unamended, unamended)


class _Cursor(BaseModel):
    """The last filing listed, or read when no more matched; the next call starts after it."""

    filed: date
    accession: str = Field(pattern=r"^\d{10}-\d{2}-\d{6}$")

    @classmethod
    def after(cls, row: _Row) -> Self:
        return cls(filed=row.filed, accession=row.accession)

    @classmethod
    def decode(cls, text: str) -> Self:
        try:
            filed, accession = base64.urlsafe_b64decode(text.encode()).decode().split("|")
            return cls.model_validate({"filed": filed, "accession": accession})
        except ValueError as error:
            raise InvalidCursorError from error

    def encode(self) -> str:
        return base64.urlsafe_b64encode(f"{self.filed}|{self.accession}".encode()).decode()


class _ResumePoint:
    """Skips every filing up to and including the cursor's, in the order the SEC lists them."""

    def __init__(self, cursor: _Cursor | None) -> None:
        self._cursor: _Cursor | None = cursor

    def until(self, until: date | None) -> date | None:
        """The latest filing date the call can list, for choosing the pages to read."""
        if self._cursor is None:
            return until
        return self._cursor.filed if until is None else min(until, self._cursor.filed)

    def skips(self, row: _Row) -> bool:
        if self._cursor is None:
            return False
        if row.filed < self._cursor.filed:
            self._cursor = None
            return False
        if row.accession == self._cursor.accession:
            self._cursor = None
        return True


class _FilingReader:
    """A company's filings newest first after `resume`, at most `_MAX_OLDER_PAGES` older pages."""

    def __init__(
        self,
        *,
        upstream: Upstream,
        cik: int,
        submissions: Submissions,
        resume: _ResumePoint,
        since: date | None,
        until: date | None,
    ) -> None:
        self._upstream: Upstream = upstream
        self._cik: int = cik
        self._resume: _ResumePoint = resume
        self._since: date | None = since
        self._until: date | None = resume.until(until)
        self._older_pages_used: int = 0
        self.pages_read: list[FilingColumns] = [submissions.filings.recent]
        self.unread_pages: list[SubmissionsFile] = sorted(
            submissions.filings.files, key=lambda page: page.filing_to, reverse=True
        )
        self.last_read: _Row | None = None

    async def rows(self) -> AsyncGenerator[_Row]:
        for row in self._after_resume(self.pages_read[0]):
            yield row
        while self._older_pages_used < _MAX_OLDER_PAGES and (page := self._next_page()) is not None:
            self.unread_pages.remove(page)
            columns = (await self._upstream.submissions_page(page.name)).value
            self.pages_read.append(columns)
            used = False
            for row in self._after_resume(columns):
                if not used:
                    used = True
                    self._older_pages_used += 1
                yield row

    def unread_pages_in_range(self) -> bool:
        return self._next_page() is not None

    def _after_resume(self, columns: FilingColumns) -> Iterator[_Row]:
        for row in _rows(columns, cik=self._cik):
            self.last_read = row
            if not self._resume.skips(row):
                yield row

    def _next_page(self) -> SubmissionsFile | None:
        return next(
            (
                page
                for page in self.unread_pages
                if (self._since is None or page.filing_to >= self._since)
                and (self._until is None or page.filing_from <= self._until)
            ),
            None,
        )


def _rows(columns: FilingColumns, *, cik: int) -> Iterator[_Row]:
    for index, form in enumerate(columns.form):
        yield _Row(
            cik=cik,
            accession=columns.accession_number[index],
            form=form,
            filed=columns.filing_date[index],
            period=columns.report_date[index],
            items=columns.items[index],
            document=columns.primary_document[index],
            description=columns.primary_doc_description[index],
        )


class InvalidCursorError(Exception):
    """A cursor that no call of list_filings or search_filings made, or one for other arguments."""

    def __init__(self) -> None:
        super().__init__("Invalid cursor; call again without it.")


class ListFilingsResult(BaseModel):
    company: CompanyRef = Field(description="The filer.")
    filings: list[FilingRef] = Field(description="The filings that match, newest first.")
    next_cursor: str | None = Field(
        description="Set when more matching filings may exist: pass it as `cursor`, with the "
        "same other arguments, to list them."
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


class FilingsRead(BaseModel):
    listing: ListFilingsResult
    # Filings that match, before the cursor and past `limit` too, in the pages read.
    matching: int
    # False when pages of the dates asked were left unread, so more filings may match.
    every_page_read: bool
