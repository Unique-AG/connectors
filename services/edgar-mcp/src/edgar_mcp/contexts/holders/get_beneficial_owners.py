from collections.abc import Iterable
from datetime import date
import re
from typing import Literal

from pydantic import BaseModel

from edgar_mcp.contexts.concurrently import gather
from edgar_mcp.contexts.filings import FilingRef
from edgar_mcp.contexts.filings import list_filings
from edgar_mcp.contexts.holders.models import BeneficialOwner
from edgar_mcp.contexts.holders.models import GetBeneficialOwnersResult
from edgar_mcp.contexts.holders.models import ReportingPerson
from edgar_mcp.contexts.holders.models import StakeBasis
from edgar_mcp.upstream import BeneficialOwnershipReport
from edgar_mcp.upstream import FilingIndex
from edgar_mcp.upstream import Upstream
from edgar_mcp.upstream import UpstreamError

_FORMS = ["SC 13D", "SC 13G", "SCHEDULE 13D", "SCHEDULE 13G"]
# One request each: at 2 requests a second, about 13 s of a tool call's 25 s, which the ticker
# file, the submissions file and up to 3 older filing list pages also draw on.
_MAX_FILINGS = 25
# Every schedule in the filing list pages read, so that those under the company's own account
# can be read last.
_LISTED = 1000
_UNDER_THRESHOLD = 5
_UNKNOWN = "Unknown"
# What a class title says after its name, such as `, $0.0001 par value per share`.
_CLASS_DETAIL = re.compile(r"[,(;$]|\bpar value\b", re.IGNORECASE)
# `Common Stock (Class A)`: a class or series named in the detail cut off above.
_CLASS_DESIGNATION = re.compile(r"\b(?:class|series)\s+[A-Z0-9]{1,3}\b", re.IGNORECASE)
_NAME_SUFFIXES = {"co", "corp", "corporation", "inc", "llc", "lp", "ltd", "plc"}


class _Read(BaseModel):
    status: Literal["holder", "elsewhere", "missing"]
    owner: BeneficialOwner | None = None


async def get_beneficial_owners(
    *, upstream: Upstream, company: str, since: date | None, limit: int
) -> GetBeneficialOwnersResult:
    """Each holder's latest Schedule 13D or 13G, of at most 25 read, other filers' filings first."""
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
    others = [filing for filing in listed.filings if not filing.accession.startswith(own_prefix)]
    own = [filing for filing in listed.filings if filing.accession.startswith(own_prefix)]
    chosen = [*others, *own][:_MAX_FILINGS]
    reads = await gather(
        _read(upstream=upstream, cik=cik, company=listed.company.name, filing=filing)
        for filing in chosen
    )
    holders = _latest(
        (read.owner for read in reads if read.owner is not None), company=listed.company.name
    )
    if len(others) > _MAX_FILINGS:
        oldest = others[_MAX_FILINGS - 1].filed
    elif listed.next_cursor is not None and listed.filings:
        oldest = listed.filings[-1].filed
    else:
        oldest = None
    return GetBeneficialOwnersResult(
        company=listed.company,
        holders=holders[:limit],
        filings_read=len(chosen),
        reason=None if holders else "no_matching_filings",
        notes=_notes(
            company=listed.company.name,
            reads=reads,
            holders=holders[:limit],
            more=len(holders) - limit,
            since=since,
            oldest=oldest,
            own_unread=len(own) - (len(chosen) - min(len(others), _MAX_FILINGS)),
        ),
    )


def _latest(owners: Iterable[BeneficialOwner], *, company: str) -> list[BeneficialOwner]:
    """Each holder's newest filing per class, largest stake first."""
    newest_first = sorted(owners, key=lambda owner: (owner.filed, owner.accession), reverse=True)
    classes: dict[str, set[str | None]] = {}
    latest: list[tuple[str, BeneficialOwner]] = []
    for owner in newest_first:
        holder = (
            str(owner.holder_cik)
            if owner.holder_cik
            # Filings that name no holder are not one holder's: each stands alone.
            else owner.accession
            if owner.holder == _UNKNOWN
            else _name_key(owner.holder)
        )
        seen = classes.setdefault(holder, set())
        stock = _class_key(owner.security)
        # A filing that names no class, such as a free-text one, is older than one that does.
        if stock in seen or None in seen or (stock is None and seen):
            continue
        seen.add(stock)
        latest.append((holder, owner))
    titled = [
        owner.model_copy(
            update={
                "title": _title(
                    holder=owner.holder,
                    company=company,
                    form=owner.form,
                    filed=owner.filed,
                    security=_class_name(owner.security),
                )
            }
        )
        if len(classes[holder]) > 1
        else owner
        for holder, owner in latest
    ]
    return sorted(
        titled,
        key=lambda owner: (
            owner.percent_of_class is None,
            -(owner.percent_of_class or 0),
            -owner.filed.toordinal(),
        ),
    )


async def _read(*, upstream: Upstream, cik: int, company: str, filing: FilingRef) -> _Read:
    try:
        if filing.form.startswith("SCHEDULE"):
            report = await upstream.beneficial_ownership(cik, filing.accession)
            if report is None:
                return _Read(status="missing")
            return _structured(report, cik=cik, company=company, filing=filing)
        index = (await upstream.filing_index(cik, filing.accession)).value
        return _free_text(index, cik=cik, company=company, filing=filing)
    except UpstreamError as error:
        if error.status == 404:
            return _Read(status="missing")
        raise


def _structured(
    report: BeneficialOwnershipReport, *, cik: int, company: str, filing: FilingRef
) -> _Read:
    if report.issuer_cik is not None and report.issuer_cik != cik:
        return _Read(status="elsewhere")
    persons = [
        ReportingPerson(
            name=person.name,
            cik=person.cik,
            shares=_whole(person.shares),
            percent_of_class=person.percent_of_class,
        )
        for person in report.persons
    ]
    largest = max(persons, key=lambda person: person.percent_of_class or 0, default=None)
    basis = _basis(report, persons)
    shares, percent = (
        (report.total_shares, report.total_percent)
        if basis == "filing_total"
        else (largest.shares, largest.percent_of_class)
        if largest
        else (None, None)
    )
    holder = largest.name if largest else _UNKNOWN
    return _Read(
        status="holder",
        owner=BeneficialOwner(
            title=_title(holder=holder, company=company, form=filing.form, filed=filing.filed),
            holder=holder,
            holder_cik=report.filer_cik or (largest.cik if largest else None),
            form=filing.form,
            filed=filing.filed,
            event_date=report.event_date,
            percent_of_class=percent,
            shares=_whole(shares),
            stake_basis=basis,
            reporting_persons=persons if len(persons) > 1 else [],
            security=report.security,
            structured=True,
            accession=filing.accession,
            url=filing.document_url,
        ),
    )


def _basis(report: BeneficialOwnershipReport, persons: list[ReportingPerson]) -> StakeBasis:
    if len(persons) <= 1:
        # A cover page that says "See Item 4" leaves the amounts to Item 4's total.
        unreadable = not persons or (
            persons[0].shares is None and persons[0].percent_of_class is None
        )
        if unreadable and (report.total_shares is not None or report.total_percent is not None):
            return "filing_total"
        return "one_person"
    positions = {(person.shares, person.percent_of_class) for person in persons}
    if len(positions) == 1 and None not in next(iter(positions)):
        return "same_for_all"
    if report.total_percent is not None:
        return "filing_total"
    return "largest_person"


def _whole(shares: float | None) -> int | float | None:
    return int(shares) if shares is not None and shares.is_integer() else shares


def _free_text(index: FilingIndex, *, cik: int, company: str, filing: FilingRef) -> _Read:
    subject = next((filer for filer in index.filers if filer.role == "Subject"), None)
    if subject is not None and subject.cik != cik:
        return _Read(status="elsewhere")
    holder = next(
        (filer for filer in index.filers if filer.role != "Subject" and filer.cik != cik), None
    )
    name = holder.name if holder else _UNKNOWN
    return _Read(
        status="holder",
        owner=BeneficialOwner(
            title=_title(holder=name, company=company, form=filing.form, filed=filing.filed),
            holder=name,
            holder_cik=holder.cik if holder else None,
            form=filing.form,
            filed=filing.filed,
            event_date=None,
            percent_of_class=None,
            shares=None,
            stake_basis=None,
            reporting_persons=[],
            security=None,
            structured=False,
            accession=filing.accession,
            url=filing.document_url,
        ),
    )


def _title(
    *, holder: str, company: str, form: str, filed: date, security: str | None = None
) -> str:
    stock = f" {security}" if security else ""
    return f"{holder} in {company}{stock}, {form} filed {filed.isoformat()}"


def _class_name(security: str | None) -> str | None:
    if security is None:
        return None
    name = " ".join(_CLASS_DETAIL.split(security, maxsplit=1)[0].split())
    designation = _CLASS_DESIGNATION.search(security)
    if name and designation and not _CLASS_DESIGNATION.search(name):
        return f"{name} {' '.join(designation.group(0).split())}"
    return name or None


def _class_key(security: str | None) -> str | None:
    """`Class A Common Stock` and `Common Stock (Class A)` alike: the designation, then the rest."""
    name = _class_name(security)
    if name is None:
        return None
    designation = _CLASS_DESIGNATION.search(name)
    if designation is None:
        return name.lower()
    rest = " ".join(_CLASS_DESIGNATION.sub(" ", name, count=1).split())
    return f"{' '.join(designation.group(0).split())} {rest}".strip().lower()


def _name_key(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", "", name.lower()).split()
    while len(words) > 1 and words[-1] in _NAME_SUFFIXES:
        words.pop()
    return " ".join(words)


def _notes(
    *,
    company: str,
    reads: list[_Read],
    holders: list[BeneficialOwner],
    more: int,
    since: date | None,
    oldest: date | None,
    own_unread: int,
) -> list[str]:
    notes = [
        "Each holder's stake is as of the date it reported, not today. A 13D holder amends on "
        "any material change. Since 2024-09-30 a 13G holder amends within 45 days after a "
        "quarter in which its stake changed materially, and before that once a year if it had "
        "changed, so a holder whose stake is stable may not have filed for years."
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
            "structured format of 2024-12-18: it has no percent here and may report a stake "
            "under 5% or an exit. Read its stake with get_filing."
        )
    if joint := sum(1 for owner in holders if owner.stake_basis == "largest_person"):
        notes.append(
            f"{joint} joint filings give no total as a number: their stake is the largest "
            "reporting person's, and the group may hold more, since persons' amounts can "
            "overlap or add up. get_filing reads the filing's own total."
        )
    if len({_class_key(owner.security) for owner in holders if owner.structured}) > 1:
        notes.append(
            "The holders report on different classes of stock (see `security`): their "
            "percents are of different classes and do not add up."
        )
    ciks: dict[str, set[int | None]] = {}
    for owner in holders:
        ciks.setdefault(_name_key(owner.holder), set()).add(owner.holder_cik)
    names = {_name_key(owner.holder): owner.holder for owner in reversed(holders)}
    if twice := [names[name] for name, found in ciks.items() if len(found) > 1]:
        notes.append(
            f"{'; '.join(twice)}: listed under more than one CIK, so the row with the older "
            "filing is likely out of date."
        )
    if elsewhere := sum(1 for read in reads if read.status == "elsewhere"):
        notes.append(
            f"{elsewhere} filings report {company} as the holder of another company's stock; "
            "they are left out."
        )
    if missing := sum(1 for read in reads if read.status == "missing"):
        notes.append(
            f"{missing} of the filings read could not be read on sec.gov: a listed stake may "
            "have a newer filing among them."
        )
    if more > 0:
        notes.append(f"{more} more holders are not listed: raise `limit` to list them.")
    if since is not None:
        notes.append(
            f"Holders whose latest filing is before {since.isoformat()} are not listed: leave "
            "out `since` to read the newest filings whatever their age."
        )
    if oldest is not None:
        notes.append(
            f"Filings back to {oldest.isoformat()} were read: a holder whose last filing is "
            "older is not listed. Each call reads at most 25."
        )
    if own_unread > 0:
        notes.append(
            f"{own_unread} filings under {company}'s own account were not read: such filings "
            "are mostly about its stakes in other companies, so they are read last."
        )
    return notes
