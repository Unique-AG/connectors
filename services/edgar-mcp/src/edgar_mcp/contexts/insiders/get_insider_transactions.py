import asyncio
from collections import Counter
from datetime import date

from pydantic import BaseModel

from edgar_mcp.contexts.filings import cursor_after
from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.filings import FilingsRead
from edgar_mcp.contexts.filings import read_filings
from edgar_mcp.contexts.insiders.codes import TRANSACTION_CODES
from edgar_mcp.contexts.insiders.models import GetInsiderTransactionsResult
from edgar_mcp.contexts.insiders.models import Insider
from edgar_mcp.contexts.insiders.models import InsiderFiling
from edgar_mcp.contexts.insiders.models import InsiderTransaction
from edgar_mcp.upstream import OwnershipDocument
from edgar_mcp.upstream import ReportingOwner
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

_FORMS = ["3", "4", "5"]
# About 20k tokens: past it, the answer stops at the last whole filing before it.
_MAX_ANSWER_BYTES = 80_000


async def get_insider_transactions(
    *,
    upstream: Upstream,
    company: str,
    since: date | None,
    until: date | None,
    filings: int,
    cursor: str | None,
) -> GetInsiderTransactionsResult:
    """The transactions on the company's newest `filings` Forms 3, 4 and 5, and a cursor on."""
    read = await read_filings(
        upstream=upstream,
        company=company,
        forms=_FORMS,
        since=since,
        until=until,
        cursor=cursor,
        limit=filings,
    )
    cik = read.listing.company.cik
    documents = await _ownership_documents(upstream=upstream, cik=cik, filings=read.listing.filings)
    candidates = [
        _ReadFiling.of(filing, document, cik=cik)
        for filing, document in zip(read.listing.filings, documents, strict=True)
    ]
    # The rows alone estimate the size; the whole answer, notes and numbered titles included, is
    # what must fit, so a filing more is dropped while it doesn't.
    keep = len(_within_size_cap(candidates))
    while True:
        result = _result(read, answered=candidates[:keep])
        if keep <= 1 or len(result.model_dump_json().encode()) <= _MAX_ANSWER_BYTES:
            return result
        keep -= 1


def _result(read: FilingsRead, *, answered: list[_ReadFiling]) -> GetInsiderTransactionsResult:
    listed = read.listing
    cut_by_size = len(answered) < len(listed.filings)
    next_cursor = cursor_after(answered[-1].filing) if cut_by_size else listed.next_cursor
    transactions = _unique_titles([row for filing in answered for row in filing.transactions])
    return GetInsiderTransactionsResult(
        company=listed.company,
        transactions=transactions,
        filings=[filing.record for filing in answered if filing.record is not None],
        filings_read=len(answered),
        filings_matching=read.matching,
        next_cursor=next_cursor,
        reason=listed.reason,
        as_of=listed.as_of,
        notes=_notes(
            company=listed.company.name,
            answered=answered,
            listed=len(listed.filings),
            next_cursor=next_cursor,
            matching=read.matching,
            every_page_read=read.every_page_read,
        ),
    )


class _ReadFiling(BaseModel):
    """A listed filing, and what its ownership XML gave."""

    filing: FilingRef
    # None when it has no readable ownership XML.
    document: OwnershipDocument | None
    # None when it has none, or when the company is an insider in it, not the issuer.
    record: InsiderFiling | None
    transactions: list[InsiderTransaction]

    @classmethod
    def of(cls, filing: FilingRef, document: OwnershipDocument | None, *, cik: int) -> _ReadFiling:
        if document is None or document.issuer_cik != cik:
            return cls(filing=filing, document=document, record=None, transactions=[])
        transactions = _transactions(filing, document)
        cited = {footnote for row in transactions for footnote in row.footnotes}
        return cls(
            filing=filing,
            document=document,
            record=InsiderFiling(
                title=f"{_insider_names(document)}, Form {filing.form} filed {filing.filed}",
                accession=filing.accession,
                form=filing.form,
                filed=filing.filed,
                amends_filed=document.original_filed,
                insiders=[_insider(owner) for owner in document.owners],
                under_10b5_1_plan=document.under_10b5_1_plan,
                footnotes={key: text for key, text in document.footnotes.items() if key in cited},
                remarks=document.remarks,
                url=filing.document_url,
            ),
            transactions=transactions,
        )

    def size(self) -> int:
        return sum(len(row.model_dump_json().encode()) for row in self.transactions) + (
            len(self.record.model_dump_json().encode()) if self.record is not None else 0
        )


async def _ownership_documents(
    *, upstream: Upstream, cik: int, filings: list[FilingRef]
) -> list[OwnershipDocument | None]:
    """Each filing's ownership XML, read at once; None for a filing without a readable one."""

    async def read(filing: FilingRef) -> OwnershipDocument | None:
        file = filing.document_url.rsplit("/", 1)[-1]
        if not file.lower().endswith(".xml"):
            return None
        try:
            return await upstream.ownership(cik, filing.accession, file)
        except UpstreamError as error:
            if error.status == 404:
                return None
            raise

    try:
        async with asyncio.TaskGroup() as reading:
            tasks = [reading.create_task(read(filing)) for filing in filings]
    except ExceptionGroup as failed:
        # The first failure, such as the SEC being busy, as the caller would see it alone.
        raise failed.exceptions[0] from failed
    return [task.result() for task in tasks]


def _within_size_cap(filings: list[_ReadFiling]) -> list[_ReadFiling]:
    """The filings, newest first, whose rows fit under the cap; always the first."""
    kept: list[_ReadFiling] = []
    total = 0
    for filing in filings:
        total += filing.size()
        if kept and total > _MAX_ANSWER_BYTES:
            break
        kept.append(filing)
    return kept


def _transactions(filing: FilingRef, document: OwnershipDocument) -> list[InsiderTransaction]:
    names = _insider_names(document)
    return [
        InsiderTransaction(
            title=_row_title(
                names,
                filing,
                code=row.code,
                shares=row.shares,
                when=row.date,
                derivative=row.derivative,
            ),
            accession=filing.accession,
            form=filing.form,
            filed=filing.filed,
            amends_filed=document.original_filed,
            transaction_date=row.date,
            code=row.code,
            code_meaning=TRANSACTION_CODES.get(row.code) if row.code else None,
            security=row.security,
            derivative=row.derivative,
            shares=row.shares,
            price=row.price,
            exercise_price=row.exercise_price,
            underlying_shares=row.underlying_shares,
            acquired=row.acquired,
            owned_after=row.owned_after,
            direct=row.direct,
            ownership_nature=row.ownership_nature,
            footnotes=row.footnote_ids,
            url=filing.document_url,
        )
        for row in document.transactions
    ]


def _row_title(
    names: str,
    filing: FilingRef,
    *,
    code: str | None,
    shares: float | None,
    when: date | None,
    derivative: bool,
) -> str:
    """E.g. `Doe Jane: M 1,000 sh on 2026-11-21 (derivative), Form 4 filed 2026-11-25`."""
    what = [
        code or "?",
        *([f"{shares:,.0f} sh" if shares.is_integer() else f"{shares:,} sh"] if shares else []),
        *([f"on {when}"] if when else []),
        *(["(derivative)"] if derivative else []),
    ]
    return f"{names}: {' '.join(what)}, Form {filing.form} filed {filing.filed}"


def _unique_titles(transactions: list[InsiderTransaction]) -> list[InsiderTransaction]:
    """Numbers the rows of a form that would share a title: a citation is its title and link."""
    totals = Counter((row.title, row.url) for row in transactions)
    seen: Counter[tuple[str, str]] = Counter()
    numbered: list[InsiderTransaction] = []
    for row in transactions:
        key = (row.title, row.url)
        seen[key] += 1
        title = row.title if totals[key] == 1 else f"{row.title} ({seen[key]})"
        numbered.append(row.model_copy(update={"title": title}))
    return numbered


def _insider_names(document: OwnershipDocument) -> str:
    names = [owner.name or f"CIK {owner.cik}" for owner in document.owners]
    if not names:
        return "Unnamed insider"
    if len(names) > 2:
        return f"{names[0]} and {len(names) - 1} others"
    return " and ".join(names)


def _insider(owner: ReportingOwner) -> Insider:
    roles = [
        *(["Director"] if owner.is_director else []),
        *([owner.officer_title or "Officer"] if owner.is_officer else []),
        *(["10% owner"] if owner.is_ten_percent_owner else []),
        *([owner.other_text or "Other"] if owner.is_other else []),
    ]
    return Insider(cik=owner.cik, name=owner.name, relationship=", ".join(roles) or None)


def _notes(
    *,
    company: str,
    answered: list[_ReadFiling],
    listed: int,
    next_cursor: str | None,
    matching: int,
    every_page_read: bool,
) -> list[str]:
    notes: list[str] = []
    if len(answered) < listed:
        notes.append(
            f"The answer stops after {len(answered)} of the {listed} filings read, to stay "
            "within its size limit. Pass `next_cursor` as `cursor` for the rest."
        )
    elif next_cursor is not None and answered:
        notes.append(
            f"The list is partial: it holds the newest {len(answered)} Form 3, 4 and 5 filings "
            "in the dates asked. Pass `next_cursor` as `cursor` for older ones."
        )
    elif next_cursor is not None:
        notes.append(
            "None of the filings read are a Form 3, 4 or 5 in the dates asked. Older ones were "
            "not read: pass `next_cursor` as `cursor` to read them."
        )
    if not every_page_read:
        notes.append(
            f"At least {matching} Form 3, 4 and 5 filings match: older pages of the SEC's "
            "filing list were not read."
        )
    if amendments := sum(1 for filing in answered if filing.record and filing.record.amends_filed):
        notes.append(
            f"{amendments} of the filings are amendments. An amendment replaces the rows it "
            "restates in the form of the same insiders filed on its `amends_filed` day: count "
            "those once, from the amendment. Rows it does not restate still stand."
        )
    if elsewhere := sum(1 for filing in answered if filing.document and not filing.record):
        notes.append(
            f"{elsewhere} of the filings read report {company} as the insider, trading another "
            "company's stock; they are left out."
        )
    if unread := sum(1 for filing in answered if filing.document is None):
        notes.append(
            f"{unread} of the filings read have no readable ownership XML, such as forms filed "
            "on paper; read them with get_filing."
        )
    issuer_documents = [filing.document for filing in answered if filing.record and filing.document]
    if holdings_only := sum(1 for document in issuer_documents if not document.transactions):
        notes.append(f"{holdings_only} of the filings read report holdings only.")
    if holdings := sum(document.holdings for document in issuer_documents):
        notes.append(
            f"{holdings} holdings, positions reported without a transaction such as shares a "
            "trust holds, are left out; `owned_after` does not include them. They are on the "
            "linked forms."
        )
    return notes
