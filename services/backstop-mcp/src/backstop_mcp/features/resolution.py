"""One resolution algebra, one ambiguity policy, shared by every name-to-record lookup.

Party resolution (`party_resolver`) answers "the user said X — which record is that?"
A later resolver has an obvious shape to adopt.

Vocabulary, used identically on the wire and in the internal types:

* `query` — what the user said.
* `scope`  — the collection the query was resolved against (`organizations`, `people`, ...).
* `candidates` — the plausible matches, when there is more than one.

The policy itself:

1. Exactly one match → `Resolved`. Callers echo the resolved identity so a wrong resolution is
   visible rather than silent.
2. Several matches, single-entity read → elicit a choice from the user. A write never asks: it
   returns the candidates, so the model asks in chat and the client's approval of the write is
   the only prompt.
3. Several matches inside a batch → resolve what resolves and return **one** combined payload,
   so the model asks once rather than N times.
4. Client can't elicit, the user declines or doesn't answer in time
   (`ELICITATION_TIMEOUT_BEFORE_CANCEL_SECONDS` up to 2025-11-25), or the call carries
   skip-confirmation → degrade
   from (2) to the same structured payload as (3), the payload a write returns straight away.
5. Zero matches → `NotFound`, naming the query that was actually used.
"""

import logging
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Annotated, Any, ClassVar, Literal

from fastmcp import Context
from mcp.types import InputRequiredResult
from mcp_elicitation import Elicitation, NeedsChoice, Option
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


# --- Internal algebra -----------------------------------------------------------------------


class Candidate[T](BaseModel):
    """One plausible match.

    `key` is a stable identity used to map an elicitation answer back to `value`; `label` is
    what the user sees. `value` is whatever the calling subsystem resolves to.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    key: str
    label: str
    value: T


class Resolved[T](BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    value: T
    status: Literal["resolved"] = "resolved"


class Ambiguous[T](BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    query: str
    scope: str
    candidates: tuple[Candidate[T], ...]
    status: Literal["ambiguous"] = "ambiguous"


class NotFound(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    query: str
    scope: str
    status: Literal["not_found"] = "not_found"


type Resolution[T] = Annotated[Resolved[T] | Ambiguous[T] | NotFound, Field(discriminator="status")]
type Unresolved[T] = Ambiguous[T] | NotFound


def from_candidates[T](
    candidates: Sequence[Candidate[T]], *, query: str, scope: str
) -> Resolution[T]:
    """Apply steps 1 and 5 of the policy to a raw candidate list."""
    if not candidates:
        return NotFound(query=query, scope=scope)
    if len(candidates) == 1:
        return Resolved(value=candidates[0].value)
    return Ambiguous(query=query, scope=scope, candidates=tuple(candidates))


# --- Batch algebra (policy step 3) ----------------------------------------------------------


class BatchResolvedItem[T](BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    index: int
    value: T


class BatchUnresolvedItem[T](BaseModel):
    """One unresolved batch input. Empty `candidates` means not found."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    index: int
    query: str
    scope: str
    candidates: tuple[Candidate[T], ...]


class BatchResolved[T](BaseModel):
    """Every input resolved. `values` is ordered by input index."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    values: tuple[T, ...]
    status: Literal["resolved"] = "resolved"


class BatchAmbiguous[T](BaseModel):
    """At least one input did not resolve; includes the ones that did, for continuity."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    unresolved: tuple[BatchUnresolvedItem[T], ...]
    resolved: tuple[BatchResolvedItem[T], ...]
    status: Literal["ambiguous"] = "ambiguous"


type BatchResolution[T] = Annotated[
    BatchResolved[T] | BatchAmbiguous[T], Field(discriminator="status")
]


def collect_batch[T](
    outcomes: Sequence[tuple[str, Resolution[T]]],
) -> BatchResolution[T]:
    """Fold per-item resolutions into one batch outcome.

    Each entry pairs the query used with its resolution. A single combined payload is returned
    whenever anything failed to resolve, so the model prompts once for the whole batch.
    """
    resolved: list[BatchResolvedItem[T]] = []
    unresolved: list[BatchUnresolvedItem[T]] = []

    for index, (query, outcome) in enumerate(outcomes):
        if isinstance(outcome, Resolved):
            resolved.append(BatchResolvedItem(index=index, value=outcome.value))
        elif isinstance(outcome, Ambiguous):
            unresolved.append(
                BatchUnresolvedItem(
                    index=index,
                    query=outcome.query,
                    scope=outcome.scope,
                    candidates=outcome.candidates,
                )
            )
        else:
            unresolved.append(
                BatchUnresolvedItem(index=index, query=query, scope=outcome.scope, candidates=())
            )

    if unresolved:
        return BatchAmbiguous(unresolved=tuple(unresolved), resolved=tuple(resolved))
    return BatchResolved(values=tuple(item.value for item in resolved))


# --- Elicitation (policy steps 2 and 4) -----------------------------------------------------
# `mcp_elicitation` asks on either protocol era. Every way a person does not pick (the client
# cannot ask, they decline or don't answer in time, or the call carries skip-confirmation)
# comes back as `NeedsChoice`, which degrades to the `Ambiguous` the caller already handles.


def _options[T](candidates: Sequence[Candidate[T]]) -> list[Option]:
    """One option per candidate key. A label two candidates share gets `[key]`, so both differ."""
    by_key: dict[str, Candidate[T]] = {}
    for candidate in candidates:
        _ = by_key.setdefault(candidate.key, candidate)
    seen = Counter(candidate.label for candidate in by_key.values())
    return [
        Option(
            ref=candidate.key,
            label=(
                candidate.label
                if seen[candidate.label] == 1
                else f"{candidate.label} [{candidate.key}]"
            ),
        )
        for candidate in by_key.values()
    ]


async def elicit_if_ambiguous[T](
    ctx: Context, elicitation: Elicitation, outcome: Resolution[T]
) -> Resolution[T] | InputRequiredResult:
    """Policy step 2: several matches on a single call → ask; otherwise leave the outcome."""
    if not isinstance(outcome, Ambiguous):
        return outcome
    picked = await elicitation.choose_one(
        ctx,
        f'Multiple {outcome.scope} matched "{outcome.query}". Which one did you mean?',
        _options(outcome.candidates),
    )
    if isinstance(picked, InputRequiredResult):
        return picked
    if isinstance(picked, NeedsChoice):
        logger.info(
            "Candidates returned to the model",
            extra={
                "scope": outcome.scope,
                "candidates": len(outcome.candidates),
                "reason": picked.reason,
            },
        )
        return outcome
    chosen = next(candidate for candidate in outcome.candidates if candidate.key == picked.ref)
    return Resolved(value=chosen.value)


# --- LLM-facing response models -------------------------------------------------------------


class CandidateResponse(BaseModel):
    """Base shape every candidate response shares. Subsystems subclass to add their fields."""

    key: str = Field(
        description=(
            "Stable identity for this candidate. Echo it only as part of picking this option "
            "— it is not a Backstop record id."
        )
    )
    label: str = Field(description="What to show the user when asking which record they meant.")


# Generic rather than "subclass and narrow `candidates`": a mutable `list[...]` field is
# invariant, so a subclass redeclaring it as `list[PartyCandidateResponse]` is genuinely
# unsound. Parameterizing gives each subsystem a distinct concrete model — pydantic resolves
# the subscript to a real class, which is also what FastMCP needs for tool output schemas.
class AmbiguousResponse[CandidateT: CandidateResponse](BaseModel):
    """Returned when a query matched several records and no single one could be chosen."""

    status: Literal["ambiguous"] = Field(
        default="ambiguous",
        description="Always 'ambiguous': more than one record matched and none was chosen.",
    )
    query: str = Field(description="The search text that produced these candidates.")
    scope: str = Field(
        description=(
            "Collection the query was resolved against, e.g. 'organizations', 'people', "
            "or 'products'."
        )
    )
    candidates: list[CandidateT] = Field(
        default_factory=list,
        description=(
            "The matching records — not necessarily every match; how many depends on the "
            "lookup. Show `label` to the user, then retry with that candidate's `id` (and "
            "`search_type` when the candidate has one) — never invent an id."
        ),
    )


class NotFoundResponse(BaseModel):
    """Returned when a query matched no records. `query` is the exact term searched for."""

    status: Literal["not_found"] = Field(
        default="not_found",
        description="Always 'not_found': no record matched `query` in `scope`.",
    )
    query: str = Field(description="The search text that matched nothing.")
    scope: str = Field(
        description=(
            "Collection the query was resolved against, e.g. 'organizations', 'people', "
            "or 'products'."
        )
    )


class BatchUnresolvedResponse[CandidateT: CandidateResponse](BaseModel):
    """One batch input that did not resolve, with the candidates (if any) for that input."""

    index: int = Field(description="0-based index of this input in the original batch.")
    query: str = Field(description="The search text for this input.")
    scope: str = Field(description="Collection this input was resolved against.")
    candidates: list[CandidateT] = Field(
        default_factory=list,
        description="Matching records for this input; empty when nothing matched.",
    )


class BatchResolvedResponse[ResolvedT](BaseModel):
    """One batch input that did resolve, kept so the model can continue with it."""

    index: int = Field(description="0-based index of this input in the original batch.")
    value: ResolvedT = Field(description="The identity this input settled on.")


class BatchAmbiguousResponse[CandidateT: CandidateResponse, ResolvedT](BaseModel):
    """One combined payload for a batch where at least one input didn't resolve.

    `resolved` carries the inputs that did settle (policy step 3), so the model can keep those
    and ask once about the rest — dropping them would force re-resolution of work already done.
    """

    status: Literal["ambiguous"] = Field(
        default="ambiguous",
        description="Always 'ambiguous': at least one input in the batch did not resolve.",
    )
    unresolved: list[BatchUnresolvedResponse[CandidateT]] = Field(
        default_factory=list,
        description="Inputs that did not settle, each with its own candidates.",
    )
    resolved: list[BatchResolvedResponse[ResolvedT]] = Field(
        default_factory=list,
        description="Inputs that did settle — keep these rather than re-resolving them.",
    )


type ToCandidateResponse[T, CandidateT] = Callable[[Candidate[T]], CandidateT]
type ToResolvedResponse[T, ResolvedT] = Callable[[T], ResolvedT]


def unresolved_response[T, CandidateT: CandidateResponse, AmbiguousT: AmbiguousResponse[Any]](
    result: Unresolved[T],
    *,
    ambiguous_model: type[AmbiguousT],
    to_candidate: ToCandidateResponse[T, CandidateT],
) -> AmbiguousT | NotFoundResponse:
    """Convert a non-`Resolved` outcome into this subsystem's standard tool response.

    Callers short-circuit on this before doing any tool-specific fetch: there is nothing left
    to look up until the caller either picks a candidate or narrows the query.

    Generic over the ambiguous model itself, not just its candidate type, so a subsystem that
    subclasses `AmbiguousResponse` to reword its schema (`ProductAmbiguousResponse`) gets that
    subclass back rather than the base.
    """
    if isinstance(result, NotFound):
        return NotFoundResponse(query=result.query, scope=result.scope)
    return ambiguous_model(
        query=result.query,
        scope=result.scope,
        candidates=[to_candidate(candidate) for candidate in result.candidates],
    )


def batch_ambiguous_response[T, CandidateT: CandidateResponse, ResolvedT](
    result: BatchAmbiguous[T],
    *,
    batch_model: type[BatchAmbiguousResponse[CandidateT, ResolvedT]],
    unresolved_model: type[BatchUnresolvedResponse[CandidateT]],
    resolved_model: type[BatchResolvedResponse[ResolvedT]],
    to_candidate: ToCandidateResponse[T, CandidateT],
    to_resolved: ToResolvedResponse[T, ResolvedT],
) -> BatchAmbiguousResponse[CandidateT, ResolvedT]:
    """Convert a `BatchAmbiguous` into the wire payload, including already-resolved items."""
    return batch_model(
        unresolved=[
            unresolved_model(
                index=item.index,
                query=item.query,
                scope=item.scope,
                candidates=[to_candidate(candidate) for candidate in item.candidates],
            )
            for item in result.unresolved
        ],
        resolved=[
            resolved_model(index=item.index, value=to_resolved(item.value))
            for item in result.resolved
        ],
    )
