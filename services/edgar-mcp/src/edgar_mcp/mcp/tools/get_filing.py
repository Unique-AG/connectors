from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp_observability import trace_arguments
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import StringConstraints

from edgar_mcp import contexts
from edgar_mcp.mcp.dependencies import get_persistence
from edgar_mcp.mcp.dependencies import get_upstream
from edgar_mcp.mcp.inputs.company import Company
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import Upstream

_ERRORS = (
    contexts.CompanyNotFoundError,
    contexts.FilingNotFoundError,
    contexts.DocumentNotFoundError,
    contexts.NotReadableError,
    contexts.InvalidCursorError,
)


@tool(
    title="Get Filing",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
@trace_arguments("accession", "section", "document")
async def get_filing(
    *,
    company: Annotated[
        Company,
        Field(
            description="The filer's ticker or CIK. Needed to locate the filing: an accession "
            "number's prefix is often the filing agent, not the company."
        ),
    ],
    accession: Annotated[
        str,
        Field(
            pattern=r"^\d{10}-\d{2}-\d{6}$",
            description="The filing's accession number, e.g. `0000320193-26-000026`, from "
            "list_filings.",
        ),
    ],
    section: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=20),
        Field(
            description="An Item to read: `1A` (risk factors) or `7` (MD&A) in a 10-K, `2` "
            "(MD&A) or `1A` in a 10-Q, `2.02` in an 8-K. Leave it out to list the sections."
        ),
    ] = None,
    document: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
        Field(
            description="A file from `documents` to read whole, such as an exhibit: the press "
            "release (EX-99.1), a contract (EX-10.x), the subsidiaries (EX-21)."
        ),
    ] = None,
    find: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=2, max_length=200),
        Field(
            description="A word or phrase to locate, in the main document or in `document`. "
            "Returns where it occurs, with a cursor to each page."
        ),
    ] = None,
    cursor: Annotated[
        str | None,
        Field(description="A `next_cursor` or a match's `cursor`, unchanged.", max_length=500),
    ] = None,
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
) -> contexts.GetFilingResult:
    """Read an SEC filing one part at a time: 10-K and 10-Q Items such as risk factors and MD&A,
    8-K Items such as 2.02, any exhibit such as a press release or a contract, and where a phrase
    occurs.

    Without a section or document it lists what the filing contains. Pages hold 20,000
    characters; follow `next_cursor` only while the question needs more. Cite a page by its title
    and url.
    """
    try:
        return await contexts.get_filing(
            upstream=upstream,
            persistence=persistence,
            company=company,
            accession=accession,
            section=section,
            document=document,
            find=find,
            cursor=cursor,
        )
    except _ERRORS as error:
        raise ToolError(str(error)) from error
