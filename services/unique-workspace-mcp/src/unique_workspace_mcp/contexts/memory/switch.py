import asyncio
from enum import StrEnum

from pydantic import TypeAdapter

from unique_workspace_mcp.upstream import EvaluatedFlags
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UserSettings

_FLAG = "FEATURE_FLAG_ENABLE_CONTEXT_MEMORY_UN_22033"
_FLAGS = TypeAdapter(EvaluatedFlags)
_SETTINGS = TypeAdapter(UserSettings)
_FLAGS_QUERY = "query EvaluateFlags { evaluateFlags { key enabled } }"
_SETTINGS_QUERY = (
    "query CurrentUserWithConfiguration($userId: String!) "
    "{ currentUserWithConfiguration(userId: $userId) { userMetadata } }"
)


class MemorySwitch(StrEnum):
    ON = "on"
    OFF_FOR_COMPANY = "off_for_company"
    OFF_BY_USER = "off_by_user"
    UNAVAILABLE = "unavailable"


async def memory_switch(upstream: Upstream) -> MemorySwitch:
    """Whether memory may be used. Unique's memory API does not check this itself, and creates a
    profile on the first read, so ask before every call to it.
    """
    if not upstream.has_user_settings:
        return MemorySwitch.UNAVAILABLE
    flags, settings = await asyncio.gather(
        upstream.query("flags", _FLAGS_QUERY, _FLAGS),
        upstream.query(
            "users", _SETTINGS_QUERY, _SETTINGS, variables={"userId": upstream.user.user_id}
        ),
    )
    if not any(flag.key == _FLAG and flag.enabled for flag in flags.evaluate_flags):
        return MemorySwitch.OFF_FOR_COMPANY
    # As in Unique's chat: on unless the user, or one of their groups, turned it off.
    if settings.current_user_with_configuration.user_metadata.get("allowUserMemory") is False:
        return MemorySwitch.OFF_BY_USER
    return MemorySwitch.ON
