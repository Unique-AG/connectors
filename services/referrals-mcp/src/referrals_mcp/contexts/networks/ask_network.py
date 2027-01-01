from referrals_mcp.contexts.networks.requests import build_request
from referrals_mcp.contexts.networks.requests import network_fields
from referrals_mcp.contexts.networks.requests import NetworkRequest
from referrals_mcp.contexts.networks.settings import NetworkSettings
from referrals_mcp.contexts.space_chat import Question


def ask_network(settings: NetworkSettings, request: NetworkRequest) -> Question:
    """`request` as the network research space is asked it."""
    return Question(
        space_id=settings.space_id,
        title="Referral research",
        text=build_request(settings.prompt, network_fields(request)),
        max_run_seconds=settings.max_run_seconds,
    )
