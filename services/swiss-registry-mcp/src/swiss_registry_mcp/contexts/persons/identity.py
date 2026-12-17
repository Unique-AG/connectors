from collections import Counter
from collections.abc import Callable
from datetime import date
from heapq import heapify
from heapq import heappop
from heapq import heappush
from itertools import combinations
import re

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.persons.models import fold
from swiss_registry_mcp.contexts.persons.models import PersonEntry
from swiss_registry_mcp.contexts.persons.models import PersonEvent
from swiss_registry_mcp.contexts.persons.models import plain
from swiss_registry_mcp.contexts.persons.periods import active_since

# A company may print a former residence for up to a year after another printed the new one.
_LAG_YEARS = 1
_LATE_DAYS = 366
# A residence's entry: when, which company, whether it is an exit, and its notice.
type _Listing = tuple[date, str, bool, str]
_PLACE_SEPARATOR = re.compile(r"\s*,\s*|\s+(?:und|et|e|ed)\s+")
# "Muster née Beispiel": a married name, then the birth name.
_BIRTH_NAME = re.compile(r"\s+(?:née|nee|nata|geb\.|geborene)\s+", re.IGNORECASE)
_INITIALS = re.compile(r"(?:\w\.-?)+")

IDENTITY_RULE = (
    "Notices with the same given names and origin places are one person wherever they live, "
    "unless, in one year, two companies list two residences, each in more than one notice, and "
    "neither is a move from the other (the old one printed at most a year late, or by an exit "
    "notice). A shorter list of given names (an initial standing for its name) or an origin "
    "whose places are all among the other's joins only when they also share a residence in the "
    "same years, a year's lag allowed."
)
NAME_VARIANTS = "Each list of given names the joined notices write, oldest first."
ORIGIN_VARIANTS = "Each origin the joined notices write, oldest first."
JOINS = (
    "Why each variant was joined, such as \"'Hans' joined to 'Hans Rudolf': same origin, "
    'residence Adorf 2015-2020".'
)
_MAX_WARNINGS = 5
_CAPPED = f"At most {_MAX_WARNINGS}, then one entry that counts the rest."
POSSIBLE_CONFLATION = (
    "Other people of the same first given name whose origin fits and who lived in the same place "
    "in the same years, such as a father and son: some notices may be theirs. Each names their "
    f"given names, origin and residences. {_CAPPED}"
)
POSSIBLE_SPLIT = (
    "Other people whose names and origin fit but who lived elsewhere: perhaps the same person "
    "after a move. Each names their given names, origin and residences; ask for them too and "
    f"combine the answers if they are one. {_CAPPED}"
)


def candidates(events: list[PersonEvent], last_name: str, first_name: str) -> list[Candidate]:
    """The people `events` name `last_name`, `first_name`, most notices first, each with the
    other candidates it may be confused with or split from.
    """
    first_given = _given_names(first_name)[:1]
    named = [
        event
        for event in events
        if _last_name_is(event.entry.last_name, last_name)
        and _names_fit(_given_names(event.entry.first_name), first_given)
    ]
    groups, _ = _people(named)
    kept = [
        group
        for group in groups
        if any(same_name(event.entry, last_name, first_name) for event in group.events)
    ]
    found = [
        Candidate(
            events=group.events,
            joins=group.joins,
            possible_conflation=[
                _label(other) for other in kept if _apart(group, other, near=True)
            ],
            possible_split=[_label(other) for other in kept if _apart(group, other, near=False)],
        )
        for group in kept
    ]
    return sorted(found, key=lambda candidate: -len(candidate.notice_ids))


def within_lookback(found: list[Candidate], since: date) -> tuple[list[Candidate], int]:
    """The candidates with a role active since `since`, without warnings that name the others,
    and how many were left out.
    """
    shown = [candidate for candidate in found if active_since(candidate.events, since)]
    hidden = {candidate.label for candidate in found if candidate not in shown}
    return [
        candidate.model_copy(
            update={
                "possible_conflation": _capped(
                    [x for x in candidate.possible_conflation if x not in hidden]
                ),
                "possible_split": _capped([x for x in candidate.possible_split if x not in hidden]),
            }
        )
        for candidate in shown
    ], len(found) - len(shown)


def _capped(labels: list[str]) -> list[str]:
    if len(labels) <= _MAX_WARNINGS:
        return labels
    return [*labels[:_MAX_WARNINGS], f"And {len(labels) - _MAX_WARNINGS} more people."]


def people(events: list[PersonEvent]) -> tuple[list[list[PersonEvent]], list[PersonEvent]]:
    """The events of each person, and those that fit no one person or several."""
    groups, unclaimed = _people(events)
    return [group.events for group in groups], unclaimed


def same_name(entry: PersonEntry, last_name: str, first_name: str) -> bool:
    """Whether `entry` is `last_name` and its given names start with `first_name`."""
    wanted = _given_names(first_name)
    given = _given_names(entry.first_name)
    return _last_name_is(entry.last_name, last_name) and _agree(given[: len(wanted)], wanted)


def fits_name(entry: PersonEntry, last_name: str, first_name: str) -> bool:
    """Whether `entry` is `last_name`, its given names starting or started by `first_name`'s."""
    return _last_name_is(entry.last_name, last_name) and _names_fit(
        _given_names(entry.first_name), _given_names(first_name)
    )


def anchor_entry(entry: PersonEntry, last_name: str, first_name: str) -> PersonEntry:
    """A guessed split moved to where `last_name` ends, when `first_name` follows. It yields
    exactly `last_name`, so the identity rules keep it apart from any longer last name.
    """
    if not entry.name_split_uncertain:
        return entry
    words = [*entry.last_name.split(), *entry.first_name.split()]
    wanted = [_letters(word) for word in first_name.split()]
    for end in range(1, len(words)):
        if _letters("".join(words[:end])) == _letters(last_name) and wanted == [
            _letters(word) for word in words[end : end + len(wanted)]
        ]:
            return entry.model_copy(
                update={
                    "last_name": " ".join(words[:end]),
                    "first_name": " ".join(words[end:]),
                    "name_split_uncertain": False,
                }
            )
    return entry


def _last_name_is(written: str, wanted: str) -> bool:
    """Whether `wanted` is the last name written, or its married or birth name."""
    names = {written, *_BIRTH_NAME.split(written)}
    return _letters(wanted) in {_letters(name) for name in names}


def places_fit(first: frozenset[str], second: frozenset[str]) -> bool:
    """Whether the places of one origin are all among the other's. `get_person_mandates` also
    tests an asked-for origin for equality.
    """
    return bool(first and second) and (first <= second or second <= first)


def origin_places(origin: str) -> frozenset[str]:
    """The places of an origin, without case or diacritics: Zurich is Zürich."""
    return frozenset(written_places(fold(origin)))


def written_places(origin: str) -> list[str]:
    """The places of an origin as it writes them, such as Zürich and Lützelflüh."""
    return [place for place in _PLACE_SEPARATOR.split(" ".join(origin.split())) if place]


def name_key(entry: PersonEntry) -> tuple[str, str]:
    """The last name and all given names, as two notices may write them differently."""
    return _letters(entry.last_name), " ".join(_given_names(entry.first_name))


def name_variants(events: list[PersonEvent]) -> list[str]:
    """Each list of given names the events write, oldest first."""
    return _variants(
        events, lambda entry: (" ".join(_given_names(entry.first_name)), entry.first_name)
    )


class Candidate(BaseModel):
    """One person: notices whose names and origins fit and that share a residence in time."""

    events: list[PersonEvent]
    joins: list[str] = Field(default_factory=list)
    possible_conflation: list[str] = Field(default_factory=list)
    possible_split: list[str] = Field(default_factory=list)

    @property
    def notice_ids(self) -> set[str]:
        return {event.notice_id for event in self.events}

    @property
    def last_name(self) -> str:
        return _most_common([event.entry.last_name for event in self.events])

    @property
    def first_names(self) -> str:
        """The longest list of given names, written out rather than initials, so that passing it
        back finds this person alone.
        """
        if variants := name_variants(self.events):
            return max(variants, key=_fullness)
        return _most_common([e.entry.first_name for e in self.events]) if self.events else ""

    @property
    def name_variants(self) -> list[str]:
        return name_variants(self.events)

    @property
    def origin(self) -> str | None:
        origins = [event.entry.origin for event in self.events if event.entry.origin]
        return _most_common(origins) if origins else None

    @property
    def origin_variants(self) -> list[str]:
        return _variants(self.events, lambda entry: (plain(entry.origin or ""), entry.origin or ""))

    @property
    def places(self) -> frozenset[str]:
        """Every place of origin the notices give."""
        return frozenset[str]().union(*(origin_places(origin) for origin in self.origin_variants))

    @property
    def label(self) -> str:
        """How a caller tells this person apart: given names, origin and residences."""
        places = ", ".join(
            f"{place.place} {place.first_year}-{place.last_year}" for place in self.residences
        )
        return f"{self.first_names}, of {' / '.join(self.origin_variants)}, in {places}"

    @property
    def residences(self) -> list[Residence]:
        years: dict[str, list[int]] = {}
        for event in sorted(self.events, key=lambda event: event.published):
            if event.entry.residence:
                years.setdefault(event.entry.residence, []).append(event.published.year)
        return [
            Residence(place=place, first_year=min(seen), last_year=max(seen))
            for place, seen in years.items()
        ]


class Residence(BaseModel):
    place: str = Field(description="The municipality of residence, as the notices write it.")
    first_year: int = Field(description="The year of the first notice that lists it.")
    last_year: int = Field(description="The year of the last notice that lists it.")


class _Variant(BaseModel):
    """The events of one last name, given names and origin places, split by residences that
    `_conflict`.
    """

    events: list[PersonEvent]

    @property
    def entry(self) -> PersonEntry:
        return self.events[0].entry

    @property
    def last(self) -> str:
        return _letters(self.entry.last_name)

    @property
    def given(self) -> tuple[str, ...]:
        return tuple(_given_names(self.entry.first_name))

    @property
    def places(self) -> frozenset[str]:
        return origin_places(self.entry.origin or "")

    @property
    def key(self) -> tuple[str, tuple[str, ...], frozenset[str]]:
        return self.last, self.given, self.places

    @property
    def order(self) -> tuple[str, tuple[str, ...], tuple[str, ...], date]:
        return self.last, self.given, tuple(sorted(self.places)), self.events[0].published

    @property
    def years(self) -> dict[str, list[int]]:
        """The years of its notices at each residence."""
        seen: dict[str, list[int]] = {}
        for event in self.events:
            seen.setdefault(plain(event.entry.residence or ""), []).append(event.published.year)
        return seen

    @property
    def written(self) -> tuple[str, str]:
        """The given names and origin as most of its notices write them."""
        return (
            _most_common([event.entry.first_name for event in self.events]),
            _most_common([event.entry.origin or "" for event in self.events]),
        )


class _Group(BaseModel):
    variants: list[_Variant]
    rank: tuple[int, int] = Field(
        description="Where one list of all groups holds it: the latest join first, then the "
        "variants never joined, in order."
    )
    joins: list[str] = Field(default_factory=list)
    claimed: list[PersonEvent] = Field(default_factory=list)

    @property
    def events(self) -> list[PersonEvent]:
        return [*(event for variant in self.variants for event in variant.events), *self.claimed]


def _people(events: list[PersonEvent]) -> tuple[list[_Group], list[PersonEvent]]:
    same: dict[tuple[str, tuple[str, ...], frozenset[str]], list[PersonEvent]] = {}
    for event in sorted(events, key=lambda event: event.published):
        if _placed(event.entry):
            entry = event.entry
            key = (
                _letters(entry.last_name),
                tuple(_given_names(entry.first_name)),
                origin_places(entry.origin or ""),
            )
            same.setdefault(key, []).append(event)
    variants = sorted(
        (_Variant(events=part) for found in same.values() for part in _split_by_residence(found)),
        key=lambda variant: variant.order,
    )
    return _claim(_cluster(variants), [event for event in events if not _placed(event.entry)])


def _placed(entry: PersonEntry) -> bool:
    return bool(entry.origin and entry.residence)


def _cluster(variants: list[_Variant]) -> list[_Group]:
    """Joins variants sharing a residence in time, unless one could be another's, per last name."""
    # ponytail: each join rescans one last name's pairs; cache the pair links if it ever shows.
    lists: dict[str, list[_Group]] = {}
    for index, variant in enumerate(variants):
        lists.setdefault(variant.last, []).append(_Group(variants=[variant], rank=(1, index)))
    pending = [
        (*_ranks(join), last, join)
        for last, groups in lists.items()
        if (join := _next_join(groups))
    ]
    heapify(pending)
    step = 0
    while pending:
        *_, last, (first, second, basis) = heappop(pending)
        step += 1
        merged = _Group(
            variants=[*first.variants, *second.variants],
            joins=[*first.joins, *second.joins, basis],
            rank=(0, -step),
        )
        lists[last] = [
            merged,
            *(group for group in lists[last] if group is not first and group is not second),
        ]
        if join := _next_join(lists[last]):
            heappush(pending, (*_ranks(join), last, join))
    return sorted((group for groups in lists.values() for group in groups), key=lambda g: g.rank)


def _ranks(join: tuple[_Group, _Group, str]) -> tuple[tuple[int, int], tuple[int, int]]:
    return join[0].rank, join[1].rank


def _next_join(groups: list[_Group]) -> tuple[_Group, _Group, str] | None:
    for first, second in combinations(groups, 2):
        link = _link(first, second, observed=True)
        if link and _joinable(first, second, groups):
            return first, second, _basis(*link)
    return None


def _joinable(first: _Group, second: _Group, groups: list[_Group]) -> bool:
    """Whether the two may join, and no third group linked to either may join only one of them."""
    return (
        _may_join(first, second)
        and not _bridges_villages(first, second)
        and all(
            _may_join(other, first)
            and _may_join(other, second)
            and not _bridges_villages(other, first, second)
            for other in groups
            if other is not first
            and other is not second
            and (_link(other, first) or _link(other, second))
        )
    )


def _bridges_villages(*groups: _Group) -> bool:
    """Whether the groups together hold a pair of villages, with their municipality written alone,
    that no group holds by itself.
    """
    own = set[frozenset[str]]().union(*(_village_pairs([group]) for group in groups))
    return not _village_pairs(list(groups)) <= own


def _village_pairs(groups: list[_Group]) -> set[frozenset[str]]:
    """Each two villages of a municipality the groups also hold written alone."""
    places = {fold(place) for group in groups for v in group.variants for place in v.years}
    return {
        frozenset(pair)
        for pair in combinations(sorted(places), 2)
        if (town := _municipality(pair[0])) and town == _municipality(pair[1]) and town in places
    }


def _may_join(first: _Group, second: _Group) -> bool:
    """Whether the two fit and hold no two parts of one name and origin that residences split."""
    return _fit(first, second) and not any(
        one.key == other.key for one in first.variants for other in second.variants
    )


def _apart(group: _Group, other: _Group, *, near: bool) -> bool:
    """Whether `other` is a separate person with a fitting origin in the same place at the same
    time (`near`), or one that fits in name and origin but lives elsewhere.
    """
    if other is group:
        return False
    shared = any(_shared(one, two) for one in group.variants for two in other.variants)
    return shared if near else not shared and _fit(group, other)


def _link(
    first: _Group, second: _Group, *, observed: bool = False
) -> tuple[_Variant, _Variant] | None:
    return next(
        (
            (one, other)
            for one in first.variants
            for other in second.variants
            if _linked(one, other, observed=observed)
        ),
        None,
    )


def _fit(first: _Group, second: _Group) -> bool:
    return all(_compatible(one, other) for one in first.variants for other in second.variants)


def _compatible(first: _Variant, second: _Variant) -> bool:
    return (
        first.last == second.last
        and _names_fit(list(first.given), list(second.given))
        and places_fit(first.places, second.places)
    )


def _linked(first: _Variant, second: _Variant, *, observed: bool) -> bool:
    return (
        _names_fit(list(first.given), list(second.given))
        and _shared(first, second, observed=observed) is not None
    )


def _shared(
    first: _Variant, second: _Variant, *, observed: bool = False
) -> tuple[str, int, int] | None:
    """A residence both list in overlapping years, with its first and last year, or (`observed`)
    in notices a year's lag apart, with their years. A shorter given name matches another spelling.
    """
    if first.last != second.last or not places_fit(first.places, second.places):
        return None
    pairs = [
        (place, other)
        for place in first.years
        for other in second.years
        if fold(place) == fold(other)
    ]
    if len(first.given) != len(second.given):
        pairs += [
            (place, other)
            for place in first.years
            for other in second.years
            if fold(place) != fold(other) and _same_place(fold(place), fold(other))
        ]
    for place, other in pairs:
        seen, other_seen = first.years[place], second.years[other]
        if observed:
            near = [
                year
                for one in seen
                for two in other_seen
                if abs(one - two) <= _LAG_YEARS
                for year in (one, two)
            ]
            if near:
                return place, min(near), max(near)
            continue
        start, end, other_start, other_end = min(seen), max(seen), min(other_seen), max(other_seen)
        if start <= other_end + _LAG_YEARS and other_start <= end + _LAG_YEARS:
            return place, min(start, other_start), max(end, other_end)
    return None


def _same_place(first: str, second: str) -> bool:
    """Whether `_same_places` of just the two names makes them one, so a village of a canton is
    not the canton's other village.
    """
    roots = _same_places({first, second})
    return roots[first] == roots[second]


def _basis(first: _Variant, second: _Variant) -> str:
    """Why two variants are one person, such as "'Hans' joined to 'Hans Rudolf': same origin,
    residence Adorf 2015-2020".
    """
    short, long = sorted((first, second), key=lambda v: (len(v.given), len(v.places)))
    (short_name, short_origin), (long_name, long_origin) = short.written, long.written
    shared = _shared(short, long, observed=True)
    assert shared is not None, "a join needs a shared residence"
    place = next(
        event.entry.residence or ""
        for event in short.events
        if plain(event.entry.residence or "") == shared[0]
    )
    where = f"residence {place} {shared[1]}-{shared[2]}"
    if short.places == long.places:
        return f"'{short_name}' joined to '{long_name}': same origin, {where}"
    if short.given == long.given:
        return f"origin '{short_origin}' joined to '{long_origin}': same given names, {where}"
    return f"'{short_name}, of {short_origin}' joined to '{long_name}, of {long_origin}': {where}"


def _label(group: _Group) -> str:
    return Candidate(events=group.events).label


def _claim(
    groups: list[_Group], events: list[PersonEvent]
) -> tuple[list[_Group], list[PersonEvent]]:
    """`groups` with each event that lacks an origin or a residence joined to its one owner, and
    the events that have none or several.
    """
    claimed: dict[int, list[PersonEvent]] = {}
    unclaimed: list[PersonEvent] = []
    for event in events:
        owners = _owners(groups, event)
        if len(owners) == 1:
            claimed.setdefault(owners[0], []).append(event)
        else:
            unclaimed.append(event)
    return [
        group.model_copy(update={"claimed": claimed.get(index, [])})
        for index, group in enumerate(groups)
    ], unclaimed


def _owners(groups: list[_Group], unplaced: PersonEvent) -> list[int]:
    """The groups that may own an event: by the new name's origin for a rename, else by a notice
    at the same company. A residence of the group picks between several; a new name form needs one.
    """
    entry, renamed = unplaced.entry, unplaced.renamed_to
    named = [
        index
        for index, group in enumerate(groups)
        if _owns_name(group, entry)
        and (entry.origin is None or places_fit(_places(group), origin_places(entry.origin)))
    ]
    if renamed is None:
        residence = entry.residence
        owners = [
            index
            for index in named
            if any(event.company_id == unplaced.company_id for event in groups[index].events)
            and (
                not _is_other_form(groups[index], entry)
                or _lives_where(groups[index], residence, near=unplaced.published.year)
            )
        ]
    else:
        residence = renamed.residence
        owners = [
            index
            for index in named
            if renamed.origin and places_fit(_places(groups[index]), origin_places(renamed.origin))
        ]
    if len(owners) > 1 and residence:
        owners = [index for index in owners if _lives_where(groups[index], residence)]
    return owners


def _owns_name(group: _Group, entry: PersonEntry) -> bool:
    return group.variants[0].last == _letters(entry.last_name) and all(
        _names_fit(list(variant.given), _given_names(entry.first_name))
        for variant in group.variants
    )


def _is_other_form(group: _Group, entry: PersonEntry) -> bool:
    """Whether the entry's given names are none of the group's and say less or more than one of
    them: another number of names, or an initial against the name.
    """
    names = tuple(_given_names(entry.first_name))
    return all(names != v.given for v in group.variants) and any(
        len(names) != len(v.given)
        or any(n.endswith(".") != g.endswith(".") for n, g in zip(names, v.given, strict=False))
        for v in group.variants
    )


def _lives_where(group: _Group, residence: str | None, *, near: int | None = None) -> bool:
    """Whether the group lives at `residence`, in a notice a year's lag from `near` if given."""
    return lives_in(
        [
            place
            for variant in group.variants
            for place, seen in variant.years.items()
            if near is None or any(abs(year - near) <= _LAG_YEARS for year in seen)
        ],
        residence,
    )


def lives_in(places: list[str], residence: str | None) -> bool:
    """Whether `residence` is, by `_same_place`, one of `places`. A blank one is none of them."""
    wanted = fold(residence or "")
    return bool(wanted) and any(_same_place(wanted, fold(place)) for place in places)


def _places(group: _Group) -> frozenset[str]:
    return frozenset[str]().union(*(variant.places for variant in group.variants))


def _names_fit(first: list[str], second: list[str]) -> bool:
    """Whether one list of given names starts the other."""
    shorter = min(len(first), len(second))
    return shorter > 0 and _agree(first[:shorter], second[:shorter])


def _variants(
    events: list[PersonEvent], read: Callable[[PersonEntry], tuple[str, str]]
) -> list[str]:
    """Each value `read` gives as (key, as written), oldest first, as most notices write it."""
    written: dict[str, list[str]] = {}
    for event in sorted(events, key=lambda event: event.published):
        key, text = read(event.entry)
        if key:
            written.setdefault(key, []).append(text)
    return [_most_common(texts) for texts in written.values()]


def _fullness(names: str) -> tuple[int, int]:
    given = _given_names(names)
    return len(given), sum(not name.endswith(".") for name in given)


def _most_common(values: list[str]) -> str:
    return Counter(values).most_common(1)[0][0]


def _split_by_residence(events: list[PersonEvent]) -> list[list[PersonEvent]]:
    listed: dict[str, list[_Listing]] = {}
    ids: dict[str, set[str]] = {}
    names: dict[str, set[str]] = {}
    same_place = _same_places({fold(event.entry.residence or "") for event in events})
    for event in events:
        place = same_place[fold(event.entry.residence or "")]
        listed.setdefault(place, []).append(
            (event.published, event.company_id, event.entry.change == "left", event.notice_id)
        )
        ids.setdefault(place, set()).add(event.company_id)
        names.setdefault(place, set()).add(plain(event.company_name))
    clusters: list[list[str]] = []
    for place in sorted(listed, key=lambda place: -len(listed[place])):
        fitting = [
            cluster
            for cluster in clusters
            if not any(_conflict(listed[place], listed[other]) for other in cluster)
        ]
        # An archive notice older than the UID names its company by CH-ID: the name tells.
        sharing = [c for c in fitting if any(ids[place] & ids[other] for other in c)] or [
            c for c in fitting if any(names[place] & names[other] for other in c)
        ]
        # A residence that fits several people and shares a company with no one of them stays apart.
        home = sharing if len(sharing) == 1 else fitting if len(fitting) == 1 else []
        if home:
            home[0].append(place)
        else:
            clusters.append([place])
    return [
        [event for event in events if same_place[fold(event.entry.residence or "")] in cluster]
        for cluster in clusters
    ]


def _same_places(places: set[str]) -> dict[str, str]:
    """Each place mapped to one name for it: `Adorf (Bdorf)` is Adorf, and is Bdorf when the
    notices write Bdorf alone and no other village of Bdorf.
    """
    root = {place: place for place in places}
    villages = Counter(_municipality(place) for place in places)

    def find(place: str) -> str:
        while root[place] != place:
            place = root[place]
        return place

    for place in places:
        municipality = _municipality(place)
        parts = [place.partition("(")[0].strip()]
        if villages[municipality] == 1:
            parts.append(municipality)
        for part in parts:
            if part in root:
                root[find(part)] = find(place)
    return {place: find(place) for place in places}


def _municipality(place: str) -> str:
    return place.partition("(")[2].rstrip(")").strip()


def _conflict(first: list[_Listing], second: list[_Listing]) -> bool:
    """Whether two residences are two people's: each has more than one notice, different
    companies list them in one year, and neither is a move from the other.
    """
    return (
        min(len({notice for *_, notice in first}), len({notice for *_, notice in second})) > 1
        and _listed_apart(first, second)
        and not (_moved(first, second) or _moved(second, first))
    )


def _listed_apart(first: list[_Listing], second: list[_Listing]) -> bool:
    """Whether, in one year, a company lists only the first residence and another the second."""
    for year in {day.year for day, *_ in first} & {day.year for day, *_ in second}:
        ones = {company for day, company, *_ in first if day.year == year}
        others = {company for day, company, *_ in second if day.year == year}
        if ones - others and others - ones:
            return True
    return False


def _moved(old: list[_Listing], new: list[_Listing]) -> bool:
    """Whether `old` came first and, once `new` appears, is printed only up to `_LATE_DAYS` late,
    by an exit, or by a company whose first notice of them is an exit: each repeats a register.
    """
    start = min(day for day, *_ in new)
    first = {company: min(day for day, c, *_ in old if c == company) for _, company, *_ in old}
    exited = {company for day, company, left, _ in old if left and day == first[company]}
    return min(day for day, *_ in old) < start and all(
        left or (day - start).days <= _LATE_DAYS or company in exited
        for day, company, left, _ in old
        if day >= start
    )


def _given_names(names: str) -> list[str]:
    """The given names and initials, such as R. or H.-R., without a title such as Dr."""
    return [
        name
        for name in names.casefold().split()
        if not name.endswith(".") or _INITIALS.fullmatch(name)
    ]


def _agree(first: list[str], second: list[str]) -> bool:
    """Whether two lists of given names are the same, an initial standing for a name."""
    return len(first) == len(second) and all(
        _same_given(one, other) for one, other in zip(first, second, strict=True)
    )


def _same_given(one: str, other: str) -> bool:
    """Whether two given names agree, `H.-R.` with `Hans-Rudolf` part by part."""
    ones, others = one.split("-"), other.split("-")
    if len(ones) != len(others):
        fewer = min(ones, others, key=len)
        return len(fewer) == 1 and len(fewer[0]) == 2 and fewer[0][1] == "." and one[0] == other[0]
    return all(
        a == b or (a[:1] == b[:1] and "." in (a[-1:], b[-1:]))
        for a, b in zip(ones, others, strict=True)
    )


def _letters(name: str) -> str:
    return "".join(char for char in name.casefold() if char.isalpha())
