import logging

from pydantic import TypeAdapter
from pydantic import ValidationError

from referrals_mcp.contexts.networks.answer import NetworkResult
from referrals_mcp.contexts.networks.answer import prose
from referrals_mcp.contexts.networks.answer import read_answer
from referrals_mcp.contexts.networks.answer import SpaceNetworkAnswer
from referrals_mcp.contexts.space_chat import SpaceAnswerError
from referrals_mcp.upstream import content_file
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
_RESULT_FILE = TypeAdapter(SpaceNetworkAnswer)


async def read_network(upstream: Upstream, *, text: str, chat_id: str) -> NetworkResult:
    """The network research space's answer `text`, which `follow_up` has accepted.

    A finished network is in a result file the space keeps, since its answer only counts it: the
    file is read for the leads and the narrative. When it cannot be, the answer's own text stands
    in for the narrative and `leads_missing` says so. `chat_id` only goes on log lines.
    """
    block = read_answer(text)
    assert block is not None, "follow_up accepts only an answer with a readable block"
    if block.status == "failed":
        raise SpaceAnswerError(f"The research failed: {block.why or 'the space gave no reason'}")
    result = block.files.get("result")
    full = None
    if block.lead is None and result is not None:
        full = await _result_file(upstream, result.content_id, chat_id=chat_id)
    shown = full or block
    return NetworkResult(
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
    )


async def _result_file(
    upstream: Upstream, content_id: str, *, chat_id: str
) -> SpaceNetworkAnswer | None:
    try:
        return await upstream.call_untyped(content_file(_RESULT_FILE), id=content_id)
    except UpstreamError, ValidationError, ValueError:
        # Its message may quote the file, so only the error's class is logged.
        _LOGGER.warning("Could not read a network's result file", extra={"chat_id": chat_id})
        return None
