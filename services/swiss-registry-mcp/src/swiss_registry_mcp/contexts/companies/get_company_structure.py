import asyncio
import logging

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.companies.lookup import find_firm
from swiss_registry_mcp.contexts.companies.models import Address
from swiss_registry_mcp.contexts.companies.models import address
from swiss_registry_mcp.contexts.companies.models import company_ref
from swiss_registry_mcp.contexts.companies.models import CompanyRef
from swiss_registry_mcp.contexts.sources import Source
from swiss_registry_mcp.contexts.sources import ZEFIX_SOURCE
from swiss_registry_mcp.upstream import Firm
from swiss_registry_mcp.upstream import FirmRef
from swiss_registry_mcp.upstream import Upstream
from swiss_registry_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)
# Per call, so that one structure leaves the shared connections to other callers.
_DETAILS_AT_ONCE = 2


async def get_company_structure(
    *, upstream: Upstream, uid: str, active_only: bool, offset: int, limit: int
) -> CompanyStructure:
    """The head office and one page of its branches, from the head office or any branch."""
    firm, _, _ = await find_firm(upstream=upstream, identifier=uid, field="uid")
    head = firm
    if firm.main_offices:
        head = await upstream.zefix.get_firm(firm.main_offices[0].ehraid)
        if head is None:
            raise UpstreamError(f"Zefix names the head office of {uid} but has no entry for it")
    branches = [
        branch
        for branch in head.branch_offices or []
        if not active_only or company_ref(branch).status != "deleted"
    ]
    page = branches[offset : offset + limit]
    details = await _details(upstream, page)
    return CompanyStructure(
        head_office=_office(head, head),
        branches=[
            _office(detail or branch, detail) for branch, detail in zip(page, details, strict=True)
        ],
        total_branches=len(branches),
        offset=offset,
        has_more=offset + limit < len(branches),
        source=ZEFIX_SOURCE,
    )


async def _details(upstream: Upstream, branches: list[FirmRef]) -> list[Firm | None]:
    """Each branch's own detail, or None for one Zefix cannot give, which then has no address."""
    gate = asyncio.Semaphore(_DETAILS_AT_ONCE)
    results: list[Firm | None] = [None] * len(branches)
    completed = [False] * len(branches)

    async def detail(index: int, ehraid: int) -> None:
        async with gate:
            try:
                results[index] = await upstream.zefix.get_firm(ehraid)
            except UpstreamError as error:
                # The message has the status or the field paths, never the body. The trace would
                # include the chained ValidationError, which quotes the body, names included.
                _LOGGER.warning(
                    "Zefix gave no detail for a branch",
                    extra={"ehraid": ehraid, "reason": str(error)},
                )
                return
            completed[index] = True

    try:
        async with asyncio.timeout(upstream.zefix.deadline), asyncio.TaskGroup() as group:
            for index, branch in enumerate(branches):
                group.create_task(detail(index, branch.ehraid))
    except TimeoutError:
        _LOGGER.warning("Zefix branch details timed out", exc_info=True)
    failed = completed.count(False)
    if failed:
        _LOGGER.warning(
            "Left branches without a detail after Zefix failed or timed out",
            extra={"failed": failed},
        )
    return results


def _office(ref: FirmRef, detail: Firm | None) -> Office:
    summary = company_ref(ref)
    return Office(
        name=summary.name,
        uid=summary.uid,
        legal_seat=summary.legal_seat,
        status=summary.status,
        address=None if detail is None else address(detail.address),
    )


class Office(CompanyRef):
    """A head office or a branch, with its address."""

    address: Address | None = Field(
        description="Null for a deleted office, or when Zefix gave no detail for a branch."
    )


class CompanyStructure(BaseModel):
    head_office: Office
    branches: list[Office] = Field(
        description="One page of the branches, deleted ones only when `active_only` is false."
    )
    total_branches: int = Field(
        description="How many branches the head office lists, counted as `active_only` filters."
    )
    offset: int = Field(description="Where the page starts among the branches.")
    has_more: bool = Field(description="Whether more branches follow. Pass `offset + limit`.")
    source: Source
