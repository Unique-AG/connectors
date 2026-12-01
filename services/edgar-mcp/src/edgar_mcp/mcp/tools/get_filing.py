from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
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
    contexts.PhraseNotSearchableError,
)


@tool(
    title="Get Filing",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True),
)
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
            "(MD&A) or `1A` in a 10-Q, `2.02` in an 8-K; or a note to the financial statements, "
            "such as `note:3`. Leave it out to list the sections."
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
    """Read an SEC filing by Item, note, exhibit or phrase, page by page; cite a page by title."""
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
        raise ToolError(str(error)) from None
