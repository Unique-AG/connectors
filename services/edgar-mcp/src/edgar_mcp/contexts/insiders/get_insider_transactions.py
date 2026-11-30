import asyncio
from datetime import date

from edgar_mcp.contexts.companies import resolve_cik
from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.filings import list_filings
from edgar_mcp.contexts.insiders.codes import TRANSACTION_CODES
from edgar_mcp.contexts.insiders.cursor import decode_cursor
from edgar_mcp.contexts.insiders.cursor import encode_cursor
from edgar_mcp.contexts.insiders.cursor import Position
from edgar_mcp.contexts.insiders.models import GetInsiderTransactionsResult
from edgar_mcp.contexts.insiders.models import InsiderTransaction
from edgar_mcp.upstream import OwnershipDocument
from edgar_mcp.upstream import ReportingOwner
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

_FORMS = ["3", "4", "5"]


async def get_insider_transactions(
    *,
    upstream: Upstream,
    company: str,
    since: date | None,
    until: date | None,
    filings: int,
    cursor: str | None,
) -> GetInsiderTransactionsResult:
    """The transactions on the company's newest `filings` Forms 3, 4 and 5 in the dates asked,
    one request per filing, and a cursor to the older ones. A filing in which the company is the
    insider rather than the issuer, such as a fund reporting its stake in another company, is
    left out.
    """
    position = None
    if cursor:
        position = decode_cursor(cursor, cik=await resolve_cik(upstream=upstream, company=company))
    skip = position.skip if position else 0
    listed = await list_filings(
        upstream=upstream,
        company=company,
        forms=_FORMS,
        since=since,
        until=position.until if position else until,
        cursor=None,
        limit=filings + skip,
    )
    cik = listed.company.cik
    chosen = listed.filings[skip:]
    documents = await _ownership_documents(upstream=upstream, cik=cik, filings=chosen)
    transactions = [
        transaction
        for filing, document in zip(chosen, documents, strict=True)
        if document is not None and document.issuer_cik == cik
        for transaction in _transactions(filing, document)
    ]
    next_cursor = None
    if listed.next_cursor is not None and listed.filings:
        last = listed.filings[-1].filed
        next_cursor = encode_cursor(
            Position(
                cik=cik,
                until=last,
                skip=sum(1 for filing in listed.filings if filing.filed == last),
            )
        )
    return GetInsiderTransactionsResult(
        company=listed.company,
        transactions=transactions,
        filings_read=len(chosen),
        next_cursor=next_cursor,
        reason="no_matching_filings" if not chosen else None,
        notes=_notes(
            company=listed.company.name,
            documents=documents,
            cik=cik,
            partial=next_cursor is not None,
            read=len(chosen),
        ),
    )


async def _ownership_documents(
    *, upstream: Upstream, cik: int, filings: list[FilingRef]
) -> list[OwnershipDocument | None]:
    """Each filing's ownership XML, read at once: the pacer spaces the requests. None for a
    filing without one, such as a form filed on paper before 2003.
    """

    async def read(filing: FilingRef) -> OwnershipDocument | None:
        file = filing.document_url.rsplit("/", 1)[-1]
        if not file.lower().endswith(".xml"):
            return None
        try:
            return (await upstream.ownership(cik, filing.accession, file)).value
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


def _transactions(filing: FilingRef, document: OwnershipDocument) -> list[InsiderTransaction]:
    insider = " and ".join(owner.name for owner in document.owners) or "Unknown"
    first = document.owners[0] if document.owners else None
    return [
        InsiderTransaction(
            title=f"{insider}, Form {filing.form} filed {filing.filed.isoformat()}",
            insider=insider,
            insider_cik=first.cik if first else 0,
            relationship=_relationship(first) if first else "",
            form=filing.form,
            filed=filing.filed,
            transaction_date=row.date,
            code=row.code,
            code_meaning=TRANSACTION_CODES.get(row.code, ""),
            security=row.security,
            derivative=row.derivative,
            shares=row.shares,
            price=row.price,
            acquired=row.acquired,
            owned_after=row.owned_after,
            direct=row.direct,
            accession=filing.accession,
            url=filing.document_url,
        )
        for row in document.transactions
    ]


def _relationship(owner: ReportingOwner) -> str:
    roles = [
        *(["Director"] if owner.is_director else []),
        *([owner.officer_title or "Officer"] if owner.is_officer else []),
        *(["10% owner"] if owner.is_ten_percent_owner else []),
        *([owner.other_text or "Other"] if owner.is_other else []),
    ]
    return ", ".join(roles)


def _notes(
    *,
    company: str,
    documents: list[OwnershipDocument | None],
    cik: int,
    partial: bool,
    read: int,
) -> list[str]:
    notes: list[str] = []
    if partial:
        notes.append(
            f"The list is partial: it holds the newest {read} Form 3, 4 and 5 filings in the "
            "dates asked. Pass `next_cursor` as `cursor` for older ones."
        )
    if elsewhere := sum(1 for doc in documents if doc is not None and doc.issuer_cik != cik):
        notes.append(
            f"{elsewhere} of the filings read report {company} as the insider, trading another "
            "company's stock; they are left out."
        )
    if unread := sum(1 for doc in documents if doc is None):
        notes.append(
            f"{unread} of the filings read have no ownership XML, such as forms filed on paper; "
            "read them with get_filing."
        )
    parsed = [doc for doc in documents if doc is not None]
    if parsed and not any(doc.transactions for doc in parsed):
        notes.append(
            "The filings read report holdings only, no transactions: a Form 3 states what an "
            "insider owns on taking the role."
        )
    return notes
