from collections.abc import Mapping
from datetime import datetime
from datetime import UTC
import json
import logging
from typing import cast, Literal
import uuid

from pydantic import BaseModel
import unique_sdk

from space_config_mcp.contexts.snapshots.mcp_bindings import plan_mcp_bindings
from space_config_mcp.contexts.snapshots.module_plan import plan_module_writes
from space_config_mcp.contexts.snapshots.module_plan import write_modules
from space_config_mcp.contexts.snapshots.space_patch import space_patch
from space_config_mcp.persistence import Persistence
from space_config_mcp.upstream import Upstream

_LOGGER = logging.getLogger(__name__)


async def snapshot_space(
    *,
    upstream: Upstream,
    persistence: Persistence,
    user_id: str,
    company_id: str,
    space_id: str,
    label: str = "",
) -> dict[str, str | bool]:
    """Capture full space config as a named snapshot stored in the knowledge base.

    Snapshots are point-in-time captures. Config changes made through
    the portal between MCP calls are not reflected until the next call.
    The knowledge-base write is best-effort: the snapshot ID and config
    are always returned, even when persistence fails. `persisted` is False
    when the KB write failed — such a snapshot_id cannot be restored.
    """
    space = await upstream.get_space(user_id, company_id, space_id)
    metadata_id = str(uuid.uuid4())
    captured_at = datetime.now(UTC).isoformat()
    effective_label = label or f"snapshot-{captured_at}"
    kb_version_id: str | None = None
    try:
        kb_version_id = await persistence.save_snapshot(
            user_id,
            company_id,
            space_id=space_id,
            snapshot_id=metadata_id,
            label=effective_label,
            captured_at=captured_at,
            config=dict(space),
        )
    except Exception:
        _LOGGER.warning(
            "Failed to persist snapshot for space %s — "
            "snapshot captured but not stored in the knowledge base.",
            space_id,
            exc_info=True,
        )
    # Return the KB contentVersionId so callers can pass it to get_snapshot / revert_space.
    # Fall back to the metadata UUID only when persistence failed; persisted=False signals this.
    returned_id = kb_version_id if kb_version_id is not None else metadata_id
    return {
        "snapshot_id": returned_id,
        "label": effective_label,
        "persisted": kb_version_id is not None,
    }


async def list_snapshots(
    *,
    persistence: Persistence,
    user_id: str,
    company_id: str,
    space_id: str,
) -> list[dict[str, object]]:
    """List stored snapshots for a space, newest first.

    Only shows snapshots created by this MCP. Config changes made in the
    portal since the last snapshot are not reflected here.
    """
    return await persistence.list_snapshots(user_id, company_id, space_id)


async def get_snapshot(
    *,
    persistence: Persistence,
    user_id: str,
    company_id: str,
    space_id: str,
    snapshot_id: str,
) -> dict[str, object]:
    """Return the full stored config JSON for a snapshot."""
    return await persistence.get_snapshot(
        user_id, company_id, space_id=space_id, snapshot_id=snapshot_id
    )


async def revert_space(
    *,
    upstream: Upstream,
    persistence: Persistence,
    user_id: str,
    company_id: str,
    snapshot_id: str,
    space_id: str,
) -> dict[str, object]:
    snap = await persistence.get_snapshot(
        user_id, company_id, space_id=space_id, snapshot_id=snapshot_id
    )
    applied = await _apply_config(
        upstream=upstream,
        persistence=persistence,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        config=snap,
        snapshot_label=f"pre-revert-from-{snapshot_id[:8]}",
        modules_by="id",
    )
    return {
        "reverted_to": snapshot_id,
        "pre_revert_snapshot": applied.pre_snapshot,
        "mcp_servers_skipped": applied.mcp_servers_skipped,
        "modules_applied": applied.modules_applied,
        "modules_skipped": applied.modules_skipped,
    }


async def delete_snapshots(
    *,
    persistence: Persistence,
    user_id: str,
    company_id: str,
    space_id: str,
) -> dict[str, object]:
    """Delete all stored snapshots for a space.

    Removes the snapshot file and every version it contains. This cannot be
    undone. Individual version deletion is not supported by the KB API.
    """
    await persistence.delete_snapshots(user_id, company_id, space_id)
    return {"deleted": True, "space_id": space_id}


async def export_space_config(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    space_id: str,
) -> str:
    space = await upstream.get_space(user_id, company_id, space_id)
    return json.dumps(dict(space), default=str)


async def import_space_config(
    *,
    upstream: Upstream,
    persistence: Persistence,
    user_id: str,
    company_id: str,
    space_id: str,
    config_json: str,
) -> dict[str, object]:
    config = cast(dict[str, object], json.loads(config_json))
    applied = await _apply_config(
        upstream=upstream,
        persistence=persistence,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        config=config,
        snapshot_label="pre-import",
        modules_by="name",
    )
    return {
        "imported": True,
        "pre_import_snapshot": applied.pre_snapshot,
        "mcp_servers_skipped": applied.mcp_servers_skipped,
        "modules_applied": applied.modules_applied,
        "modules_skipped": applied.modules_skipped,
    }


async def _apply_config(
    *,
    upstream: Upstream,
    persistence: Persistence,
    user_id: str,
    company_id: str,
    space_id: str,
    config: Mapping[str, object],
    snapshot_label: str,
    modules_by: Literal["id", "name"],
) -> _Applied:
    """Plan every write, snapshot, then write the space and its modules.

    Everything that can be refused is refused while planning, so a bad configuration leaves the
    space as it was and takes no snapshot.
    """
    patch, mcp_skipped = await _planned_patch(
        upstream=upstream,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        config=config,
    )
    modules = await plan_module_writes(
        upstream=upstream,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        config=config,
        match=modules_by,
    )
    pre = await snapshot_space(
        upstream=upstream,
        persistence=persistence,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        label=snapshot_label,
    )
    await upstream.update_space(user_id, company_id, space_id, patch=patch)
    written = await write_modules(
        upstream=upstream,
        user_id=user_id,
        company_id=company_id,
        plan=modules,
        before=(
            f"The state before is in snapshot {pre['snapshot_id']}."
            if pre["persisted"]
            else "No snapshot of the state before could be stored."
        ),
    )
    return _Applied(
        pre_snapshot=str(pre["snapshot_id"]),
        mcp_servers_skipped=mcp_skipped,
        modules_applied=written,
        modules_skipped=modules.skipped,
    )


async def _planned_patch(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    space_id: str,
    config: Mapping[str, object],
) -> tuple[unique_sdk.Space.UpdateParams, list[str]]:
    """What to write for a configuration, and the MCP bindings left out. Writes nothing.

    Made before the first write, so a binding that cannot be read stops the call with the space
    as it was.
    """
    patch = space_patch(config)
    plan = await plan_mcp_bindings(
        upstream=upstream,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        config=config,
    )
    if plan.servers:
        patch["mcpServers"] = cast(list[unique_sdk.Space.McpServerParams], plan.servers)
    return patch, plan.skipped


class _Applied(BaseModel):
    pre_snapshot: str
    mcp_servers_skipped: list[str]
    modules_applied: list[str]
    modules_skipped: list[str]
