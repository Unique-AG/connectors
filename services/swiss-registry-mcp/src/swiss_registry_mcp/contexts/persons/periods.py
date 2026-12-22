from datetime import date
from itertools import groupby
from typing import Literal

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.persons.models import company_folds
from swiss_registry_mcp.contexts.persons.models import PersonEntry
from swiss_registry_mcp.contexts.persons.models import PersonEvent
from swiss_registry_mcp.upstream import FirmRef

_LIVE = {"EXISTIEREND", "IN_AUFLOESUNG"}
OPEN_ROLE_NOTE = (
    "A period no notice ends is not proven current: a company may never publish an exit. The "
    "cantonal register excerpt, which get_company_by_uid links, lists who holds a role today."
)


def deciding_seat(rows: list[FirmRef]) -> FirmRef | None:
    """The seat whose deletion ends a company's roles: one Zefix lists as existing, since a seat
    move deletes only the old one, else the latest deleted.
    """
    return next(
        (row for row in rows if row.status in _LIVE),
        max(rows, key=lambda row: row.delete_date or date.min, default=None),
    )


def build_periods(events: list[PersonEvent], deleted_on: date | None) -> list[Period]:
    """One person's periods at one company, oldest first. A notice that lists them as entered
    opens a period or changes its role, an exit closes it, and the company's deletion ends it.
    """
    periods: list[Period] = []
    current: Period | None = None
    # Same day: exits first, so a role change (an exit and an entry) leaves the person in office.
    ordered = sorted(
        events,
        key=lambda event: (event.published, event.entry.change != "left", event.notice_id),
    )
    for (published, _), notice in groupby(ordered, key=lambda e: (e.published, e.notice_id)):
        entries = [event.entry for event in notice]
        if current is not None and _deletion_ends(current, deleted_on, before=published):
            current.to_date, current.ended_by, current = deleted_on, "company_deletion", None
        entered = [entry for entry in entries if entry.change == "entered"]
        if entered:
            if current is None:
                current = Period(from_date=published)
                periods.append(current)
            current.add_roles(entered)
        elif current is not None:
            current.add_roles(entries)
            current.to_date, current.ended_by, current = published, "exit_notice", None
        elif periods and periods[-1].to_date == published:
            # Two notices of one day, such as a branch's and its head office's, give one exit.
            periods[-1].add_roles(entries)
        else:
            # No notice found opens it: they joined before 2002, or the cap left its notice unread.
            exit_only = Period(from_date=None, to_date=published, ended_by="exit_notice")
            exit_only.add_roles(entries)
            periods.append(exit_only)
    if current is not None and _deletion_ends(current, deleted_on, before=date.max):
        current.to_date, current.ended_by = deleted_on, "company_deletion"
    return periods


def _deletion_ends(period: Period, deleted_on: date | None, *, before: date) -> bool:
    """Whether the company left the register during `period`, before the day `before`. A
    deletion before the period opens belongs to an earlier entry of the company.
    """
    return deleted_on is not None and (period.from_date or date.min) <= deleted_on < before


def lookback_cutoff(years: int, today: date) -> date:
    """The first day a role must reach to count as active within `years`."""
    try:
        return today.replace(year=today.year - years)
    except ValueError:
        return today.replace(year=today.year - years, day=28)


def lookback_note(hidden: int, years: int, who: str) -> str:
    return (
        f"{who} with no role active in the last {years} years: {hidden}, not shown. "
        "PERSON_LOOKBACK_YEARS sets the cut."
    )


def is_active_since(period: Period, since: date) -> bool:
    return period.to_date is None or period.to_date >= since


def active_since(events: list[PersonEvent], since: date) -> bool:
    """Whether a role of these events, at any company, is open or ended on or after `since`.
    Without Zefix, no company's deletion ends a role.
    """
    folds = company_folds(events)
    by_company: dict[str, list[PersonEvent]] = {}
    for event in events:
        by_company.setdefault(folds.get(event.company_id, event.company_id), []).append(event)
    return any(
        is_active_since(period, since)
        for found in by_company.values()
        for period in build_periods(found, None)
    )


class Period(BaseModel):
    from_date: date | None = Field(
        description="The day of the first notice that lists them in a role here. Null when the "
        "first notice found is their exit. Notices start in 2002, so an earlier start is unknown."
    )
    to_date: date | None = Field(
        default=None,
        description="The day of the notice that ends it. Null when no notice ends it, which "
        "does not prove it is current: a company may not publish an exit.",
    )
    ended_by: Literal["exit_notice", "company_deletion"] | None = Field(
        default=None,
        description="exit_notice: a notice lists them as leaving. company_deletion: the "
        "company left the register. Null when nothing found ends it.",
    )
    roles: list[str] = Field(
        default_factory=list,
        description="Each wording of their role in the notices, oldest first, with their "
        "signing authority. Empty when the notices name no role.",
    )
    on_board: bool = Field(
        default=False,
        description="Whether one of those roles sits on the board of directors or of a foundation.",
    )

    def add_roles(self, entries: list[PersonEntry]) -> None:
        for entry in entries:
            if entry.role and entry.role not in self.roles:
                self.roles.append(entry.role)
            self.on_board = self.on_board or entry.on_board
