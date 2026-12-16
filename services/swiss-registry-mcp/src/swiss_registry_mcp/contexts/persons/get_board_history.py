from datetime import date

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.companies import company_ref
from swiss_registry_mcp.contexts.companies import CompanyRef
from swiss_registry_mcp.contexts.companies import find_firm
from swiss_registry_mcp.contexts.persons.identity import Candidate
from swiss_registry_mcp.contexts.persons.identity import name_key
from swiss_registry_mcp.contexts.persons.identity import people
from swiss_registry_mcp.contexts.persons.models import PERSON_SOURCE
from swiss_registry_mcp.contexts.persons.models import PersonEvent
from swiss_registry_mcp.contexts.persons.notices import Budget
from swiss_registry_mcp.contexts.persons.notices import coverage_notes
from swiss_registry_mcp.contexts.persons.notices import digits
from swiss_registry_mcp.contexts.persons.notices import read_company_notices
from swiss_registry_mcp.contexts.persons.periods import build_periods
from swiss_registry_mcp.contexts.persons.periods import deciding_seat
from swiss_registry_mcp.contexts.persons.periods import is_active_since
from swiss_registry_mcp.contexts.persons.periods import lookback_cutoff
from swiss_registry_mcp.contexts.persons.periods import lookback_note
from swiss_registry_mcp.contexts.persons.periods import OPEN_ROLE_NOTE
from swiss_registry_mcp.contexts.persons.periods import Period
from swiss_registry_mcp.contexts.sources import Source
from swiss_registry_mcp.upstream import Upstream
from swiss_registry_mcp.upstream import UpstreamError

# find_firm searches Zefix by UID and reads the detail.
_ZEFIX_REQUESTS = 2
# A large company lists hundreds of signatories, past what a client takes in one result.
MAX_HOLDERS = 100
AFTER_WINDOW_NOTE = (
    "Notices after date_to were not read, so a role shown without an end, and the lookback, "
    "may miss an exit published later."
)
SEATS_CUT_SHORT_NOTE = (
    "Zefix lists more seats under this UID than one search returns, so no deletion ends a role."
)


async def get_board_history(
    *,
    upstream: Upstream,
    uid: str,
    date_from: date | None,
    date_to: date | None,
    lookback_years: int,
) -> BoardHistory:
    """Who held a role at the company `uid` during the window. Notices before `date_from` are
    read too, since they say who was in a role when it opens.
    """
    with Budget() as budget:
        budget.take(_ZEFIX_REQUESTS)
        try:
            async with budget.timeout():
                firm, seats, complete = await find_firm(
                    upstream=upstream, identifier=uid, field="uid"
                )
        except TimeoutError as error:
            raise UpstreamError("Zefix did not answer in the time a call has") from error
        reading = await read_company_notices(
            upstream=upstream,
            uid=digits(uid),
            chids=[digits(chid) for chid in (firm.chid, *(seat.chid for seat in seats)) if chid],
            names=[firm.name, *(old.name for old in firm.old_names or [])],
            date_to=date_to,
            budget=budget,
        )
        seat = deciding_seat([firm, *seats]) or firm
        deleted_on = seat.delete_date if complete else None
        since = lookback_cutoff(lookback_years, date.today())
        holders: list[RoleHolder] = []
        hidden = 0
        for events in _by_person(reading.events):
            every = build_periods(events, deleted_on)
            if not any(is_active_since(period, since) for period in every):
                hidden += 1
                continue
            periods = [
                period
                for period in every
                if (period.from_date or date.min) <= (date_to or date.max)
                and (period.to_date or date.max) >= (date_from or date.min)
            ]
            if periods:
                holders.append(_holder(events, periods))
        holders.sort(
            key=lambda holder: (
                not any(period.on_board for period in holder.periods),
                holder.periods[0].from_date or date.min,
            )
        )
        notes = coverage_notes(reading, budget)
        if hidden:
            notes.append(lookback_note(hidden, lookback_years, "Holders"))
        if any(period.ended_by is None for holder in holders for period in holder.periods):
            notes.append(OPEN_ROLE_NOTE)
        if date_to:
            notes.append(AFTER_WINDOW_NOTE)
        if seat.delete_date and not complete:
            notes.append(SEATS_CUT_SHORT_NOTE)
        return BoardHistory(
            company=company_ref(seat),
            deleted_on=deleted_on,
            holders=holders[:MAX_HOLDERS],
            total_holders=len(holders),
            notices_read=reading.read,
            notes=notes,
            source=PERSON_SOURCE,
        )


def _by_person(events: list[PersonEvent]) -> list[list[PersonEvent]]:
    """The events of each person. An event without origin or residence that no one person owns
    stands alone, with the others of its name.
    """
    groups, unclaimed = people(events)
    alone: dict[tuple[str, str], list[PersonEvent]] = {}
    for event in unclaimed:
        alone.setdefault(name_key(event.entry), []).append(event)
    return [*groups, *alone.values()]


def _holder(events: list[PersonEvent], periods: list[Period]) -> RoleHolder:
    person = Candidate(events=events)
    latest = max(
        (event for event in events if event.entry.residence),
        key=lambda event: event.published,
        default=None,
    )
    return RoleHolder(
        last_name=person.last_name,
        first_names=person.first_names,
        origin=person.origin,
        residence=latest.entry.residence if latest else None,
        periods=periods,
    )


class RoleHolder(BaseModel):
    last_name: str = Field(description="The last name as the notices write it.")
    first_names: str = Field(description="All given names, as most notices write them.")
    origin: str | None = Field(
        description="The place of origin, or the nationality of a foreigner. Null when only "
        "the exit of a former name was found. Pass it to `get_person_mandates`."
    )
    residence: str | None = Field(description="Where the latest notice says they live.")
    periods: list[Period] = Field(
        description="Their periods at the company that overlap the window, oldest first."
    )


class BoardHistory(BaseModel):
    company: CompanyRef
    deleted_on: date | None = Field(
        description="The day the company left the register, which ends every role."
    )
    holders: list[RoleHolder] = Field(
        description=f"Everyone with a role in the window, at most {MAX_HOLDERS}: board members "
        "first, then the managers and signatories, each by start."
    )
    total_holders: int = Field(
        description="How many held a role in the window, so `total_holders - len(holders)` "
        "were cut. Narrow the window to see them."
    )
    notices_read: int = Field(
        description="How many notices were read, those of companies that name it included."
    )
    notes: list[str] = Field(description="What the answer may miss. Pass them on.")
    source: Source
