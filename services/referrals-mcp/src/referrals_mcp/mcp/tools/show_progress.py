from pathlib import Path
from typing import Annotated

from fastmcp.apps import app_config_to_meta_dict
from fastmcp.apps import AppConfig
from fastmcp.dependencies import Depends
from fastmcp.resources import resource
from fastmcp.tools import tool
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import JsonValue

from referrals_mcp.mcp.dependencies import get_board
from referrals_mcp.mcp.progress import PROGRESS_APP_URI
from referrals_mcp.mcp.progress import ProgressBoard
from referrals_mcp.mcp.progress import ProgressView
from referrals_mcp.mcp.progress import ResearchTool

_APP_PATH = Path(__file__).parents[1] / "apps" / "progress.html"


@tool(
    title="Show a Research's Progress",
    annotations=ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
    output_schema=ProgressView.model_json_schema(),
    # The model calls it once to open the view; the view then calls it to follow the job.
    meta={"ui": app_config_to_meta_dict(AppConfig(resource_uri=PROGRESS_APP_URI))},
)
async def show_progress(
    *,
    tool: Annotated[
        ResearchTool,
        Field(description="The research tool you called, e.g. `research_network`."),
    ],
    arguments: Annotated[
        dict[str, JsonValue],
        Field(description="The arguments you called it with, exactly as you passed them."),
    ],
    board: ProgressBoard = Depends(get_board),
) -> ToolResult:
    """Show the user the progress of a research that runs as a background task: a view with
    its steps and the time it has run, which updates by itself until the research ends.

    Call it once, as soon as a research tool (research_network, get_network, research_lead or
    research_person) comes back as a background task, before its result, with that tool's name
    and the same arguments. Then end your turn: the task's result comes by itself when the
    research ends. Never call it after the result. A research that returned a job_id needs no
    call: keep calling get_job until its status is `done`.
    """
    view = board.read(tool, arguments)
    return ToolResult(
        content="The progress is shown to the user and updates by itself. Do not call this "
        "again; the research's result comes when its task ends. If the research returned a "
        "job_id instead, keep calling get_job until its status is `done`.",
        structured_content=view.model_dump(mode="json"),
    )


@resource(
    PROGRESS_APP_URI,
    name="Research progress",
    mime_type="text/html;profile=mcp-app",
    meta={"ui": app_config_to_meta_dict(AppConfig(prefers_border=True))},
)
def progress_app() -> str:
    return _APP_PATH.read_text()
