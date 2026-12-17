import asyncio
from datetime import date
import logging
from typing import ClassVar, Literal

from mcp_observability import DeclaresFailureLevel
from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.companies import company_ref
from swiss_registry_mcp.contexts.companies import CompanyRef
from swiss_registry_mcp.contexts.companies import find_firm_row
from swiss_registry_mcp.contexts.companies import find_firm_rows
from swiss_registry_mcp.contexts.persons.identity import Candidate
from swiss_registry_mcp.contexts.persons.identity import candidates
from swiss_registry_mcp.contexts.persons.identity import JOINS
from swiss_registry_mcp.contexts.persons.identity import lives_in
from swiss_registry_mcp.contexts.persons.identity import NAME_VARIANTS
from swiss_registry_mcp.contexts.persons.identity import name_variants
from swiss_registry_mcp.contexts.persons.identity import origin_places
from swiss_registry_mcp.contexts.persons.identity import ORIGIN_VARIANTS
from swiss_registry_mcp.contexts.persons.identity import places_fit
from swiss_registry_mcp.contexts.persons.identity import POSSIBLE_CONFLATION
from swiss_registry_mcp.contexts.persons.identity import POSSIBLE_SPLIT
from swiss_registry_mcp.contexts.persons.identity import Residence
from swiss_registry_mcp.contexts.persons.identity import same_name
from swiss_registry_mcp.contexts.persons.identity import within_lookback
from swiss_registry_mcp.contexts.persons.models import company_folds
from swiss_registry_mcp.contexts.persons.models import PERSON_SOURCE
from swiss_registry_mcp.contexts.persons.models import PersonEvent
from swiss_registry_mcp.contexts.persons.models import UID_DIGITS
from swiss_registry_mcp.contexts.persons.notices import AT_ONCE
from swiss_registry_mcp.contexts.persons.notices import Budget
from swiss_registry_mcp.contexts.persons.notices import cap
from swiss_registry_mcp.contexts.persons.notices import coverage_notes
from swiss_registry_mcp.contexts.persons.notices import digits
from swiss_registry_mcp.contexts.persons.notices import dotted_uid
from swiss_registry_mcp.contexts.persons.notices import log_reason
from swiss_registry_mcp.contexts.persons.notices import read_person_notices
from swiss_registry_mcp.contexts.persons.passages import cut_notes
from swiss_registry_mcp.contexts.persons.passages import MAX_PASSAGES
from swiss_registry_mcp.contexts.persons.passages import UNPARSED_DESCRIPTION
from swiss_registry_mcp.contexts.persons.passages import unparsed_passages
from swiss_registry_mcp.contexts.persons.passages import UnparsedPassage
from swiss_registry_mcp.contexts.persons.periods import build_periods
from swiss_registry_mcp.contexts.persons.periods import deciding_seat
from swiss_registry_mcp.contexts.persons.periods import is_active_since
from swiss_registry_mcp.contexts.persons.periods import lookback_cutoff
from swiss_registry_mcp.contexts.persons.periods import lookback_note
from swiss_registry_mcp.contexts.persons.periods import OPEN_ROLE_NOTE
from swiss_registry_mcp.contexts.persons.periods import Period
from swiss_registry_mcp.contexts.sources import Source
from swiss_registry_mcp.upstream import FirmRef
from swiss_registry_mcp.upstream import Upstream

# A Swiss branch lists its head office's people; a foreign branch's head office is not in Zefix.
_BRANCH = 9
# Kept back from the notices for one Zefix lookup per company, plus what the notices leave.
_ZEFIX_SHARE = 0.4
_LOGGER = logging.getLogger(__name__)


async def get_person_mandates(
    *,
    upstream: Upstream,
    last_name: str,
    first_name: str,
    origin: str,
    residence: str | None,
    lookback_years: int,
) -> PersonMandates:
    with Budget(kept_share=_ZEFIX_SHARE) as budget:
        reading = await read_person_notices(
            upstream=upstream,
            last_name=last_name,
            first_name=first_name,
            budget=budget,
            origin=origin,
        )
        reading = reading.anchored(last_name, first_name)
        since = lookback_cutoff(lookback_years, date.today())
        found, hidden = within_lookback(candidates(reading.events, last_name, first_name), since)
        left_out = lookback_note(hidden, lookback_years, "People of this name") if hidden else ""
        person = _choose(
            found,
            f"{first_name} {last_name}",
            origin=origin,
            residence=residence,
            unread=reading.unread,
            left_out=left_out,
        )
        elsewhere = residence is not None and not _lives_in(person, residence)
        also = _also_fitting(
            person, found, f"{first_name} {last_name}", origin=origin, residence=residence
        )
        budget.release()
        firms = await _firms(
            upstream, sorted({event.company_id for event in person.events}), budget
        )
        mandates = _mandates(person.events, firms.found)
        if not any(is_active_since(p, since) for m in mandates for p in m.periods):
            raise PersonNotFoundError(
                f"No role of this person was active since {since.isoformat()}, once Zefix's "
                f"deletions end their companies. {lookback_note(1, lookback_years, 'People')}"
            )
        passages = unparsed_passages(reading.notices, last_name, first_name)
        notes = [
            *coverage_notes(reading, budget),
            *_firm_notes(firms, budget),
            *cut_notes(passages),
        ]
        if elsewhere:
            notes.append(
                f"No notice read gives the residence {residence}: this is the one person of this "
                "name and origin they name."
            )
        if also:
            notes.append(also)
        if left_out:
            notes.append(left_out)
        if any(period.ended_by is None for mandate in mandates for period in mandate.periods):
            notes.append(OPEN_ROLE_NOTE)
        return PersonMandates(
            last_name=person.last_name,
            first_names=person.first_names,
            origin=person.origin or origin,
            residences=person.residences,
            name_variants=person.name_variants,
            origin_variants=person.origin_variants,
            joins=person.joins,
            possible_conflation=person.possible_conflation,
            possible_split=person.possible_split,
            mandates=mandates,
            unparsed=passages[:MAX_PASSAGES],
            notices_read=reading.read,
            notes=notes,
            source=PERSON_SOURCE,
        )


class PersonNotFoundError(Exception, DeclaresFailureLevel):
    """No one of the name and origin asked for passes the lookback, several do and the notices do
    not say which, or the one chosen has no role active since the cutoff once Zefix's data applies.
    """

    # An ordinary answer, logged below ERROR so its message, which quotes names, is never logged.
    failure_level: ClassVar[int] = logging.WARNING


def _choose(
    found: list[Candidate],
    name: str,
    *,
    origin: str,
    residence: str | None,
    unread: int,
    left_out: str = "",
) -> Candidate:
    fitting, living = _fitting(found, origin=origin, residence=residence)
    matching = living or fitting
    where = f" living in {residence}" if living else ""
    if not matching:
        cut = (
            f" The cap on requests and time per call left up to {unread} matching notices unread, "
            "so they may name them."
            if unread
            else ""
        )
        hidden = f" {left_out}" if left_out else ""
        raise PersonNotFoundError(
            f"The notices name no {name} of {origin}{where}.{cut}{hidden} Call find_persons for "
            "the candidates, their origins and residences."
        )
    exact = [c for c in matching if origin_places(origin) in _origin_sets(c)]
    if len(matching) > 1 and len(exact) == 1:
        return exact[0]
    if len(matching) > 1:
        options = _options(matching, fitting)
        nowhere = f" None lives in {residence}." if residence and not living else ""
        raise PersonNotFoundError(
            f"{len(matching)} people named {name} of {origin}{where} fit, and the notices do not "
            f"say which is meant.{nowhere} {options}"
        )
    return matching[0]


def _fitting(
    found: list[Candidate], *, origin: str, residence: str | None
) -> tuple[list[Candidate], list[Candidate]]:
    """Who fits `origin`, and those of them who live in `residence`."""
    fitting = [c for c in found if places_fit(c.places, origin_places(origin))]
    # A residence only picks between people: one that no notice gives leaves them all.
    return fitting, [c for c in fitting if residence and _lives_in(c, residence)]


def _also_fitting(
    person: Candidate, found: list[Candidate], name: str, *, origin: str, residence: str | None
) -> str:
    """The others who fit when the exact origin chose `person`, and what picks each out."""
    fitting, living = _fitting(found, origin=origin, residence=residence)
    others = [c for c in living or fitting if c is not person]
    return (
        f"Also fitting {name} of {origin}, though not by exactly that origin: "
        f"{_options(others, fitting)}"
        if others
        else ""
    )


def _options(listed: list[Candidate], fitting: list[Candidate]) -> str:
    return " ".join(
        f"{index}. {_option(candidate, [other for other in fitting if other is not candidate])}"
        for index, candidate in enumerate(listed, start=1)
    )


def _lives_in(candidate: Candidate, residence: str) -> bool:
    return lives_in([place.place for place in candidate.residences], residence)


def _origin_sets(candidate: Candidate) -> list[frozenset[str]]:
    return [origin_places(variant) for variant in candidate.origin_variants]


def _option(candidate: Candidate, others: list[Candidate]) -> str:
    """One candidate, and the first_name or residence that picks them out from `others`."""
    lived = ", ".join(
        f"{place.place} {place.first_year}-{place.last_year}" for place in candidate.residences
    )
    picks = [
        f'origin "{variant}"'
        for variant in candidate.origin_variants
        if not any(origin_places(variant) in _origin_sets(other) for other in others)
    ][:1] + [
        f"residence {place.place}"
        for place in candidate.residences
        if not any(_lives_in(other, place.place) for other in others)
    ]
    if not any(
        same_name(event.entry, event.entry.last_name, candidate.first_names)
        for other in others
        for event in other.events
    ):
        picks.insert(0, f'first_name "{candidate.first_names}"')
    how = (
        "pass " + " or ".join(picks)
        if picks
        else "no first_name or residence picks them out from the others"
    )
    origins = " / ".join(candidate.origin_variants)
    notices = len(candidate.notice_ids)
    return f"{candidate.first_names}, of {origins}, in {lived}, {notices} notices: {how}."


class _Firms(BaseModel):
    found: dict[str, FirmRef] = Field(description="The Zefix row of each company id found.")
    missing: int = Field(description="Companies Zefix has no row for.")
    failed: int = Field(description="Lookups that failed.")
    unchecked: int = Field(description="Companies the cap left without a lookup.")


async def _firms(upstream: Upstream, ids: list[str], budget: Budget) -> _Firms:
    """Each company's Zefix row by UID, or by CH-ID for an archive notice older than the UID.
    A branch's is its head office's, so its notices count toward that company.
    """
    gate = asyncio.Semaphore(AT_ONCE)

    async def row(company_id: str) -> FirmRef | Literal["missing", "failed", "unchecked"]:
        try:
            async with budget.timeout(), gate:
                if not budget.take(1):
                    return "unchecked"
                found = await _firm_row(upstream, company_id)
                if not isinstance(found, FirmRef):
                    return found or "missing"
                if found.legal_form_id == _BRANCH:
                    if not budget.take(1):
                        return "unchecked"
                    head = await _head_office(upstream, found)
                    found = await _seat_of_uid(upstream, head, budget) if head else found
                elif len(company_id) != UID_DIGITS:
                    found = await _seat_of_uid(upstream, found, budget)
        except TimeoutError:
            return "unchecked"
        except Exception as error:  # noqa: BLE001 - one failed lookup must not fail the call
            _LOGGER.warning("A Zefix lookup failed", extra={"reason": log_reason(error)})
            return "failed"
        return found or "missing"

    rows = await asyncio.gather(*(row(company_id) for company_id in ids))
    return _Firms(
        found={key: row for key, row in zip(ids, rows, strict=True) if isinstance(row, FirmRef)},
        missing=rows.count("missing"),
        failed=rows.count("failed"),
        unchecked=rows.count("unchecked"),
    )


async def _firm_row(upstream: Upstream, company_id: str) -> FirmRef | Literal["unchecked"] | None:
    if len(company_id) == UID_DIGITS:
        return await _uid_seat(upstream, company_id)
    chid = f"CH-{company_id[:3]}-{company_id[3:10]}-{company_id[10]}"
    return await find_firm_row(upstream=upstream, identifier=chid, field="chid")


async def _uid_seat(
    upstream: Upstream, uid: str, *known: FirmRef
) -> FirmRef | Literal["unchecked"] | None:
    """The deciding seat of `known` and the UID's search rows, or unchecked when Zefix cut the
    rows short and none of them is live.
    """
    rows, complete = await find_firm_rows(
        upstream=upstream, identifier=dotted_uid(uid), field="uid"
    )
    seat = deciding_seat([*known, *rows])
    return "unchecked" if seat and seat.delete_date and not complete else seat


async def _seat_of_uid(
    upstream: Upstream, seat: FirmRef, budget: Budget
) -> FirmRef | Literal["unchecked"] | None:
    """`seat`, or when it is deleted, its UID's deciding seat: a seat move deletes only the old."""
    if not (seat.delete_date and seat.uid):
        return seat
    if not budget.take(1):
        return "unchecked"
    return await _uid_seat(upstream, digits(seat.uid), seat)


async def _head_office(upstream: Upstream, branch: FirmRef) -> FirmRef | None:
    detail = await upstream.zefix.get_firm(branch.ehraid)
    return detail.main_offices[0] if detail and detail.main_offices else None


def _firm_notes(firms: _Firms, budget: Budget) -> list[str]:
    notes: list[str] = []
    if firms.unchecked:
        notes.append(
            f"{cap(budget)} left {firms.unchecked} companies "
            "unchecked in Zefix: no deletion ends their roles, and their notices by CH-ID and "
            "by UID may show as two companies."
        )
    if firms.failed:
        notes.append(
            f"Companies whose Zefix lookup failed, so no deletion ends their roles: {firms.failed}."
        )
    if firms.missing:
        notes.append(
            f"Companies Zefix did not find, so no deletion ends their roles: {firms.missing}."
        )
    return notes


def _mandates(events: list[PersonEvent], found: dict[str, FirmRef]) -> list[Mandate]:
    """One per company, the latest named first: notices by CH-ID and by UID that Zefix, or else
    `company_folds`, gives one UID are one company.
    """
    folds = company_folds(events)
    by_company: dict[str, list[PersonEvent]] = {}
    for event in events:
        firm = found.get(event.company_id)
        key = (
            digits(firm.uid) if firm and firm.uid else folds.get(event.company_id, event.company_id)
        )
        by_company.setdefault(key, []).append(event)
    return sorted(
        (
            _mandate(
                group, deciding_seat([found[e.company_id] for e in group if e.company_id in found])
            )
            for group in by_company.values()
        ),
        key=lambda mandate: mandate.last_notice,
        reverse=True,
    )


def _mandate(events: list[PersonEvent], firm: FirmRef | None) -> Mandate:
    latest = max(events, key=lambda event: event.published)
    deleted_on = firm.delete_date if firm else None
    periods = build_periods(events, deleted_on)
    return Mandate(
        company=company_ref(firm)
        if firm
        else CompanyRef(
            name=latest.company_name,
            uid=dotted_uid(latest.company_id) if len(latest.company_id) == UID_DIGITS else None,
            legal_seat=None,
            status=None,
        ),
        deleted_on=deleted_on,
        on_board=any(period.on_board for period in periods),
        periods=periods,
        last_notice=latest.published,
        name_variants=name_variants(events),
    )


class Mandate(BaseModel):
    """Every role at one company, in periods: a company they left and rejoined has two."""

    company: CompanyRef
    deleted_on: date | None = Field(
        description="The day the company left the register, which ends every role. Null while "
        "it is registered, or when Zefix does not know it."
    )
    on_board: bool = Field(description="Whether a period sits on the board.")
    periods: list[Period] = Field(description="Their periods here, oldest first.")
    last_notice: date = Field(description="The day of the latest notice that names them here.")
    name_variants: list[str] = Field(
        description="The given names its notices write. A mandate whose only variant is a short "
        "one, such as 'Hans' for 'Hans Rudolf', rests on that join alone."
    )


class PersonMandates(BaseModel):
    last_name: str = Field(description="The last name as the notices write it.")
    first_names: str = Field(description="All given names, as most notices write them.")
    origin: str = Field(description="The place of origin, or the nationality of a foreigner.")
    residences: list[Residence] = Field(description="Where the notices say they live.")
    name_variants: list[str] = Field(description=NAME_VARIANTS)
    origin_variants: list[str] = Field(description=ORIGIN_VARIANTS)
    joins: list[str] = Field(description=JOINS)
    possible_conflation: list[str] = Field(description=POSSIBLE_CONFLATION)
    possible_split: list[str] = Field(description=POSSIBLE_SPLIT)
    mandates: list[Mandate] = Field(description="One per company, the latest named first.")
    unparsed: list[UnparsedPassage] = Field(description=UNPARSED_DESCRIPTION)
    notices_read: int = Field(description="How many notices were read.")
    notes: list[str] = Field(description="What the answer may miss. Pass them on.")
    source: Source
