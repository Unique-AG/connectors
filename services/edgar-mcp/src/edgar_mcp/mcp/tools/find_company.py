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
        Field(description="A company or fund name, ticker or CIK, e.g. `Alphabet`, `NVDA`."),
    ],
    upstream: Upstream = Depends(get_upstream),
) -> contexts.FindCompanyResult:
    """Find SEC filers, companies and funds, by name, ticker or CIK, best match first.

    Call it to turn a name into the ticker or CIK every other tool takes, or when a tool says a
    company was not found. This is a lookup, not a source: do not cite its results.
    """
    return await contexts.find_company(upstream=upstream, query=query)
