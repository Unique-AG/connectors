from typing import Literal

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.companies.models import company_summary
from swiss_registry_mcp.contexts.companies.models import CompanySummary
from swiss_registry_mcp.contexts.legal_forms import legal_form_names
from swiss_registry_mcp.contexts.sources import Source
from swiss_registry_mcp.contexts.sources import ZEFIX_SOURCE
from swiss_registry_mcp.upstream import Language
from swiss_registry_mcp.upstream import SearchQuery
from swiss_registry_mcp.upstream import Upstream

type Canton = Literal[
    "AG", "AI", "AR", "BE", "BL", "BS", "FR", "GE", "GL", "GR", "JU", "LU", "NE",
    "NW", "OW", "SG", "SH", "SO", "SZ", "TG", "TI", "UR", "VD", "VS", "ZG", "ZH",
]  # fmt: skip

# Zefix's `GET /registerOffice`. Search filters by office, and Valais keeps three.
_REGISTER_OFFICES: dict[Canton, list[int]] = {
    "AG": [400], "AI": [310], "AR": [300], "BE": [36], "BL": [280], "BS": [270], "FR": [217],
    "GE": [660], "GL": [160], "GR": [350], "JU": [670], "LU": [100], "NE": [645], "NW": [150],
    "OW": [140], "SG": [320], "SH": [290], "SO": [241], "SZ": [130], "TG": [440], "TI": [501],
    "UR": [120], "VD": [550], "VS": [600, 621, 626], "ZG": [170], "ZH": [20],
}  # fmt: skip


_MAX_RESULTS = 500


class SearchCriteriaError(Exception):
    """The search names neither a company nor a legal form, or asks past Zefix's ceiling."""


async def search_companies(
    *,
    upstream: Upstream,
    name: str | None,
    legal_form_ids: list[int],
    canton: Canton | None,
    active_only: bool,
    language: Language,
    offset: int,
    limit: int,
) -> CompanyList:
    if name is None and not legal_form_ids:
        raise SearchCriteriaError("Give a name, a legal form, or both.")
    if offset + limit > _MAX_RESULTS:
        raise SearchCriteriaError(
            f"offset + limit must be at most {_MAX_RESULTS}; narrow by canton or legal_form_ids."
        )
    # Zefix ignores an offset, so the page is cut from the first `offset + limit` rows.
    page = await upstream.zefix.search_firms(
        SearchQuery(
            name=name,
            active_only=active_only,
            language_key=language,
            max_entries=offset + limit,
            legal_forms=legal_form_ids or None,
            registry_offices=None if canton is None else _REGISTER_OFFICES[canton],
        )
    )
    more_exist = page.has_more_results or len(page.firms) > offset + limit
    has_more = more_exist and offset + limit < _MAX_RESULTS
    names = await legal_form_names(upstream=upstream, language=language)
    return CompanyList(
        companies=[company_summary(firm, names) for firm in page.firms[offset : offset + limit]],
        offset=offset,
        has_more=has_more,
        total=None if more_exist else len(page.firms),
        source=ZEFIX_SOURCE,
    )


class CompanyList(BaseModel):
    companies: list[CompanySummary] = Field(description="One page, in Zefix's order.")
    offset: int = Field(description="Where the page starts among every match.")
    has_more: bool = Field(description="Whether more match. Pass `offset + limit` to read on.")
    total: int | None = Field(
        description="How many match. Null while `has_more`: Zefix does not count them."
    )
    source: Source
