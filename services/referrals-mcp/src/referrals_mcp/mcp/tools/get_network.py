from fastmcp.apps import app_config_to_meta_dict
from fastmcp.apps import AppConfig
from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_types import ToolAnnotations

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.person import client_of
from referrals_mcp.mcp.inputs.person import Person
from referrals_mcp.mcp.jobs import start_job
from referrals_mcp.mcp.progress import PROGRESS_APP_URI


@tool(
    title="Get a Person's Network",
    # With no result on file, the space runs the research and keeps it, as research_network does.
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
    ),
    task=TaskConfig(mode="optional"),
    # The progress view opens with the call and shows the job's progress until it ends.
    meta={"ui": app_config_to_meta_dict(AppConfig(resource_uri=PROGRESS_APP_URI))},
)
async def get_network(
    *,
    person: Person,
    jobs: contexts.Jobs = Depends(get_jobs),
    ctx: Context = CurrentContext(),
) -> contexts.JobStatus:
    """Get the network research already on file for a person: the ranked referral leads around
    them. Quicker than research_network when the research has run before; when it has not, it
    runs the research with the defaults.

    Use it when the user asks to see a network or its leads again, e.g. "Show me Jane Smith's
    network" or "Which leads did we find around Jane Smith?", and before research_lead when you
    have no client id from this conversation. Name the person by the client id an earlier result
    gave (`{"type": "id", ...}`), or by name and place (`{"type": "name", ...}`). As soon as it
    comes back as a background task, before its result, call show_progress with `get_network`
    and the same arguments; never after the result. Otherwise, while status is `running`, call
    get_job with the job_id until status is `done`.
    """
    request = contexts.GetNetwork(client=client_of(person))
    return await start_job(jobs, request, ctx)
