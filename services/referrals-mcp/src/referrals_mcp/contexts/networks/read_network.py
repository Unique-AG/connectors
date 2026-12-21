from referrals_mcp.contexts.networks.answer import NetworkResult
from referrals_mcp.contexts.networks.answer import prose
from referrals_mcp.contexts.networks.answer import read_answer
from referrals_mcp.contexts.networks.requests import NetworkRequest
from referrals_mcp.contexts.networks.requests import NetworkSource
from referrals_mcp.contexts.networks.requests import ResearchLead
from referrals_mcp.contexts.space_chat import SpaceAnswerError

# How much later than its answer the space may stamp the file a lead's research drew: the space's
# clock and Unique's are not the same one.
_CLOCK_SLACK_SECONDS = 300


def read_network(
    request: NetworkRequest,
    text: str,
    *,
    issued_at: float,
    answered_at: float,
    user_id: str,
    client_key: str,
) -> tuple[NetworkResult, NetworkSource | None]:
    """The network research space's answer `text` to `request`, which `follow_up` has accepted
    at `answered_at`, and the result file of the network it is about, when there is one, issued
    with the request at `issued_at` to read as `user_id` for the OAuth client `client_key`.

    The answer is the space's final message, which holds the best ranked leads without their
    sources, so a caller gets it as it is: the whole network, about 230 KB for 90 people, is
    read from the result file only when asked for, through the network's id. A lead's answer
    names no file, so it keeps the network the request named, whose file the space draws
    again under the same id before it answers: the file then opens while it was drawn by the
    answer, and not once a later research drew it again.
    """
    block = read_answer(text)
    assert block is not None, "follow_up accepts only an answer with a readable block"
    if block.status == "failed":
        # Its reason is the space's own text, which may quote its instructions or its files.
        raise SpaceAnswerError("The research failed in its space. Try again later.")
    asked_for = request.client if isinstance(request.client, str) else None
    if (
        block.client is not None
        and asked_for is not None
        and asked_for.startswith("cw-")
        and block.client.client_id != asked_for
    ):
        raise SpaceAnswerError("The space answered about another client than the one asked for.")
    result = block.files.get("result")
    source = (
        request.network.model_copy(
            update={"generated_at": None, "drawn_by": answered_at + _CLOCK_SLACK_SECONDS}
        )
        if isinstance(request, ResearchLead)
        else NetworkSource(
            content_id=result.content_id,
            client_id=block.client.client_id,
            user_id=user_id,
            client_key=client_key,
            issued_at=issued_at,
            generated_at=block.generated_at or None,
        )
        if result is not None and block.client is not None
        else None
    )
    network = NetworkResult(
        # Only `failed` is left out of the status the caller sees, and it raised above.
        status=block.status,
        narrative=block.narrative or prose(text),
        candidates=block.candidates,
        client=block.client,
        counts=block.counts,
        generated_at=block.generated_at,
        leads=[] if block.lead is not None else block.people,
        people_left_out=block.people_left_out,
        lead=block.lead,
        research=block.research,
        network_id=None,
    )
    return network, source
