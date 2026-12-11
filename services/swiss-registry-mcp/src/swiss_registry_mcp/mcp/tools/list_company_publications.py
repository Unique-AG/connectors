from datetime import date
from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp.dependencies import get_upstream
from swiss_registry_mcp.mcp.inputs.identifiers import Uid
from swiss_registry_mcp.upstream import Language
from swiss_registry_mcp.upstream import Upstream

MAX_PAGE_SIZE = 25
# SHAB refuses to page past its first 10,000 rows, and answers page 0 to a page far beyond.
_SHAB_ROWS = 10_000
MAX_PAGE = _SHAB_ROWS // MAX_PAGE_SIZE - 1


@tool(
    title="List Company Publications",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("date_from", "date_to", "sub_rubric", "page", "page_size")
async def list_company_publications(
    *,
    uid: Uid,
    date_from: Annotated[
        date | None, Field(description="Only notices published on or after this day.")
    ] = None,
    date_to: Annotated[
        date | None, Field(description="Only notices published on or before this day.")
    ] = None,
    sub_rubric: Annotated[
        str | None,
        Field(
            description="Only this kind of notice, such as HR01 (new entry), HR02 (change) or "
            "HR03 (deletion).",
            pattern=r"^[A-Z]{2}[0-9]{2}$",
        ),
    ] = None,
    page: Annotated[
        int,
        Field(
            description="The page to return, from 0. SHAB serves the first 10,000 notices only "
            f"(page at most {MAX_PAGE}).",
            ge=0,
            le=MAX_PAGE,
        ),
    ] = 0,
    page_size: Annotated[int, Field(description="Notices per page.", ge=1, le=MAX_PAGE_SIZE)] = 10,
    language: Annotated[Language, Field(description="The language of the titles.")] = "en",
    upstream: Upstream = Depends(get_upstream),
) -> contexts.PublicationList:
    """List a company's notices in the Swiss Official Gazette of Commerce (SHAB/SOGC), newest
    first, one page at a time: date, number, kind and title, without the text.

    Call `get_company_publication` with a row's `publication_id` to read a notice. A change in
    the commercial register (HR02) is always titled "Change <name>, <seat>": what changed, such
    as the board or the capital, is only in the notice's text.
    """
    return await contexts.list_company_publications(
        upstream=upstream,
        uid=uid,
        date_from=date_from,
        date_to=date_to,
        sub_rubric=sub_rubric,
        page=page,
        page_size=page_size,
        language=language,
    )
