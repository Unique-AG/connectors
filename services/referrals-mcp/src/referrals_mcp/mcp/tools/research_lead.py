from typing import Annotated

from fastmcp.apps import app_config_to_meta_dict
from fastmcp.apps import AppConfig
from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.utilities.tasks import TaskConfig
from mcp_types import ToolAnnotations
from pydantic import Field

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_jobs
from referrals_mcp.mcp.inputs.person import LongLine
from referrals_mcp.mcp.inputs.person import OneLine
from referrals_mcp.mcp.jobs import start_job
from referrals_mcp.mcp.progress import PROGRESS_APP_URI


@tool(
    title="Research a Lead Further",
    # The space adds the research to the lead's row on file.
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
    ),
    task=TaskConfig(mode="optional"),
    # The progress view opens with the call and shows the job's progress until it ends.
    meta={"ui": app_config_to_meta_dict(AppConfig(resource_uri=PROGRESS_APP_URI))},
)
async def research_lead(
    *,
    client_id: Annotated[
        str,
        Field(
            pattern=r"^cw-[a-z0-9]{6}$",
            description="The `cw-…` id of the client whose network holds the lead.",
        ),
    ],
    lead: Annotated[
        OneLine,
        Field(description="The lead's `cn-…` id from the network result, or their name."),
    ],
    focus: Annotated[
        LongLine | None,
        Field(description="What to look into, e.g. `the sale of their company`. Optional."),
    ] = None,
    jobs: contexts.Jobs = Depends(get_jobs),
    ctx: Context = CurrentContext(),
) -> contexts.JobStatus:
    """Research one lead of a network further: who they are, their wealth, the tie to the client
    and the checks, each answer with its sources.

    Use it, not a web search, when the user asks for more on one person of a network, e.g.
    "Tell me more about Ben Example" or "Look into Ben Example's company sale": the client_id
    and the lead's id come from the network result, the name the user gave will do for lead, and
    what they want looked into goes in focus. Without a network result in this conversation, call
    get_network first. As soon as it comes back as a background task, before its result, call
    show_progress with `research_lead` and the same arguments; never after the result.
    Otherwise, while status is `running`, call get_job with the job_id until status is `done`.
    """
    request = contexts.ResearchLead(client=client_id, lead=lead, focus=focus)
    return await start_job(jobs, request, ctx)
