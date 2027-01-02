"""The questions this server asks a person."""

from functools import lru_cache

from mcp_configs import ElicitationSettings
from mcp_elicitation import Elicitation

from kb_mcp.auth.storage import build_storage
from kb_mcp.settings import get_settings


@lru_cache(maxsize=1)
def get_elicitation() -> Elicitation:
    """Open questions share the OAuth store, in a collection of their own."""
    storage = build_storage(get_settings())  # pyright: ignore[reportArgumentType]
    settings = ElicitationSettings()
    if "timeout_before_cancel_seconds" not in settings.model_fields_set:
        # node-chat ends a file tool call at 115s, so the shared 120s default is too long.
        settings = settings.model_copy(update={"timeout_before_cancel_seconds": 60.0})
    return Elicitation(settings, store=storage)
