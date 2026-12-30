from datetime import datetime
from datetime import UTC
import logging

from pydantic import BaseModel
from pydantic import Field
from pydantic import JsonValue
from pydantic import TypeAdapter
from pydantic import ValidationError

from referrals_mcp.contexts.networks.answer import Lead
from referrals_mcp.contexts.networks.answer import LeadRow
from referrals_mcp.contexts.networks.answer import NetworkClient
from referrals_mcp.contexts.networks.answer import NetworkCounts
from referrals_mcp.contexts.networks.requests import NetworkSource
from referrals_mcp.upstream import content_file
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
# How much later than a lead's answer the space may stamp the file it drew: the space's clock and
# Unique's are not the same one.
_CLOCK_SLACK_SECONDS = 300


async def read_people(
    upstream: Upstream, source: NetworkSource, *, offset: int, limit: int
) -> NetworkPeople | None:
    """`limit` people of the network's result file from `offset` on, in its order, without
    their sources, or None when the file cannot be read or is not about the client `source`
    names. Raises NetworkReplacedError once a later research drew the file again.
    """
    file = await _read(upstream, source, _PEOPLE)
    if file is None:
        return None
    end = offset + limit
    return NetworkPeople(
        client=file.client,
        counts=file.counts,
        generated_at=file.generated_at,
        total=len(file.people),
        people=file.people[offset:end],
        next_offset=end if end < len(file.people) else None,
    )


async def pin_drawing(
    upstream: Upstream, source: NetworkSource, *, drawn_by: float
) -> NetworkSource | None:
    """`source` sealed to its file's drawing, or None when the file cannot be read or was drawn
    after `drawn_by`. A file whose time is no ISO 8601 time is not sealed.
    """
    unsealed = source.model_copy(update={"generated_at": None})
    file = await _read(upstream, unsealed, _FILE)
    if file is None:
        return None
    drawn = _timestamp(file.generated_at)
    if drawn is None:
        return unsealed
    if drawn > drawn_by + _CLOCK_SLACK_SECONDS:
        return None
    return source.model_copy(update={"generated_at": file.generated_at})


def _timestamp(text: str) -> float | None:
    """`text` in seconds since the epoch, a time without an offset read as UTC; None when it is
    no ISO 8601 time.
    """
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return (moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)).timestamp()


async def read_lead(upstream: Upstream, source: NetworkSource, lead_id: str) -> Lead | None:
    """The lead `lead_id` in the network's result file, with their sources, or None when the
    file cannot be read, is not about the client `source` names, or has no such lead. Raises
    NetworkReplacedError once a later research drew the file again.
    """
    file = await _read(upstream, source, _LEADS)
    if file is None:
        return None
    return next((lead for lead in file.people if lead.id == lead_id), None)


async def read_records(
    upstream: Upstream, source: NetworkSource, *, offset: int, limit: int
) -> ResearchRecords | None:
    """`limit` of the research records in the network's result file from `offset` on, as the
    space wrote them, or None when the file cannot be read, is not about the client `source`
    names, or has no records. Raises NetworkReplacedError once a later research drew the file
    again.
    """
    file = await _read(upstream, source, _RECORDS)
    if file is None or not file.records:
        return None
    end = offset + limit
    return ResearchRecords(
        total=len(file.records),
        records=file.records[offset:end],
        next_offset=end if end < len(file.records) else None,
    )


async def _read[T: _File](
    upstream: Upstream, source: NetworkSource, adapter: TypeAdapter[T]
) -> T | None:
    try:
        file = await upstream.call_untyped(content_file(adapter), id=source.content_id)
    except UpstreamError, ValidationError, ValueError:
        # Its message may quote the file, so it is not logged.
        _LOGGER.warning(
            "Could not read a network's result file", extra={"content_id": source.content_id}
        )
        return None
    if file.client is None or file.client.client_id != source.client_id:
        _LOGGER.warning(
            "A network's result file is about another client",
            extra={"content_id": source.content_id},
        )
        return None
    if source.generated_at is not None and file.generated_at != source.generated_at:
        raise NetworkReplacedError
    return file


class NetworkReplacedError(Exception):
    """A later research drew the network's result file again, so it holds another network."""


class _File(BaseModel):
    client: NetworkClient | None = None
    counts: NetworkCounts | None = None
    generated_at: str = ""


class _PeopleFile(_File):
    # Read without their sources, which are more than half the file.
    people: list[LeadRow] = []


class _LeadsFile(_File):
    people: list[Lead] = []


class _RecordsFile(_File):
    # Remy's own format, which its readers check: this server only passes the records on.
    records: list[dict[str, JsonValue]] = []


_FILE = TypeAdapter(_File)
_PEOPLE = TypeAdapter(_PeopleFile)
_LEADS = TypeAdapter(_LeadsFile)
_RECORDS = TypeAdapter(_RecordsFile)


class NetworkPeople(BaseModel):
    """A page of the people the network holds, best first, without their sources."""

    client: NetworkClient | None = Field(description="The person the network runs around.")
    counts: NetworkCounts | None = Field(description="How many people the network holds.")
    generated_at: str = Field(description="When the result was drawn, ISO 8601.")
    total: int = Field(description="How many people the network holds.")
    people: list[LeadRow] = Field(
        description="The people around the client from `offset` on: the ranked leads by rank, "
        "then the people with no rank. get_lead_details gives one of them with their sources."
    )
    next_offset: int | None = Field(
        default=None,
        description="The offset of the people after these; absent when these are the last.",
    )


class ResearchRecords(BaseModel):
    """A page of the research records behind a network."""

    total: int = Field(description="How many records the research holds.")
    records: list[dict[str, JsonValue]] = Field(
        description="The records from `offset` on, as the research wrote them: per strategy its "
        "run and the people it found, then the research on each lead."
    )
    next_offset: int | None = Field(
        default=None,
        description="The offset of the records after these; absent when these are the last.",
    )
