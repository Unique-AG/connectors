import logging

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp.contexts.sources import Source
from swiss_registry_mcp.contexts.sources import ZEFIX_SOURCE
from swiss_registry_mcp.upstream import Language
from swiss_registry_mcp.upstream import Upstream
from swiss_registry_mcp.upstream import UpstreamError

_LOGGER = logging.getLogger(__name__)


async def list_legal_forms(*, upstream: Upstream, language: Language) -> LegalFormList:
    forms = sorted(await upstream.zefix.legal_forms(), key=lambda form: form.id)
    return LegalFormList(
        legal_forms=[
            LegalFormRow(
                id=form.id,
                name=form.name.pick(language) or str(form.id),
                short_name=form.kurzform.pick(language),
            )
            for form in forms
        ],
        source=ZEFIX_SOURCE,
    )


async def legal_form_names(*, upstream: Upstream, language: Language) -> dict[int, str]:
    """Each legal form's name in `language`, by its id. Empty when Zefix cannot list them, so a
    search or a detail still answers without the names.
    """
    try:
        forms = await list_legal_forms(upstream=upstream, language=language)
    except UpstreamError:
        _LOGGER.warning(
            "Answering without legal form names: Zefix did not list them", exc_info=True
        )
        return {}
    return {row.id: row.name for row in forms.legal_forms}


class LegalFormRow(BaseModel):
    id: int = Field(description="Zefix's id, which `search_companies` takes in `legal_form_ids`.")
    name: str = Field(description="The name in the requested language, such as Aktiengesellschaft.")
    short_name: str | None = Field(description="The abbreviation, such as AG. Null if none.")


class LegalFormList(BaseModel):
    legal_forms: list[LegalFormRow] = Field(description="Every Swiss legal form, by id.")
    source: Source
