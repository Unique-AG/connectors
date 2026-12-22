import asyncio
from collections.abc import Callable
from contextvars import Token
from datetime import date
import logging
import re
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.persons.identity import anchor_entry
from swiss_registry_mcp.contexts.persons.identity import written_places
from swiss_registry_mcp.contexts.persons.models import ArchiveCompany
from swiss_registry_mcp.contexts.persons.models import LiveCompany
from swiss_registry_mcp.contexts.persons.models import NoticeSource
from swiss_registry_mcp.contexts.persons.models import PersonEntry
from swiss_registry_mcp.contexts.persons.models import PersonEvent
from swiss_registry_mcp.contexts.persons.parse import parse_person_entries
from swiss_registry_mcp.shared import RETRY_GATE
from swiss_registry_mcp.upstream import NoticeLanguage
from swiss_registry_mcp.upstream import Upstream
from swiss_registry_mcp.upstream import UpstreamError

MAX_REQUESTS = 250
# MCP clients commonly stop waiting after 60 s.
MAX_SECONDS = 45
# How far parse_prose.py reads running prose. German is not needed: it names people under headings.
PROSE_COVERAGE: dict[NoticeLanguage, Literal["read", "partial", "unread"]] = {
    "de": "read",
    "fr": "partial",
    "it": "read",
}
_LANGUAGES: dict[NoticeLanguage, str] = {"de": "German", "fr": "French", "it": "Italian"}
# A title goes before the first name, and the phrase search does not skip it.
_TITLES = ("", "Dr. ")
_LIVE_PAGE = 100
_ARCHIVE_PAGE = 500
# Each place is one listing per title and source, one after another.
_MAX_ORIGIN_PLACES = 3
# Each upstream client has 5 connections; one call leaves one to other callers.
AT_ONCE = 4
# Shorter parts of a name, such as "AG" or "SA", would match every title.
_MIN_NAME_LETTERS = 4
_RENAME_NOTE = r"\[(?:bisher|précédemment|finora|prima): "
_SOURCES: dict[NoticeSource, str] = {
    "live": "The notices since September 2018",
    "archive": "The archived notices from 2002 to August 2018",
}
_LOGGER = logging.getLogger(__name__)


class Budget:
    """The requests one tool call may still send, retries included, and none once `MAX_SECONDS`
    have passed since `with` entered it. Until `release`, `kept_share` of each is kept back.
    """

    def __init__(self, *, kept_share: float = 0) -> None:
        self.limit: int = MAX_REQUESTS
        self.kept: int = int(self.limit * kept_share)
        self.used: int = 0
        self.ends: float | None = None
        self._kept_share: float = kept_share
        self._full_ends: float | None = None
        self._gate: Token[Callable[[], bool] | None] | None = None

    def __enter__(self) -> Self:
        now = asyncio.get_running_loop().time()
        self._full_ends = now + MAX_SECONDS
        self.ends = now + MAX_SECONDS * (1 - self._kept_share)
        self._gate = RETRY_GATE.set(lambda: self.take(1) == 1)
        return self

    def __exit__(self, *_: object) -> None:
        assert self._gate is not None, "exit without enter"
        RETRY_GATE.reset(self._gate)

    @property
    def left(self) -> int:
        if self.ends is not None and asyncio.get_running_loop().time() >= self.ends:
            return 0
        return self.limit - self.kept - self.used

    def timeout(self) -> asyncio.Timeout:
        """Cuts a request still running when the time is up."""
        return asyncio.timeout_at(self.ends)

    def take(self, wanted: int) -> int:
        granted = max(0, min(wanted, self.left))
        self.used += granted
        return granted

    def release(self) -> None:
        self.kept = 0
        self.ends = self._full_ends


class ReadNotice(BaseModel):
    """One notice read: its company, its text and the person entries parsed from it."""

    id: str
    published: date
    company: LiveCompany | ArchiveCompany = Field(discriminator="source")
    text: str
    events: list[PersonEvent]


class Reading(BaseModel):
    """The notices read, and what kept others from being read."""

    notices: list[ReadNotice]
    unread: int
    failed: set[tuple[NoticeSource, str]] = Field(description="The notices a fetch failed on.")
    unattributed: set[tuple[NoticeSource, str]] = Field(
        description="The notices that name no company to tie them to."
    )
    listed: set[tuple[NoticeSource, str]] = Field(description="The notices the listings found.")
    unlisted: list[NoticeSource] = Field(description="The sources a listing failed on.")
    origin: str | None = Field(
        default=None, description="The origin searched first, when the reading had one."
    )
    outside_origin: tuple[int, int] | None = Field(
        default=None,
        description="The notices the name search found but the origin search did not: read, "
        "and left unread. Null when the cap left no request for the name search.",
    )

    def anchored(self, last_name: str, first_name: str) -> Self:
        """The reading with each guessed name split moved to where the searched name ends."""

        def anchor(event: PersonEvent) -> PersonEvent:
            return event.model_copy(
                update={
                    "entry": anchor_entry(event.entry, last_name, first_name),
                    "renamed_to": event.renamed_to
                    and anchor_entry(event.renamed_to, last_name, first_name),
                }
            )

        return self.model_copy(
            update={
                "notices": [
                    notice.model_copy(update={"events": [anchor(e) for e in notice.events]})
                    for notice in self.notices
                ]
            }
        )

    @property
    def read(self) -> int:
        return len(self.notices)

    @property
    def events(self) -> list[PersonEvent]:
        return [event for notice in self.notices for event in notice.events]


async def read_person_notices(
    *,
    upstream: Upstream,
    last_name: str,
    first_name: str,
    budget: Budget,
    origin: str | None = None,
) -> Reading:
    """The notices, live and archived, that write "`last_name`, `first_name`" with its first given
    name only, newest first; those that also write a place of `origin` are read first.
    """
    names = [f'"{last_name}, {title}{first_name.split(maxsplit=1)[0]}"' for title in _TITLES]
    if not origin:
        return await _search(upstream, budget, names, skip=set())
    places = written_places(origin)[:_MAX_ORIGIN_PLACES]
    keywords = [f'{name} "{place}"' for place in places for name in names]
    first = await _search(upstream, budget, keywords, skip=set())
    if not budget.left:
        return first.model_copy(update={"origin": origin})
    rest = await _search(upstream, budget, names, skip=first.listed - first.failed)
    read_again = {(n.company.source, n.id) for n in rest.notices}
    # A failed notice the name search lists but does not fetch again stays failed, not unread.
    not_retried = (first.failed & rest.listed) - read_again - rest.unattributed - rest.failed
    unread_outside = rest.unread - len(not_retried)
    return Reading(
        notices=[*first.notices, *rest.notices],
        unread=first.unread + unread_outside,
        failed=(first.failed - read_again - rest.unattributed) | rest.failed,
        unattributed=first.unattributed | rest.unattributed,
        listed=first.listed | rest.listed,
        unlisted=sorted({*first.unlisted, *rest.unlisted}),
        origin=origin,
        outside_origin=(len(read_again - first.listed), unread_outside),
    )


async def _search(
    upstream: Upstream, budget: Budget, keywords: list[str], *, skip: set[tuple[NoticeSource, str]]
) -> Reading:
    """The notices each keyword finds, live and archived, newest first, but those in `skip`."""
    listings: list[_Listing] = []
    for keyword in keywords:
        listings.append(await _live_rows(upstream, budget, keyword=keyword))
        listings.append(await _archive_rows(upstream, budget, keyword=keyword))
    found = {
        (row.source, row.id): row
        for listing in listings
        for row in listing.rows
        if (row.source, row.id) not in skip
    }
    rows = sorted(found.values(), key=lambda row: row.published, reverse=True)
    return await _read(upstream, rows, budget, listings=listings)


async def read_company_notices(
    *,
    upstream: Upstream,
    uid: str,
    chids: list[str],
    names: list[str],
    date_to: date | None,
    budget: Budget,
    date_from: date | None = None,
) -> Reading:
    """The person entries of the company's own notices from `date_from` up to `date_to`. Archive
    notices filed under one of `names` go first: a search by UID also finds every company it audits.
    """
    listings = [await _live_rows(upstream, budget, uid=uid, date_from=date_from, date_to=date_to)]
    for keyword in [dotted_uid(uid), *map(_dotted_chid, chids)]:
        listings.append(await _archive_rows(upstream, budget, keyword=keyword, date_to=date_to))
    archive = {row.id: row for listing in listings[1:] for row in listing.rows}
    own_names = _name_variants(names)
    ordered = sorted(
        (
            row
            for row in archive.values()
            if (date_from or date.min) <= row.published <= (date_to or date.max)
        ),
        key=lambda row: (not _filed_under(row.title, own_names), -row.published.toordinal()),
    )
    reading = await _read(upstream, [*listings[0].rows, *ordered], budget, listings=listings)
    own = {uid, *chids}
    notices = [
        notice if notice.company.id in own else notice.model_copy(update={"events": []})
        for notice in reading.notices
    ]
    return reading.model_copy(update={"notices": notices})


def coverage_notes(reading: Reading, budget: Budget) -> list[str]:
    """What the answer misses, for the model to pass on."""
    notes = [
        "The notices start in 2002: a role taken earlier that no later notice mentions is missing."
    ]
    for coverage, how in (("unread", "are not read yet"), ("partial", "are read only in part")):
        if languages := [
            _LANGUAGES[key] for key, value in PROSE_COVERAGE.items() if value == coverage
        ]:
            notes.append(
                f"{' and '.join(languages)} notices that name people in running prose rather "
                f"than under a heading {how}, so roles recorded only there may be missing."
            )
    notes += [
        f"{_SOURCES[source]} could not all be listed, so roles recorded only there may be missing."
        for source in reading.unlisted
    ]
    read_outside, unread_outside = reading.outside_origin or (0, 0)
    if unread := reading.unread - unread_outside:
        notes.append(
            f"{cap(budget)} left up to {unread} matching notices unread, so roles they record may "
            "be missing."
        )
    if reading.origin and reading.outside_origin is None:
        notes.append(
            f"Only notices naming the origin {reading.origin} were searched: {cap(budget).lower()} "
            "left no request for the name search, which finds those that leave out the origin."
        )
    elif reading.origin:
        notes.append(
            f"Notices naming the origin {reading.origin} were searched and read first; "
            f"{read_outside} that the name search alone found were read after them"
            + (
                f", and {cap(budget).lower()} left up to {unread_outside} of those unread: they "
                "matter only where a notice leaves out the origin or writes it differently."
                if unread_outside
                else "."
            )
        )
    if reading.failed:
        notes.append(f"Notices that could not be fetched, so are missing: {len(reading.failed)}.")
    if reading.unattributed:
        notes.append(
            f"Notices skipped for naming no company to tie them to: {len(reading.unattributed)}."
        )
    return notes


def cap(budget: Budget) -> str:
    return f"The cap of {budget.limit} requests and {MAX_SECONDS} seconds per call"


class _Row(BaseModel):
    source: NoticeSource
    id: str
    published: date
    title: str


class _Listing(BaseModel):
    source: NoticeSource
    rows: list[_Row]
    more: int = Field(description="How many matching rows were not listed.")
    failed: bool


async def _live_rows(
    upstream: Upstream,
    budget: Budget,
    *,
    uid: str | None = None,
    keyword: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> _Listing:
    """The rows listed, newest first. A failed page keeps the rows listed before it."""
    rows: list[_Row] = []
    page, total = 0, 0
    while budget.take(1):
        try:
            async with budget.timeout():
                found = await upstream.shab.list_publications(
                    page=page,
                    size=_LIVE_PAGE,
                    uid=uid,
                    keyword=keyword,
                    rubric="HR",
                    date_from=date_from,
                    date_to=date_to,
                )
        except (UpstreamError, TimeoutError) as error:
            _LOGGER.warning(
                "A listing failed", extra={"source": "live", "reason": log_reason(error)}
            )
            return _Listing(source="live", rows=rows, more=0, failed=True)
        total = found.total
        rows += [
            _Row(
                source="live",
                id=str(item.meta.id),
                published=item.meta.publication_date.date(),
                title=item.meta.title.pick("de") or "",
            )
            for item in found.content
        ]
        page += 1
        if len(found.content) < _LIVE_PAGE or len(rows) >= budget.left:
            break
    return _Listing(source="live", rows=rows, more=max(0, total - len(rows)), failed=page == 0)


async def _archive_rows(
    upstream: Upstream, budget: Budget, *, keyword: str, date_to: date | None = None
) -> _Listing:
    """The commercial register rows listed, newest first. A failed page keeps the rows listed
    before it.
    """
    rows: list[_Row] = []
    page, total, seen = 0, 0, 0
    while budget.take(1):
        try:
            async with budget.timeout():
                found = await upstream.shab_archive.search(
                    keyword, page=page, size=_ARCHIVE_PAGE, date_to=date_to
                )
        except (UpstreamError, TimeoutError) as error:
            _LOGGER.warning(
                "A listing failed", extra={"source": "archive", "reason": log_reason(error)}
            )
            return _Listing(source="archive", rows=rows, more=0, failed=True)
        total, seen = found.total, seen + len(found.content)
        rows += [
            _Row(
                source="archive",
                id=row.id,
                published=row.publication_time.date(),
                title=row.title,
            )
            for row in found.content
            if row.heading == "hr"
        ]
        page += 1
        if len(found.content) < _ARCHIVE_PAGE or len(rows) >= budget.left:
            break
    return _Listing(source="archive", rows=rows, more=max(0, total - seen), failed=page == 0)


async def _read(
    upstream: Upstream, rows: list[_Row], budget: Budget, *, listings: list[_Listing]
) -> Reading:
    chosen = rows[: budget.take(len(rows))]
    gate = asyncio.Semaphore(AT_ONCE)

    async def read(row: _Row) -> ReadNotice | Literal["failed", "unattributed", "unread"]:
        try:
            async with budget.timeout(), gate:
                return await _fetch(upstream, row)
        except TimeoutError:
            return "unread"
        except Exception as error:  # noqa: BLE001 - one notice must not fail the call
            _LOGGER.warning(
                "A notice could not be read",
                extra={"source": row.source, "notice_id": row.id, "reason": log_reason(error)},
            )
            return "failed"

    found = await asyncio.gather(*(read(row) for row in chosen))
    more = sum(listing.more for listing in listings)
    return Reading(
        notices=[notice for notice in found if isinstance(notice, ReadNotice)],
        unread=more + len(rows) - len(chosen) + found.count("unread"),
        failed={
            (row.source, row.id)
            for row, notice in zip(chosen, found, strict=True)
            if notice == "failed"
        },
        unattributed={
            (row.source, row.id)
            for row, notice in zip(chosen, found, strict=True)
            if notice == "unattributed"
        },
        listed={(row.source, row.id) for row in rows},
        unlisted=sorted({listing.source for listing in listings if listing.failed}),
    )


async def _fetch(upstream: Upstream, row: _Row) -> ReadNotice | Literal["failed", "unattributed"]:
    """One notice and its person entries; "failed" when it is gone, "unattributed" when it names
    no company to tie them to.
    """
    if row.source == "live":
        notice = await upstream.shab.get_notice(UUID(row.id))
        if notice is None:
            return "failed"
        if notice.company_uid is None:
            return "unattributed"
        company = LiveCompany(uid=notice.company_uid, name=notice.company_name or row.title)
        text, language = notice.publication_text or "", notice.language
    else:
        archived = await upstream.shab_archive.get_notice(row.id)
        if archived is None:
            return "failed"
        if archived.register_id is None:
            return "unattributed"
        company = ArchiveCompany(register_id=archived.register_id, title=row.title)
        text, language = archived.text, None
    text = " ".join(text.split())
    entries = parse_person_entries(text, language)
    events = [
        PersonEvent(
            entry=entry,
            published=row.published,
            notice_id=row.id,
            language=language,
            company=company,
            renamed_to=following if _is_rename(entry, text) else None,
        )
        for entry, following in zip(entries, [*entries[1:], None], strict=False)
    ]
    return ReadNotice(id=row.id, published=row.published, company=company, text=text, events=events)


def _is_rename(entry: PersonEntry, text: str) -> bool:
    """Whether `entry` is the old name a `[bisher: …]` note ends; the parser puts the new name's
    entry right after it.
    """
    old_name = rf"{re.escape(entry.last_name)} ?, (?:\S+\. ?)*{re.escape(entry.first_name)} ?[,\]]"
    return (
        entry.change == "left"
        and entry.origin is None
        and entry.residence is None
        and re.search(_RENAME_NOTE + old_name, text) is not None
    )


def log_reason(error: Exception) -> str:
    """An upstream error strips the query; another error's message may quote a name."""
    return str(error) if isinstance(error, UpstreamError) else type(error).__name__


def digits(text: str) -> str:
    return re.sub(r"[^0-9]", "", text)


def dotted_uid(uid: str) -> str:
    return f"CHE-{uid[:3]}.{uid[3:6]}.{uid[6:]}"


def _dotted_chid(chid: str) -> str:
    """The form the archive's text writes a CH-ID in, CH-123.4.567.890-1."""
    return f"CH-{chid[:3]}.{chid[3]}.{chid[4:7]}.{chid[7:10]}-{chid[10]}"


def _name_variants(names: list[str]) -> set[str]:
    """Each name, and each language of a name written `X SA (X AG) (X Ltd)`."""
    parts = (part for name in names for part in [name, *re.split(r"[()]", name)])
    return {key for part in parts if len(key := _letters(part)) >= _MIN_NAME_LETTERS}


def _filed_under(title: str, names: set[str]) -> bool:
    letters = _letters(title)
    return any(name in letters for name in names)


def _letters(text: str) -> str:
    return re.sub(r"\W", "", text.casefold())
