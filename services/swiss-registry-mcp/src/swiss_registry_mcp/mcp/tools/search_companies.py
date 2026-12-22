from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from swiss_registry_mcp import contexts
from swiss_registry_mcp.mcp.dependencies import get_upstream
from swiss_registry_mcp.mcp.inputs.identifiers import OutputLanguage
from swiss_registry_mcp.upstream import Upstream

MAX_LIMIT = 50
# Zefix returns every row up to `offset + limit` (at most 500) and the page is cut from them.
MAX_OFFSET = 499


@tool(
    title="Search Companies",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("canton", "legal_form_ids", "active_only", "language", "offset", "limit")
async def search_companies(
    *,
    name: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=2, max_length=200),
        Field(
            description="The name or part of it, a UID or a CH-ID. `*` is a wildcard, as in "
            "`Example*`. Leave it out to list by `legal_form_ids` alone."
        ),
    ] = None,
    legal_form_ids: Annotated[
        list[int],
        Field(
            description="Only these legal forms, by the ids `list_legal_forms` gives.",
            max_length=20,
        ),
    ] = [],  # noqa: B006 - pydantic copies a default per call
    canton: Annotated[
        contexts.Canton | None,
        Field(description="Only companies in this canton's register, such as ZH or GE."),
    ] = None,
    active_only: Annotated[
        bool, Field(description="Leave out deleted companies. Those in liquidation stay.")
    ] = True,
    language: OutputLanguage = "en",
    offset: Annotated[
        int,
        Field(
            description="How many matches to skip: 0, then `offset + limit`. Zefix serves the "
            "first 500 matches only (`offset + limit <= 500`); past them, narrow by `canton` or "
            "`legal_form_ids`.",
            ge=0,
            le=MAX_OFFSET,
        ),
    ] = 0,
    limit: Annotated[int, Field(description="Companies per page.", ge=1, le=MAX_LIMIT)] = 20,
    upstream: Upstream = Depends(get_upstream),
) -> contexts.CompanyList:
    """Search the Swiss commercial register (Zefix) by name, legal form and canton, one page at a
    time. Each row gives the UID for `get_company_by_uid`.
    """
    try:
        return await contexts.search_companies(
            upstream=upstream,
            name=name,
            legal_form_ids=legal_form_ids,
            canton=canton,
            active_only=active_only,
            language=language,
            offset=offset,
            limit=limit,
        )
    except contexts.SearchCriteriaError as error:
        raise ToolError(str(error)) from error
