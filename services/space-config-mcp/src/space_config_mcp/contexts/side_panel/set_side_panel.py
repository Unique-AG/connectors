from space_config_mcp.contexts.side_panel.get_side_panel import get_side_panel
from space_config_mcp.contexts.side_panel.plan_side_panel_switch import plan_side_panel_switch
from space_config_mcp.contexts.side_panel.settings_block import side_panel_block
from space_config_mcp.contexts.side_panel.settings_block import SIDE_PANEL_KEY
from space_config_mcp.contexts.side_panel.settings_block import space_settings
from space_config_mcp.contexts.snapshots import snapshot_space
from space_config_mcp.persistence import Persistence
from space_config_mcp.shared import SidePanel
from space_config_mcp.upstream import Upstream


async def set_side_panel(
    *,
    upstream: Upstream,
    persistence: Persistence,
    user_id: str,
    company_id: str,
    space_id: str,
    content_id: str,
    fullscreen: bool | None = None,
    clear_file_path: bool = False,
) -> SidePanel:
    """Point the space's side panel at a knowledge-base HTML file.

    Every user of the space sees the new file. The platform replaces the whole `settings`
    object on a write, so this sends the existing settings back with only the `sidePanel`
    block changed, and keeps that block's other keys.
    """
    await plan_side_panel_switch(
        upstream=upstream,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        content_id=content_id,
        clear_file_path=clear_file_path,
    )
    space = await upstream.get_space(user_id, company_id, space_id)

    await snapshot_space(
        upstream=upstream,
        persistence=persistence,
        user_id=user_id,
        company_id=company_id,
        space_id=space_id,
        label="pre-set_side_panel",
    )

    updated = {**side_panel_block(space), "enabled": True, "contentId": content_id}
    if clear_file_path:
        updated.pop("filePath", None)
    if fullscreen is not None:
        updated["fullscreen"] = fullscreen
    await upstream.update_space(
        user_id,
        company_id,
        space_id,
        patch={"settings": {**space_settings(space), SIDE_PANEL_KEY: updated}},
    )
    return await get_side_panel(
        upstream=upstream, user_id=user_id, company_id=company_id, space_id=space_id
    )
