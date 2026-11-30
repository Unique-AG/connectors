from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.upstream import Upstream


@tool(
    title="Find Company",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
async def find_company(
    *,
    query: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
        Field(
            description="A company, fund or other filer's name, ticker or CIK, e.g. `Alphabet`, "
            "`NVDA`, `Bridgewater Associates`."
        ),
    ],
    upstream: Upstream = Depends(get_upstream),
) -> contexts.FindCompanyResult:
    """Find companies, funds and managers by name, ticker or CIK, for the CIK; do not cite it."""
    return await contexts.find_company(upstream=upstream, query=query)
