from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field

from architecture_demo_mcp import contexts
from architecture_demo_mcp.mcp.dependencies import get_upstream
from architecture_demo_mcp.mcp.inputs.ticker import Ticker
from architecture_demo_mcp.upstream import Upstream


@tool(
    title="Get Fundamentals Meta",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("tickers")
async def get_fundamentals_meta(
    *,
    tickers: Annotated[
        list[Ticker] | None,
        Field(
            description="The tickers to describe. Leave it out for every company Tiingo has "
            "fundamentals for."
        ),
    ] = None,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.Companies:
    """Get the company behind each ticker as Tiingo's fundamentals describe it: its name, sector,
    industry and SIC classification, reporting currency and domicile, whether it is still listed
    or an ADR, and when Tiingo last updated its fundamentals.

    For the fundamentals themselves, call `get_fundamentals_daily` or
    `get_fundamentals_statements`.
    """
    return await contexts.get_fundamentals_meta(upstream=upstream, tickers=tickers or [])
