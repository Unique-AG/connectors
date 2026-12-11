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
) -> tuple[Firm, list[FirmRef]]:
    """The detail of the first firm whose `field` (uid or chid) is `identifier`, which the
    caller has validated and formatted, and the other search rows with it: its other seats.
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
    matches = [row for row in page.firms if _bare(_value(row, field)) == wanted]
    firm = await upstream.zefix.get_firm(matches[0].ehraid) if matches else None
    if firm is None:
        raise CompanyNotFoundError(
            f"No company in Zefix has the {_LABELS[field]} {identifier}. "
            "Try search_companies by name."
        )
    return firm, matches[1:]


def _value(row: FirmRef, field: Identifier) -> str:
    return (row.uid if field == "uid" else row.chid) or ""


def _bare(identifier: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", identifier.upper())
