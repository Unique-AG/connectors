from typing import Annotated

from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_types import ToolAnnotations
from pydantic import Field

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.person import client_of
from referrals_mcp.mcp.inputs.person import ClientId
from referrals_mcp.mcp.inputs.person import FirstName
from referrals_mcp.mcp.inputs.person import LastName
from referrals_mcp.mcp.inputs.person import Location
from referrals_mcp.mcp.inputs.person import OneLine
from referrals_mcp.mcp.jobs import start_job


@tool(
    title="Research a Person's Network",
    # The space keeps the result, which get_network and research_lead read later.
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
    ),
    task=TaskConfig(mode="optional"),
)
async def research_network(
    *,
    client_id: ClientId | None = None,
    first_name: FirstName | None = None,
    last_name: LastName | None = None,
    location: Location | None = None,
    coverage: Annotated[
        tuple[OneLine, ...],
        Field(
            max_length=20,
            description='The countries a lead must live in, e.g. `["Switzerland"]`. Leave it '
            "empty to keep every country.",
        ),
    ] = (),
    leads: Annotated[
        int | None,
        Field(ge=1, le=100, description="How many leads to research. 30 when left out."),
    ] = None,
    minutes: Annotated[
        int | None,
        Field(ge=1, le=180, description="How long the research may run. 120 when left out."),
    ] = None,
    jobs: contexts.Jobs = Depends(get_jobs),
    ctx: Context = CurrentContext(),
) -> contexts.JobStatus:
    """Find out who a person is, then research the people around them as referral leads, ranked
    by wealth, warmth and propensity, each checked for domicile, PEP, adverse news, family
    office and banking.

    Use it when the user asks who a person knows, for their network, or for referral leads
    around them. Name the person by first_name, last_name and location, or by client_id once
    an earlier result gave one. When the name fits several people the result's status is
    `needs_choice`: ask the user which candidate they mean and call again with client_id set to
    that candidate's id.

    The research runs for up to `minutes`, two hours by default. When the client supports MCP
    tasks it runs this tool as a background task and returns the result. Otherwise, while
    status is `running`, call get_job with the job_id straight away, and keep calling until
    status is `done`, without asking the user whether to go on.
    """
    request = contexts.ResearchNetwork(
        client=client_of(
            client_id=client_id, first_name=first_name, last_name=last_name, location=location
        ),
        coverage=coverage,
        leads=leads,
        minutes=minutes,
    )
    return await start_job(jobs, request, ctx)
