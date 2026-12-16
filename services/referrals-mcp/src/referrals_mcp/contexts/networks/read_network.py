import logging
from typing import ClassVar

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import TypeAdapter
from pydantic import ValidationError

from referrals_mcp.contexts.networks.answer import NetworkResult
from referrals_mcp.contexts.networks.answer import prose
from referrals_mcp.contexts.networks.answer import read_answer
from referrals_mcp.contexts.networks.answer import SpaceNetworkAnswer
from referrals_mcp.contexts.networks.requests import NetworkRequest
from referrals_mcp.contexts.space_chat import SpaceAnswerError
from referrals_mcp.upstream import content_file
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
_RESULT_FILE = TypeAdapter(SpaceNetworkAnswer)


async def read_network(
    upstream: Upstream, request: NetworkRequest, text: str
) -> tuple[NetworkResult, NetworkMapSource | None]:
    """The network research space's answer `text` to `request`, which `follow_up` has accepted,
    and the source of its map when it has one.

    A finished network is in a result file the space keeps, since its answer only counts it: the
    file is read for the leads and the narrative, and the map is drawn from it, once the file
    names the client the answer names. When it cannot be read, or is about another client, the
    answer's own text stands in for the narrative, `leads_missing` says so, and there is no map.
    """
    block = read_answer(text)
    assert block is not None, "follow_up accepts only an answer with a readable block"
    if block.status == "failed":
        raise SpaceAnswerError(f"The research failed: {block.why or 'the space gave no reason'}")
    asked_for = request.client if isinstance(request.client, str) else None
    if (
        block.client is not None
        and asked_for is not None
        and asked_for.startswith("cw-")
        and block.client.client_id != asked_for
    ):
        raise SpaceAnswerError("The space answered about another client than the one asked for.")
    result = block.files.get("result")
    full = None
    if block.lead is None and result is not None and block.client is not None:
        full = await result_file(upstream, result.content_id, block.client.client_id)
    shown = full or block
    network = NetworkResult(
        # Only `failed` is left out of the status the caller sees, and it raised above.
        status=block.status,
        narrative=shown.narrative or prose(text),
        candidates=block.candidates,
        client=shown.client or block.client,
        counts=shown.counts or block.counts,
        generated_at=shown.generated_at or block.generated_at,
        leads=[block.lead] if block.lead is not None else shown.people,
        leads_missing=result is not None and block.lead is None and full is None,
        research=block.research,
        map_id=None,
    )
    source = (
        NetworkMapSource(content_id=result.content_id, client_id=full.client.client_id)
        if result is not None and full is not None and full.client is not None and full.people
        else None
    )
    return network, source


async def result_file(
    upstream: Upstream, content_id: str, client_id: str
) -> SpaceNetworkAnswer | None:
    """The result file a finished network keeps, or None when it cannot be read or is not about
    `client_id`: the space names the file, and the run user may read files of other clients.
    """
    try:
        file = await upstream.call_untyped(content_file(_RESULT_FILE), id=content_id)
    except UpstreamError, ValidationError, ValueError:
        # Its message may quote the file, so it is not logged.
        _LOGGER.warning("Could not read a network's result file", extra={"content_id": content_id})
        return None
    if file.client is None or file.client.client_id != client_id:
        _LOGGER.warning(
            "A network's result file is about another client", extra={"content_id": content_id}
        )
        return None
    return file


class NetworkMapSource(BaseModel):
    """What a map id seals: the result file the network's map is drawn from, and the client it
    must be about.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    content_id: str
    client_id: str
