import re
from typing import Literal

from swiss_registry_mcp.contexts.companies.models import CompanyNotFoundError
from swiss_registry_mcp.upstream import Firm
from swiss_registry_mcp.upstream import FirmRef
from swiss_registry_mcp.upstream import SearchQuery
from swiss_registry_mcp.upstream import Upstream

type Identifier = Literal["uid", "chid"]

_LABELS: dict[Identifier, str] = {"uid": "UID", "chid": "CH-ID"}
# A UID names one company, but a company with several seats has a row for each.
_ROWS = 5


async def find_firm(
    *, upstream: Upstream, identifier: str, field: Identifier
) -> tuple[Firm, list[FirmRef], bool]:
    """The detail of the first firm whose `field` is the validated `identifier`, the search rows
    of its other seats, and whether Zefix listed them all.
    """
    matches, complete = await find_firm_rows(upstream=upstream, identifier=identifier, field=field)
    firm = await upstream.zefix.get_firm(matches[0].ehraid) if matches else None
    if firm is None:
        raise CompanyNotFoundError(
            f"No company in Zefix has the {_LABELS[field]} {identifier}. "
            "Try search_companies by name."
        )
    if not firm.chid:
        # A detail can omit the CH-ID its search row gives.
        row = matches[0]
        firm = firm.model_copy(update={"chid": row.chid, "chid_formatted": row.chid_formatted})
    # The other seats share the UID but not the CH-ID.
    uid = firm.uid_formatted or firm.uid
    if field == "chid" and uid and not firm.further_main_offices:
        matches, complete = await find_firm_rows(upstream=upstream, identifier=uid, field="uid")
    return firm, [row for row in matches if row.ehraid != firm.ehraid], complete


async def find_firm_row(
    *, upstream: Upstream, identifier: str, field: Identifier
) -> FirmRef | None:
    """The search row of the firm whose `field` is `identifier`, from one request, or None."""
    rows, _ = await find_firm_rows(upstream=upstream, identifier=identifier, field=field)
    return rows[0] if rows else None


async def find_firm_rows(
    *, upstream: Upstream, identifier: str, field: Identifier
) -> tuple[list[FirmRef], bool]:
    """The search rows of the firms whose `field` is `identifier`, from one request, and
    whether Zefix listed all of them.
    """
    page = await upstream.zefix.search_firms(
        SearchQuery(
            name=identifier,
            active_only=False,
            language_key="en",
            max_entries=_ROWS,
            legal_forms=None,
            registry_offices=None,
        )
    )
    wanted = _bare(identifier)
    rows = [row for row in page.firms if _bare(_value(row, field)) == wanted]
    return rows, not page.has_more_results


def _value(row: FirmRef, field: Identifier) -> str:
    return (row.uid if field == "uid" else row.chid) or ""


def _bare(identifier: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", identifier.upper())
