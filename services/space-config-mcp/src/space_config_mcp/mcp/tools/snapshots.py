from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.tools import tool
from mcp_configs import ElicitationSettings
from mcp_types import InputRequiredResult
from mcp_types import ToolAnnotations
from pydantic import Field
from pydantic import TypeAdapter
from pydantic import ValidationError
from unique_mcp.meta.context_requirements import ContextRequirements
from unique_mcp.meta.keys import MetaKeys
from unique_mcp.meta.part import merge_tool_meta

from space_config_mcp import contexts
from space_config_mcp.mcp.confirmation import approval_digest
from space_config_mcp.mcp.confirmation import ask_first
from space_config_mcp.mcp.dependencies import get_caller
from space_config_mcp.mcp.dependencies import get_elicitation
from space_config_mcp.mcp.dependencies import get_persistence
from space_config_mcp.mcp.dependencies import get_space_id
from space_config_mcp.mcp.dependencies import get_upstream
from space_config_mcp.mcp.questions import import_question
from space_config_mcp.mcp.questions import revert_question
from space_config_mcp.mcp.questions import snapshots_deletion_question
from space_config_mcp.persistence import Persistence
from space_config_mcp.shared import SpaceConfigError
from space_config_mcp.upstream import Upstream

_META = merge_tool_meta(
    {},
    ContextRequirements(required=[MetaKeys.USER_ID, MetaKeys.COMPANY_ID, MetaKeys.ASSISTANT_ID]),
)
_CONFIG_OBJECT = TypeAdapter(dict[str, object])


@tool(
    title="Snapshot Space",
    meta=_META,
    annotations=ToolAnnotations(idempotent_hint=False),
)
async def snapshot_space(
    *,
    label: Annotated[
        str,
        Field(
            max_length=256,
            description="Human-readable label for this snapshot. Auto-generated if empty.",
        ),
    ] = "",
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> dict[str, str | bool]:
    """Capture the full configuration of the current space as a versioned JSON snapshot.

    Stores the snapshot in the knowledge base. Returns snapshot_id for later revert.
    `persisted` is False when the KB write failed — such a snapshot_id cannot be restored.
    Each call creates a new version of the space's snapshot file.
    """
    user_id, company_id = caller
    return await contexts.snapshot_space(
        upstream=upstream,
        persistence=persistence,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        label=label,
    )


@tool(
    title="List Snapshots",
    meta=_META,
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True),
)
async def list_snapshots(
    *,
    persistence: Persistence = Depends(get_persistence),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> list[dict[str, object]]:
    """List all stored snapshots for the current space, newest version first.

    Returns snapshot_id (a KB contentVersionId), version_number, label, and captured_at
    for each snapshot. Pass snapshot_id to get_snapshot or revert_space.
    """
    user_id, company_id = caller
    return await contexts.list_snapshots(
        persistence=persistence,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
    )


@tool(
    title="Get Snapshot",
    meta=_META,
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True),
)
async def get_snapshot(
    *,
    snapshot_id: Annotated[str, Field(description="Snapshot ID returned by list_snapshots.")],
    persistence: Persistence = Depends(get_persistence),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> dict[str, object]:
    """Return the full JSON config stored in a specific snapshot version.

    Reflects the space config at the time snapshot_space was called for that version.
    """
    user_id, company_id = caller
    try:
        return await contexts.get_snapshot(
            persistence=persistence,
            user_id=user_id,
            company_id=company_id,
            space_id=space_id,
            snapshot_id=snapshot_id,
        )
    except SpaceConfigError as exc:
        raise ToolError(str(exc)) from exc


@tool(
    title="Revert Space",
    meta=_META,
    annotations=ToolAnnotations(idempotent_hint=False),
)
async def revert_space(
    *,
    snapshot_id: Annotated[str, Field(description="Snapshot ID returned by list_snapshots.")],
    ctx: Context,
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
    elicitation: ElicitationSettings = Depends(get_elicitation),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> dict[str, object] | InputRequiredResult:
    """Restore the current space to a prior snapshot version.

    Auto-snapshots the current state first so the revert itself is reversible.
    Returns the pre-revert snapshot ID alongside the restored snapshot ID. A client that
    supports it asks the user to approve first. If the user declines, nothing is changed: do not
    call again unless they ask.
    """
    user_id, company_id = caller

    async def question() -> str:
        rows = await contexts.list_snapshots(
            persistence=persistence, user_id=user_id, company_id=company_id, space_id=space_id
        )
        found = [row for row in rows if row.get("snapshot_id") == snapshot_id]
        label = found[0].get("label") if found else None
        captured_at = found[0].get("captured_at") if found else None
        return revert_question(
            snapshot_id=snapshot_id,
            label=label if isinstance(label, str) else None,
            captured_at=captured_at if isinstance(captured_at, str) else None,
        )

    asked = await ask_first(
        ctx,
        toggle=elicitation.for_data_modification,
        about=approval_digest(
            tool="revert_space", user_id=user_id, space_id=space_id, snapshot_id=snapshot_id
        ),
        question=question,
    )
    if asked is not None:
        return asked
    try:
        return await contexts.revert_space(
            upstream=upstream,
            persistence=persistence,
            user_id=user_id,
            company_id=company_id,
            snapshot_id=snapshot_id,
            space_id=space_id,
        )
    except SpaceConfigError as exc:
        raise ToolError(str(exc)) from exc


@tool(
    title="Delete Snapshots",
    meta=_META,
    annotations=ToolAnnotations(idempotent_hint=False),
)
async def delete_snapshots(
    *,
    ctx: Context,
    persistence: Persistence = Depends(get_persistence),
    elicitation: ElicitationSettings = Depends(get_elicitation),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> dict[str, object] | InputRequiredResult:
    """Delete all stored snapshots for the current space.

    Removes the snapshot file and every version it contains. This cannot be undone.
    Individual version deletion is not supported by the KB API. A client that supports it asks
    the user to approve first. If the user declines, nothing is changed: do not call again
    unless they ask.
    """
    user_id, company_id = caller

    async def question() -> str:
        rows = await contexts.list_snapshots(
            persistence=persistence, user_id=user_id, company_id=company_id, space_id=space_id
        )
        return snapshots_deletion_question(count=len(rows))

    asked = await ask_first(
        ctx,
        toggle=elicitation.for_data_removal,
        about=approval_digest(tool="delete_snapshots", user_id=user_id, space_id=space_id),
        question=question,
    )
    if asked is not None:
        return asked
    return await contexts.delete_snapshots(
        persistence=persistence,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
    )


@tool(
    title="Export Space Config",
    meta=_META,
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True),
)
async def export_space_config(
    *,
    upstream: Upstream = Depends(get_upstream),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> str:
    """Return the current space config as a portable JSON string. No storage side-effects.

    Reflects live config at call time. Use snapshot_space to persist a named version.
    """
    user_id, company_id = caller
    return await contexts.export_space_config(
        upstream=upstream, user_id=user_id, company_id=company_id, space_id=space_id
    )


@tool(
    title="Import Space Config",
    meta=_META,
    annotations=ToolAnnotations(idempotent_hint=False),
)
async def import_space_config(
    *,
    config_json: Annotated[
        str,
        Field(
            max_length=1_000_000,
            description=(
                "JSON string previously returned by export_space_config. "
                "Auto-snapshots current state before applying."
            ),
        ),
    ],
    ctx: Context,
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
    elicitation: ElicitationSettings = Depends(get_elicitation),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> dict[str, object] | InputRequiredResult:
    """Apply a previously exported JSON config to the current space, auto-snapshotting first.

    A client that supports it asks the user to approve first. If the user declines, nothing is
    changed: do not call again unless they ask.
    """
    user_id, company_id = caller
    try:
        config = _CONFIG_OBJECT.validate_json(config_json)
    except ValidationError as exc:
        raise ToolError(
            "config_json must be a JSON object, as export_space_config returns it."
        ) from exc
    asked = await ask_first(
        ctx,
        toggle=elicitation.for_data_modification,
        about=approval_digest(
            tool="import_space_config",
            user_id=user_id,
            space_id=space_id,
            config_json=config_json,
        ),
        question=import_question(config),
    )
    if asked is not None:
        return asked
    try:
        return await contexts.import_space_config(
            upstream=upstream,
            persistence=persistence,
            user_id=user_id,
            company_id=company_id,
            space_id=space_id,
            config_json=config_json,
        )
    except SpaceConfigError as exc:
        raise ToolError(str(exc)) from exc
