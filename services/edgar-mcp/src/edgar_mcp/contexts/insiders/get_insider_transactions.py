import asyncio
from datetime import date

from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.filings import read_filings
from edgar_mcp.contexts.insiders.codes import TRANSACTION_CODES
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
    listed = read.listing
    cik = listed.company.cik
    documents = await _ownership_documents(upstream=upstream, cik=cik, filings=listed.filings)
    transactions = [
        transaction
        for filing, document in zip(listed.filings, documents, strict=True)
        if document is not None and document.issuer_cik == cik
        for transaction in _transactions(filing, document)
    ]
    return GetInsiderTransactionsResult(
        company=listed.company,
        transactions=transactions,
        filings_read=len(listed.filings),
        filings_matching=read.matching,
        next_cursor=listed.next_cursor,
        reason=listed.reason,
        as_of=listed.as_of,
        notes=_notes(
            company=listed.company.name,
            documents=documents,
            cik=cik,
            next_cursor=listed.next_cursor,
            matching=read.matching,
            every_page_read=read.every_page_read,
        ),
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
    next_cursor: str | None,
    matching: int,
    every_page_read: bool,
) -> list[str]:
    notes: list[str] = []
    if next_cursor is not None and documents:
        notes.append(
            f"The list is partial: it holds the newest {len(documents)} Form 3, 4 and 5 filings "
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
    if elsewhere := sum(1 for doc in documents if doc is not None and doc.issuer_cik != cik):
        notes.append(
            f"{elsewhere} of the filings read report {company} as the insider, trading another "
            "company's stock; they are left out."
        )
    if unread := sum(1 for doc in documents if doc is None):
        notes.append(
            f"{unread} of the filings read have no readable ownership XML, such as forms filed "
            "on paper; read them with get_filing."
        )
    parsed = [doc for doc in documents if doc is not None]
    if holdings_only := sum(1 for doc in parsed if not doc.transactions):
        notes.append(f"{holdings_only} of the filings read report holdings only.")
    return notes
