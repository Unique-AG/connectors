from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_types import ToolAnnotations

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.person import client_of
from referrals_mcp.mcp.inputs.person import ClientId
from referrals_mcp.mcp.inputs.person import FirstName
from referrals_mcp.mcp.inputs.person import LastName
from referrals_mcp.mcp.inputs.person import Location
from referrals_mcp.mcp.jobs import start_job


@tool(
    title="Get a Person's Network",
    # With no result on file, the space runs the research and keeps it, as research_network does.
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
    ),
    task=TaskConfig(mode="optional"),
)
async def get_network(
    *,
    client_id: ClientId | None = None,
    first_name: FirstName | None = None,
    last_name: LastName | None = None,
    location: Location | None = None,
    jobs: contexts.Jobs = Depends(get_jobs),
    ctx: Context = CurrentContext(),
) -> contexts.JobStatus:
    """Get the network research already on file for a person: the ranked referral leads around
    them. Quicker than research_network when the research has run before; when it has not, it
    runs the research with the defaults.

    Name the person by client_id, as an earlier result gave it, or by first_name, last_name and
    location. While status is `running`, call get_job with the job_id until status is `done`.
    """
    request = contexts.GetNetwork(
        client=client_of(
            client_id=client_id, first_name=first_name, last_name=last_name, location=location
        )
    )
    return await start_job(jobs, request, ctx)
