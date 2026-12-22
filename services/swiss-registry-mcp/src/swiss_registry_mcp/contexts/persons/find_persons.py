from datetime import date

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.persons.identity import Candidate
from swiss_registry_mcp.contexts.persons.identity import candidates
from swiss_registry_mcp.contexts.persons.identity import IDENTITY_RULE
from swiss_registry_mcp.contexts.persons.identity import JOINS
from swiss_registry_mcp.contexts.persons.identity import NAME_VARIANTS
from swiss_registry_mcp.contexts.persons.identity import ORIGIN_VARIANTS
from swiss_registry_mcp.contexts.persons.identity import POSSIBLE_CONFLATION
from swiss_registry_mcp.contexts.persons.identity import POSSIBLE_SPLIT
from swiss_registry_mcp.contexts.persons.identity import Residence
from swiss_registry_mcp.contexts.persons.identity import within_lookback
from swiss_registry_mcp.contexts.persons.models import company_folds
from swiss_registry_mcp.contexts.persons.models import PERSON_SOURCE
from swiss_registry_mcp.contexts.persons.notices import Budget
from swiss_registry_mcp.contexts.persons.notices import coverage_notes
from swiss_registry_mcp.contexts.persons.notices import read_person_notices
from swiss_registry_mcp.contexts.persons.passages import cut_notes
from swiss_registry_mcp.contexts.persons.passages import MAX_PASSAGES
from swiss_registry_mcp.contexts.persons.passages import UNPARSED_DESCRIPTION
from swiss_registry_mcp.contexts.persons.passages import unparsed_passages
from swiss_registry_mcp.contexts.persons.passages import UnparsedPassage
from swiss_registry_mcp.contexts.persons.periods import lookback_cutoff
from swiss_registry_mcp.contexts.persons.periods import lookback_note
from swiss_registry_mcp.contexts.sources import Source
from swiss_registry_mcp.upstream import Upstream

MAX_CANDIDATES = 30
IDENTITY_NOTE = (
    f"{IDENTITY_RULE} Variants left apart are linked by `possible_split`, and two people with "
    "the same given names and origin who lived in one place at one time show as one."
)


async def find_persons(
    *, upstream: Upstream, last_name: str, first_name: str, lookback_years: int
) -> PersonCandidates:
    with Budget() as budget:
        reading = await read_person_notices(
            upstream=upstream, last_name=last_name, first_name=first_name, budget=budget
        )
        reading = reading.anchored(last_name, first_name)
        since = lookback_cutoff(lookback_years, date.today())
        found, hidden = within_lookback(candidates(reading.events, last_name, first_name), since)
        passages = unparsed_passages(reading.notices, last_name, first_name)
        notes = [IDENTITY_NOTE, *coverage_notes(reading, budget), *cut_notes(passages)]
        if hidden:
            notes.append(lookback_note(hidden, lookback_years, "Candidates"))
        return PersonCandidates(
            candidates=[_summary(candidate) for candidate in found[:MAX_CANDIDATES]],
            total_candidates=len(found),
            unparsed=passages[:MAX_PASSAGES],
            notices_read=reading.read,
            notes=notes,
            source=PERSON_SOURCE,
        )


def _summary(candidate: Candidate) -> PersonCandidate:
    years = [event.published.year for event in candidate.events]
    folds = company_folds(candidate.events)
    companies: dict[str, CandidateCompany] = {}
    for event in sorted(candidate.events, key=lambda event: event.published):
        key = folds.get(event.company_id, event.company_id)
        known = companies.get(key)
        companies[key] = CandidateCompany(
            name=event.company_name,
            on_board=event.entry.on_board or (known is not None and known.on_board),
        )
    return PersonCandidate(
        last_name=candidate.last_name,
        first_names=candidate.first_names,
        origin=candidate.origin or "",
        residences=candidate.residences,
        first_year=min(years),
        last_year=max(years),
        companies=list(companies.values()),
        notices=len(candidate.notice_ids),
        name_variants=candidate.name_variants,
        origin_variants=candidate.origin_variants,
        joins=candidate.joins,
        possible_conflation=candidate.possible_conflation,
        possible_split=candidate.possible_split,
    )


class CandidateCompany(BaseModel):
    name: str = Field(description="The company's name in the latest notice that names them.")
    on_board: bool = Field(description="Whether a notice lists them on its board.")


class PersonCandidate(BaseModel):
    last_name: str = Field(description="The last name as the notices write it.")
    first_names: str = Field(description="All given names, as most notices write them.")
    origin: str = Field(
        description="The place of origin (Heimatort), or the nationality of a foreigner. Pass "
        "it to `get_person_mandates`, which searches the first three places of an origin first."
    )
    residences: list[Residence] = Field(
        description="Where the notices say they live, in the order they first appear. Pass one "
        "to `get_person_mandates` when two candidates share the origin."
    )
    first_year: int = Field(description="The year of the first notice that names them.")
    last_year: int = Field(description="The year of the latest notice that names them.")
    companies: list[CandidateCompany] = Field(
        description="Every company whose notices name them, in any role."
    )
    notices: int = Field(description="How many notices name them.")
    name_variants: list[str] = Field(description=NAME_VARIANTS)
    origin_variants: list[str] = Field(description=ORIGIN_VARIANTS)
    joins: list[str] = Field(description=JOINS)
    possible_conflation: list[str] = Field(description=POSSIBLE_CONFLATION)
    possible_split: list[str] = Field(description=POSSIBLE_SPLIT)


class PersonCandidates(BaseModel):
    candidates: list[PersonCandidate] = Field(
        description=f"The people found, most notices first, at most {MAX_CANDIDATES}. One with no "
        "role active within the lookback is left out; Zefix deletions do not end a role for that."
    )
    total_candidates: int = Field(
        description="How many were found, so `total_candidates - len(candidates)` were cut."
    )
    unparsed: list[UnparsedPassage] = Field(description=UNPARSED_DESCRIPTION)
    notices_read: int = Field(description="How many notices were read to find them.")
    notes: list[str] = Field(description="What the answer may miss. Pass them on.")
    source: Source
