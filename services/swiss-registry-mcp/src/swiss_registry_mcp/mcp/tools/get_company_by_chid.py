from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp.dependencies import get_upstream
from swiss_registry_mcp.mcp.inputs.identifiers import ChId
from swiss_registry_mcp.mcp.inputs.identifiers import OutputLanguage
from swiss_registry_mcp.upstream import Upstream


@tool(
    title="Get Company by CH-ID",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("language")
async def get_company_by_chid(
    *, chid: ChId, language: OutputLanguage = "en", upstream: Upstream = Depends(get_upstream)
) -> contexts.CompanyDetail:
    """A Swiss company's register entry by its CH-ID, the cantonal register number. Prefer
    `get_company_by_uid` when the UID is known.
    """
    try:
        return await contexts.get_company(
            upstream=upstream, identifier=chid, field="chid", language=language
        )
    except contexts.CompanyNotFoundError as error:
        raise ToolError(str(error)) from error
