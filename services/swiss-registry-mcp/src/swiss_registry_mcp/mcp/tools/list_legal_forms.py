from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp.dependencies import get_upstream
from swiss_registry_mcp.mcp.inputs.identifiers import OutputLanguage
from swiss_registry_mcp.upstream import Upstream


@tool(
    title="List Legal Forms",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("language")
async def list_legal_forms(
    *, language: OutputLanguage = "en", upstream: Upstream = Depends(get_upstream)
) -> contexts.LegalFormList:
    """Every Swiss legal form (AG, GmbH, foundation and so on) with the id `search_companies`
    filters by.
    """
    return await contexts.list_legal_forms(upstream=upstream, language=language)
