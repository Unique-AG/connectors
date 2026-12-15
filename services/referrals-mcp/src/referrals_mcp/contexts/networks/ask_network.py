import logging

from pydantic import TypeAdapter
from pydantic import ValidationError

from referrals_mcp.contexts.networks.answer import NetworkResult
from referrals_mcp.contexts.networks.answer import prose
from referrals_mcp.contexts.networks.answer import read_answer
from referrals_mcp.contexts.networks.answer import SpaceNetworkAnswer
from referrals_mcp.contexts.networks.requests import build_request
from referrals_mcp.contexts.networks.requests import NetworkRequest
from referrals_mcp.contexts.networks.settings import NetworkSettings
from referrals_mcp.contexts.space_chat import ask_space
from referrals_mcp.contexts.space_chat import SpaceAnswerError
from referrals_mcp.upstream import content_file
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
# The chat is visible to the run user until it is deleted, so its title never names the subject.
_CHAT_TITLE = "Referral research"
# A long run sometimes ends on a step rather than on its answer.
_FOLLOW_UPS = 2
_FOLLOW_UP = (
    "Continue the request where you stopped, and end with the answer the skill describes, its "
    "JSON block last."
)
_RESULT_FILE = TypeAdapter(SpaceNetworkAnswer)


async def ask_network(
    *,
    upstream: Upstream,
    settings: NetworkSettings,
    request: NetworkRequest,
    poll_interval_seconds: float,
    job_id: str,
) -> NetworkResult:
    """Sends `request` to the network research space and returns its answer.

    A finished network is in a result file the space keeps, since its answer only counts it: the
    file is read for the leads and the narrative, and when it cannot be, the answer's own text
    stands in for the narrative.
    """
    answer = await ask_space(
        upstream=upstream,
        space_id=settings.space_id,
        title=_CHAT_TITLE,
        text=build_request(settings.prompt, request),
        follow_up=_follow_up,
        follow_ups=_FOLLOW_UPS,
        poll_interval_seconds=poll_interval_seconds,
        max_run_seconds=settings.max_run_seconds,
        job_id=job_id,
    )
    block = read_answer(answer.text)
    assert block is not None, "ask_space returns only an answer _follow_up accepted"
    if block.status == "failed":
        raise SpaceAnswerError(f"The research failed: {block.why or 'the space gave no reason'}")
    full = await _result_file(upstream, block, job_id=job_id) or block
    return NetworkResult(
        # Only `failed` is left out of the status the caller sees, and it raised above.
        status=block.status,
        narrative=full.narrative or prose(answer.text),
        candidates=block.candidates,
        client=full.client or block.client,
        counts=full.counts or block.counts,
        generated_at=full.generated_at or block.generated_at,
        leads=[block.lead] if block.lead is not None else full.people,
        research=block.research,
    )


def _follow_up(text: str) -> str | None:
    return None if read_answer(text) is not None else _FOLLOW_UP


async def _result_file(
    upstream: Upstream, block: SpaceNetworkAnswer, *, job_id: str
) -> SpaceNetworkAnswer | None:
    result = block.files.get("result")
    if block.lead is not None or result is None:
        return None
    try:
        return await upstream.call_untyped(content_file(_RESULT_FILE), id=result.content_id)
    except UpstreamError, ValidationError, ValueError:
        # Its message may quote the file, so only the error's class is logged.
        _LOGGER.warning("Could not read a network's result file", extra={"job_id": job_id})
        return None
