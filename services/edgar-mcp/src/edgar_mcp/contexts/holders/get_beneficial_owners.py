import asyncio
from collections.abc import Coroutine, Iterable
from datetime import date

from pydantic import BaseModel

from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.filings import list_filings
from edgar_mcp.contexts.holders.models import BeneficialOwner
from edgar_mcp.contexts.holders.models import GetBeneficialOwnersResult
from edgar_mcp.upstream import BeneficialOwnershipReport
from edgar_mcp.upstream import FilingIndex
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

_FORMS = ["SC 13D", "SC 13G", "SCHEDULE 13D", "SCHEDULE 13G"]
# One request each: at 2 requests a second, about 13 s of a tool call's 30.
_MAX_FILINGS = 25
# Every filing in the pages of the filing list read, before those the company filed itself.
_LISTED = 1000
_UNDER_THRESHOLD = 5


class _Read(BaseModel):
    """What one filing says about its holder; no owner when it could not be read, or when the
    company itself is the holder, of another company's stock.
    """

    owner: BeneficialOwner | None
    elsewhere: bool = False


async def get_beneficial_owners(
    *, upstream: Upstream, company: str, since: date, limit: int
) -> GetBeneficialOwnersResult:
    """The latest Schedule 13D or 13G of each holder of the company since `since`, largest
    stake first. Reads the newest 25 such filings, one request each: a structured one's
    `primary_doc.xml`, or a free-text one's index page for the holder's name.

    A company that holds 5% of others, such as a bank, files many itself; its own accession
    numbers start with its CIK, so those are left out without a request.
    """
    listed = await list_filings(
        upstream=upstream,
        company=company,
        forms=_FORMS,
        since=since,
        until=None,
        cursor=None,
        limit=_LISTED,
    )
    cik = listed.company.cik
    own_prefix = f"{cik:010}-"
    candidates = [
        filing for filing in listed.filings if not filing.accession.startswith(own_prefix)
    ]
    chosen = candidates[:_MAX_FILINGS]
    reads = await _gather(_read(upstream=upstream, cik=cik, filing=filing) for filing in chosen)
    latest: dict[str, BeneficialOwner] = {}
    for owner in (read.owner for read in reads if read.owner is not None):
        latest.setdefault(str(owner.holder_cik or owner.holder.lower()), owner)
    holders = sorted(
        latest.values(),
        key=lambda owner: (
            owner.percent_of_class is None,
            -(owner.percent_of_class or 0),
            -owner.filed.toordinal(),
        ),
    )
    return GetBeneficialOwnersResult(
        company=listed.company,
        holders=holders[:limit],
        filings_read=len(chosen),
        reason="no_matching_filings" if not chosen else None,
        notes=_notes(
            company=listed.company.name,
            reads=reads,
            holders=holders[:limit],
            more=len(holders) - limit,
            own=len(listed.filings) - len(candidates),
            oldest=chosen[-1].filed
            if chosen and (len(candidates) > _MAX_FILINGS or listed.next_cursor is not None)
            else None,
        ),
    )


async def _gather[T](calls: Iterable[Coroutine[object, object, T]]) -> list[T]:
    """Runs `calls` at once, the pacer spacing their requests, and raises the first failure as
    it is, such as the SEC being busy, rather than as a group.
    """
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(call) for call in calls]
    except ExceptionGroup as failed:
        raise failed.exceptions[0] from failed
    return [task.result() for task in tasks]


async def _read(*, upstream: Upstream, cik: int, filing: FilingRef) -> _Read:
    try:
        if filing.form.startswith("SCHEDULE"):
            report = (await upstream.beneficial_ownership(cik, filing.accession)).value
            return _structured(report, cik=cik, filing=filing)
        index = (await upstream.filing_index(cik, filing.accession)).value
        return _free_text(index, cik=cik, filing=filing)
    except UpstreamError as error:
        if error.status == 404:
            return _Read(owner=None)
        raise


def _structured(report: BeneficialOwnershipReport, *, cik: int, filing: FilingRef) -> _Read:
    if report.issuer_cik is not None and report.issuer_cik != cik:
        return _Read(owner=None, elsewhere=True)
    # A joint filing names each person in a group; the largest stake is the group's.
    person = max(report.persons, key=lambda person: person.percent_of_class or 0, default=None)
    holder = person.name if person else "Unknown"
    return _Read(
        owner=BeneficialOwner(
            title=f"{holder}, {filing.form} filed {filing.filed.isoformat()}",
            holder=holder,
            holder_cik=report.filer_cik or (person.cik if person else None),
            form=filing.form,
            filed=filing.filed,
            event_date=report.event_date,
            percent_of_class=person.percent_of_class if person else None,
            shares=person.shares if person else None,
            security=report.security,
            structured=True,
            accession=filing.accession,
            url=filing.document_url,
        )
    )


def _free_text(index: FilingIndex, *, cik: int, filing: FilingRef) -> _Read:
    subject = next((filer for filer in index.filers if filer.role == "Subject"), None)
    if subject is not None and subject.cik != cik:
        return _Read(owner=None, elsewhere=True)
    holder = next(
        (filer for filer in index.filers if filer.role != "Subject" and filer.cik != cik), None
    )
    name = holder.name if holder else "Unknown"
    return _Read(
        owner=BeneficialOwner(
            title=f"{name}, {filing.form} filed {filing.filed.isoformat()}",
            holder=name,
            holder_cik=holder.cik if holder else None,
            form=filing.form,
            filed=filing.filed,
            event_date=None,
            percent_of_class=None,
            shares=None,
            security=None,
            structured=False,
            accession=filing.accession,
            url=filing.document_url,
        )
    )


def _notes(
    *,
    company: str,
    reads: list[_Read],
    holders: list[BeneficialOwner],
    more: int,
    own: int,
    oldest: date | None,
) -> list[str]:
    notes = [
        "Each holder's stake is as of the date it reported, not today. A holder reports again "
        "on a material change, and passive (13G) holders at least once a year."
    ]
    if any(
        owner.percent_of_class is not None and owner.percent_of_class < _UNDER_THRESHOLD
        for owner in holders
    ):
        notes.append(
            "A holder whose latest filing reports under 5% has gone below the threshold: it no "
            "longer reports, so its current stake is unknown."
        )
    if free_text := sum(1 for owner in holders if not owner.structured):
        notes.append(
            f"{free_text} holders' latest filing is free text, from before the SEC's "
            "structured format of 2024-12-18: read its stake with get_filing."
        )
    if (elsewhere := own + sum(1 for read in reads if read.elsewhere)) > 0:
        notes.append(
            f"{elsewhere} filings report {company} as the holder of another company's stock; "
            "they are left out."
        )
    if unread := sum(1 for read in reads if read.owner is None and not read.elsewhere):
        notes.append(f"{unread} of the filings read could not be found on sec.gov.")
    if more > 0:
        notes.append(f"{more} more holders are not listed: raise `limit` to list them.")
    if oldest is not None:
        notes.append(
            f"Filings back to {oldest.isoformat()} were read: a holder whose last filing is "
            "older is not listed. Each call reads at most 25."
        )
    return notes
