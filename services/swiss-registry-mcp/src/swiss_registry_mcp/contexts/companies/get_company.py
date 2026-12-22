from swiss_registry_mcp.contexts.companies.lookup import find_firm
from swiss_registry_mcp.contexts.companies.lookup import Identifier
from swiss_registry_mcp.contexts.companies.models import company_detail
from swiss_registry_mcp.contexts.companies.models import CompanyDetail
from swiss_registry_mcp.contexts.legal_forms import legal_form_names
from swiss_registry_mcp.upstream import Language
from swiss_registry_mcp.upstream import Upstream


async def get_company(
    *, upstream: Upstream, identifier: str, field: Identifier, language: Language
) -> CompanyDetail:
    firm, other_seats, _ = await find_firm(upstream=upstream, identifier=identifier, field=field)
    # Zefix's detail does not always link a company's seats, but its search lists each of them.
    if not firm.further_main_offices:
        firm = firm.model_copy(update={"further_main_offices": other_seats})
    return company_detail(firm, await legal_form_names(upstream=upstream, language=language))
