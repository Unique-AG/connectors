"""Request shapes and first/next → fetch-input helpers for `get_activity_history`."""

import logging
from collections.abc import Mapping
from datetime import date
from typing import Annotated, ClassVar, Literal, Self

from fastmcp import Context
from mcp.types import InputRequiredResult
from mcp_elicitation import Elicitation, needs_answer
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backstop_mcp.features.activity_history import (
    ActivityContinuationResponse,
    ActivityType,
    Segment,
)
from backstop_mcp.features.entity_types import SearchType
from backstop_mcp.features.party_resolver import (
    PARTY_ID_REQUIRES_SEARCH_TYPE_DESCRIPTION,
    REQUIRED_SEARCH_TYPE_DESCRIPTION,
    SEARCH_REQUIRES_SEARCH_TYPE_DESCRIPTION,
    PartyAmbiguousResponse,
    ResolvedPartyDto,
    ResolvePartyQuery,
    blank_to_none,
    require_exactly_one_party_selector,
    require_path_segment,
    unresolved_party_response,
)
from backstop_mcp.features.resolution import (
    NotFoundResponse,
    Resolved,
    elicit_if_ambiguous,
)
from backstop_mcp.models import NonEmptyStr

logger = logging.getLogger(__name__)

_DEFAULT_ACTIVITY_TYPES: tuple[ActivityType, ...] = (
    "meeting",
    "call",
    "note",
    "email",
    "document",
)


class ActivityHistoryFirstPageInput(BaseModel):
    """Start a new activity timeline for a party."""

    type: Literal["first"] = Field(
        description=(
            "Required. Must be `first` to start a party's timeline. A `next` request uses "
            "the other shape and cannot omit this discriminator."
        )
    )
    search_type: Annotated[
        SearchType,
        Field(description=REQUIRED_SEARCH_TYPE_DESCRIPTION),
    ]
    party_id: Annotated[
        NonEmptyStr | None,
        Field(description=PARTY_ID_REQUIRES_SEARCH_TYPE_DESCRIPTION),
    ] = None
    search: Annotated[
        NonEmptyStr | None,
        Field(description=SEARCH_REQUIRES_SEARCH_TYPE_DESCRIPTION),
    ] = None
    activity_types: Annotated[
        list[ActivityType] | None,
        Field(
            min_length=1,
            description=(
                "Which streams to fetch: meeting, call, note, email, document. `call` is "
                "this tool's token for calls; `search_activities` uses `meeting_call`. "
                "Defaults to all five. Must be non-empty when provided."
            ),
        ),
    ] = None
    since: Annotated[
        date | None,
        Field(
            description=(
                "Only include activity on or after this date. Must not be after `until` when "
                "both are set. There is no default window: omitting both `since` and `until` "
                "returns the newest activity regardless of age, which may be old."
            ),
        ),
    ] = None
    until: Annotated[
        date | None,
        Field(
            description=(
                "Only include activity on or before this date. Must not be before `since` when "
                "both are set. Future-dated meetings and calls are included, not filtered, "
                "when this is left unset."
            ),
        ),
    ] = None
    activity_tag_ids: Annotated[
        list[str] | None,
        Field(
            min_length=1,
            description=(
                "AND: a row must carry every id. To match any of several tags, use "
                "search_activities, whose list is OR. Echo ids from list_activity_tags; never "
                "invent them. Emails have no tags and are omitted from the result when this "
                "is set."
            ),
        ),
    ] = None
    limit: Annotated[
        int | None,
        Field(
            gt=0,
            description=(
                "Page size per stream (not a total cap — a response can carry up to `limit` "
                "records per active stream). Defaults to this server's configured page size."
            ),
        ),
    ] = None

    @field_validator("party_id", "search", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return blank_to_none(value)

    @model_validator(mode="after")
    def _exactly_one_selector(self) -> Self:
        require_exactly_one_party_selector(party_id=self.party_id, search=self.search)
        return self

    @model_validator(mode="after")
    def _since_not_after_until(self) -> Self:
        if self.since is not None and self.until is not None and self.since > self.until:
            raise ValueError("since must not be after until")
        return self

    @model_validator(mode="after")
    def _tag_filter_leaves_a_tagged_stream(self) -> Self:
        if not self.activity_tag_ids:
            return self
        remaining = [
            item for item in effective_activity_types(self.activity_types) if item != "email"
        ]
        if not remaining:
            raise ValueError(
                "activity_tag_ids cannot be used with only the email stream; emails have no tags"
            )
        return self


class ActivityHistoryNextPageInput(BaseModel):
    """Fetch the next page of a timeline already in progress."""

    type: Literal["next"] = Field(
        description=(
            "Required. Must be `next` to continue a timeline already in progress. Echo "
            "`search_type`, `entity_id`, and `next` from the prior response — do not start "
            "a new resolve on this shape."
        )
    )
    search_type: Annotated[
        SearchType,
        Field(
            description=(
                "Trusted `search_type` copied from a prior `get_activity_history` response's "
                "`resolved.search_type`. Never invent or guess."
            ),
        ),
    ]
    entity_id: Annotated[
        NonEmptyStr,
        Field(
            description=(
                "Trusted Backstop entity id copied from a prior `get_activity_history` "
                "response's `resolved.id`. Never invent or guess."
            ),
        ),
    ]
    next: Annotated[
        dict[ActivityType, ActivityContinuationResponse],
        Field(
            min_length=1,
            description=(
                "Map of `activity_type` to that stream's prior `groups[type].next` object "
                "(`limit`, `offset`, optional `since`/`until`/`activity_tag_ids`), copied "
                "exactly, field for field; never edit or compute a value, and do not pass bare "
                "integers. Omit streams whose `groups[type].next` is "
                "absent (or null) — those streams are exhausted. At least one entry is "
                "required. A one-entry map deepens a single stream; several entries continue "
                "those streams together. Never invent or guess."
            ),
        ),
    ]

    @model_validator(mode="after")
    def _entity_id_is_a_path_segment(self) -> Self:
        require_path_segment(self.entity_id, field_name="entity_id")
        return self


type ActivityHistoryPageInput = Annotated[
    ActivityHistoryFirstPageInput | ActivityHistoryNextPageInput,
    Field(discriminator="type"),
]


class FetchArgs(BaseModel):
    """Mode-agnostic inputs for the concurrent party + activity-type fan-out."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    segment: Segment
    entity_id: str
    party: ResolvedPartyDto
    continuations: Mapping[ActivityType, ActivityContinuationResponse]


def effective_activity_types(
    activity_types: list[ActivityType] | None,
    *,
    activity_tag_ids: list[str] | None = None,
) -> tuple[ActivityType, ...]:
    types = _DEFAULT_ACTIVITY_TYPES if not activity_types else tuple(dict.fromkeys(activity_types))
    if activity_tag_ids:
        return tuple(item for item in types if item != "email")
    return types


async def extract_fetch_activity_history_args(
    ctx: Context,
    elicitation: Elicitation,
    resolve_party_query: ResolvePartyQuery,
    request: ActivityHistoryFirstPageInput | ActivityHistoryNextPageInput,
    *,
    page_size: int,
) -> FetchArgs | PartyAmbiguousResponse | NotFoundResponse | InputRequiredResult:
    """Turn a first/next page input into shared fetch inputs, or an unresolved party response.

    Pydantic already validates/discriminates the wire shape (`ActivityHistoryPageInput`). This
    step is separate because it does async I/O: party resolve on `first`. `next` copies
    `search_type` / `entity_id` / continuations from the request with no HTTP.
    """
    match request:
        case ActivityHistoryNextPageInput(
            search_type=search_type, entity_id=entity_id, next=continuations
        ):
            args = FetchArgs(
                segment=search_type,
                entity_id=entity_id,
                party=ResolvedPartyDto(id=entity_id, search_type=search_type, name=None),
                continuations=dict(continuations),
            )
            logger.info(
                "Prepared next activity page request",
                extra={
                    "segment": args.segment,
                    "entity_id": args.entity_id,
                    "activity_types": list(args.continuations),
                },
            )
            return args
        case ActivityHistoryFirstPageInput(
            party_id=party_id,
            search=search,
            search_type=search_type,
            activity_types=activity_types,
            since=since,
            until=until,
            limit=limit,
            activity_tag_ids=activity_tag_ids,
        ):
            result = await resolve_party_query.run(
                search_type=search_type,
                party_id=party_id,
                search=search,
            )
            result = await elicit_if_ambiguous(ctx, elicitation, result)
            if needs_answer(result):
                return result
            if not isinstance(result, Resolved):
                logger.info(
                    "Party unresolved for activity history",
                    extra={
                        "search_type": search_type,
                        "has_party_id": party_id is not None,
                        "has_search": search is not None,
                        "status": result.status,
                    },
                )
                return unresolved_party_response(result)
            party = result.value
            tag_ids = tuple(activity_tag_ids) if activity_tag_ids else None
            effective_types = effective_activity_types(
                activity_types, activity_tag_ids=activity_tag_ids
            )
            effective_page_size = limit if limit is not None else page_size
            # Person quick-search uses shared PERSON_* types, so a hit may be contacts/
            # employees — follow `party.search_type` like `get_person`, not the requested one.
            args = FetchArgs(
                segment=party.search_type,
                entity_id=party.id,
                party=party,
                continuations={
                    activity_type: ActivityContinuationResponse(
                        limit=effective_page_size,
                        offset=0,
                        since=since,
                        until=until,
                        activity_tag_ids=tag_ids,
                    )
                    for activity_type in effective_types
                },
            )
            logger.info(
                "Prepared first activity page request",
                extra={
                    "segment": args.segment,
                    "entity_id": args.entity_id,
                    "activity_types": list(args.continuations),
                },
            )
            return args
