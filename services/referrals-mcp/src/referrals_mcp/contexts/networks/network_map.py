from pydantic import BaseModel
from pydantic import Field

from referrals_mcp.contexts.networks.answer import Lead
from referrals_mcp.contexts.networks.answer import NetworkClient
from referrals_mcp.contexts.networks.answer import NetworkCounts
from referrals_mcp.contexts.networks.read_network import NetworkMapSource
from referrals_mcp.contexts.networks.read_network import result_file
from referrals_mcp.upstream import Upstream


async def read_network_map(upstream: Upstream, source: NetworkMapSource) -> NetworkMap | None:
    """The network in `source`'s result file, for the map, or None when it cannot be read."""
    answer = await result_file(upstream, source.content_id, source.client_id)
    if answer is None:
        return None
    return NetworkMap(
        client=answer.client,
        counts=answer.counts,
        generated_at=answer.generated_at,
        leads=answer.people,
    )


class NetworkMap(BaseModel):
    """A network as the map shows it: the client in the centre and the leads around them."""

    client: NetworkClient | None = Field(description="The person the network runs around.")
    counts: NetworkCounts | None = Field(description="How many people the network holds.")
    generated_at: str = Field(description="When the result was drawn, ISO 8601.")
    leads: list[Lead] = Field(description="The ranked leads by rank, then everybody else.")
