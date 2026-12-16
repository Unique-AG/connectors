from pathlib import Path
from typing import Annotated

from fastmcp.apps import app_config_to_meta_dict
from fastmcp.apps import AppConfig
from fastmcp.apps.config import UI_EXTENSION_ID
from fastmcp.dependencies import CurrentContext
from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.resources import resource
from fastmcp.server.context import Context
from fastmcp.tools import tool
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from referrals_mcp import contexts
from referrals_mcp.mcp.dependencies import get_jobs

APP_URI = "ui://referrals/network.html"
_APP_PATH = Path(__file__).parents[1] / "apps" / "network.html"


@tool(
    title="Show a Network as a Map",
    annotations=ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
    output_schema=contexts.NetworkMap.model_json_schema(),
    meta={"ui": app_config_to_meta_dict(AppConfig(resource_uri=APP_URI))},
)
async def show_network(
    *,
    map_id: Annotated[
        str,
        Field(
            pattern=r"^[A-Za-z0-9_-]+={0,2}$",
            max_length=4096,
            description="The map_id of a network result research_network, get_network or "
            "get_job returned.",
        ),
    ],
    jobs: contexts.Jobs = Depends(get_jobs),
    ctx: Context = CurrentContext(),
) -> ToolResult:
    """Show the user a researched network as a map: the client in the centre, the leads on
    rings by band and in slices by kind of tie, next to the ranked list. The user can pick a lead
    on it and ask for more on them.

    Call it once a network result has a map_id, and whenever the user asks to see the network,
    map it, draw it or picture it. It is the only way to show a network: never draw one yourself,
    in an artifact, a diagram, code or any other way. The map is for the user; you already have
    the leads from that result, so do not list them again because of this call.
    """
    try:
        network_map = await jobs.network_map(map_id)
    except (contexts.JobFailedError, contexts.UnknownJobError) as error:
        raise ToolError(str(error)) from None
    return ToolResult(
        # A client may show MCP Apps without declaring them, as Claude does, so only a
        # declaration is taken as a sign that the user sees the map.
        content=(
            "The map of the network is shown to the user. Do not draw it yourself."
            if ctx.client_supports_extension(UI_EXTENSION_ID)
            else "The map is shown to the user if this client displays MCP Apps. Do not draw the "
            "network yourself; if the user says they see no map, give them the leads as a list."
        ),
        structured_content=network_map.model_dump(mode="json"),
    )


@resource(
    APP_URI,
    name="Network map",
    mime_type="text/html;profile=mcp-app",
    meta={"ui": app_config_to_meta_dict(AppConfig(prefers_border=True))},
)
def network_app() -> str:
    return _APP_PATH.read_text()
