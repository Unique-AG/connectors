from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.server.context import Context
from fastmcp.tools import tool
from mcp_elicitation import ASKS_CONFIRMATION
from mcp_elicitation import Elicitation
from mcp_types import InputRequiredResult
from mcp_types import ToolAnnotations
from pydantic import Field
from unique_mcp.meta.context_requirements import ContextRequirements
from unique_mcp.meta.keys import MetaKeys
from unique_mcp.meta.part import merge_tool_meta

from space_config_mcp import contexts
from space_config_mcp.mcp.confirm import confirm_change
from space_config_mcp.mcp.dependencies import get_caller
from space_config_mcp.mcp.dependencies import get_elicitation
from space_config_mcp.mcp.dependencies import get_persistence
from space_config_mcp.mcp.dependencies import get_space_id
from space_config_mcp.mcp.dependencies import get_upstream
from space_config_mcp.mcp.questions import access_grant_question
from space_config_mcp.mcp.questions import access_removal_question
from space_config_mcp.persistence import Persistence
from space_config_mcp.shared import AccessEntryParam
from space_config_mcp.shared import DeleteSpaceAccessResponse
from space_config_mcp.shared import SpaceAccessResponse
from space_config_mcp.upstream import Upstream

_META = merge_tool_meta(
    {},
    ContextRequirements(required=[MetaKeys.USER_ID, MetaKeys.COMPANY_ID, MetaKeys.ASSISTANT_ID]),
)
_META_ASKS = {**_META, **ASKS_CONFIRMATION}


@tool(
    title="Get Space Access",
    meta=_META,
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True),
)
async def get_space_access(
    *,
    upstream: Upstream = Depends(get_upstream),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> SpaceAccessResponse:
    """List current access entries for the current space."""
    user_id, company_id = caller
    raw = await contexts.get_space_access(
        upstream=upstream, user_id=user_id, company_id=company_id, space_id=space_id
    )
    return SpaceAccessResponse.model_validate(raw)


@tool(
    title="Add Space Access",
    meta=_META_ASKS,
    annotations=ToolAnnotations(idempotent_hint=False),
)
async def add_space_access(
    *,
    access: Annotated[
        list[AccessEntryParam],
        Field(max_length=200, description="Access entries to add."),
    ],
    ctx: Context,
    elicitation: Elicitation = Depends(get_elicitation),
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> SpaceAccessResponse | InputRequiredResult:
    """Grant access to a user or group on the current space.

    The user is asked to approve first. If the user declines, nothing is changed: do not call
    again unless they ask.
    """
    user_id, company_id = caller
    answer = await confirm_change(ctx, elicitation, access_grant_question(access))
    if isinstance(answer, InputRequiredResult):
        return answer
    raw = await contexts.add_space_access(
        upstream=upstream,
        persistence=persistence,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        access=[e.model_dump(by_alias=True) for e in access],
    )
    return SpaceAccessResponse.model_validate(raw)


@tool(
    title="Delete Space Access",
    meta=_META_ASKS,
    annotations=ToolAnnotations(idempotent_hint=False),
)
async def delete_space_access(
    *,
    access_ids: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=128)]],
        Field(min_length=1, max_length=100, description="List of access entry IDs to remove."),
    ],
    ctx: Context,
    elicitation: Elicitation = Depends(get_elicitation),
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> DeleteSpaceAccessResponse | InputRequiredResult:
    """Revoke access entries from the current space.

    The user is asked to approve first. If the user declines, nothing is changed: do not call
    again unless they ask. A snapshot does not hold the access list, so
    reverting cannot restore what is removed here.
    """
    user_id, company_id = caller

    async def question() -> str:
        current = SpaceAccessResponse.model_validate(
            await contexts.get_space_access(
                upstream=upstream, user_id=user_id, company_id=company_id, space_id=space_id
            )
        )
        by_id = {entry.id: entry for entry in current.access}
        return access_removal_question(
            entries=[by_id[entry_id] for entry_id in access_ids if entry_id in by_id],
            unknown_ids=[entry_id for entry_id in access_ids if entry_id not in by_id],
        )

    answer = await confirm_change(ctx, elicitation, question)
    if isinstance(answer, InputRequiredResult):
        return answer
    raw = await contexts.delete_space_access(
        upstream=upstream,
        persistence=persistence,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        access_ids=access_ids,
    )
    return DeleteSpaceAccessResponse.model_validate(raw)
