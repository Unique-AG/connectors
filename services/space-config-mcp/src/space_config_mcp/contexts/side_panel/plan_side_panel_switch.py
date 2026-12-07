import logging
import re

from pydantic import BaseModel
from pydantic import Field
import unique_sdk

from space_config_mcp.contexts.side_panel.settings_block import side_panel_block
from space_config_mcp.shared import SpaceConfigError
from space_config_mcp.upstream import Upstream

_LOGGER = logging.getLogger(__name__)

_CONTENT_ID = re.compile(r"cont_[A-Za-z0-9]+")
_HTML_MIME_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_MAX_HTML_BYTES = 7 * 1024 * 1024


class SidePanelSwitch(BaseModel):
    """What switching the side panel to a file would replace with what."""

    new_file_name: str = Field(description="Title of the file the panel would show.")
    current_file_name: str | None = Field(
        description="Title of the file the panel shows now. Null when it shows none, or when "
        "that file cannot be read."
    )
    changes_panel: bool = Field(
        description="False when the panel is enabled and already shows this file, so no user "
        "would see a difference."
    )


async def plan_side_panel_switch(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    space_id: str,
    content_id: str,
    clear_file_path: bool,
) -> SidePanelSwitch:
    """Check that the side panel can show the file and say what it would replace.

    Changes nothing. It raises the errors `set_side_panel` raises, so a caller can ask the user
    about a switch only once it is known to be possible.
    """
    new_info = await _require_displayable_html(
        upstream=upstream, user_id=user_id, company_id=company_id, content_id=content_id
    )
    space = await upstream.get_space(user_id, company_id, space_id)
    block = side_panel_block(space)
    has_file_path = bool(block.get("filePath"))
    if has_file_path and not clear_file_path:
        raise SpaceConfigError(
            "The side panel has a `filePath` set, and the chat tries it before `contentId`, "
            "so pointing `contentId` elsewhere would change nothing for users who have a file "
            "at that path. Call again with clear_file_path=true to remove it."
        )

    current_content_id = block.get("contentId")
    current_name = (
        await _name_of(
            upstream=upstream, user_id=user_id, company_id=company_id, content_id=current_content_id
        )
        if isinstance(current_content_id, str) and current_content_id
        else None
    )
    already_shown = (
        block.get("enabled") is True and current_content_id == content_id and not has_file_path
    )
    return SidePanelSwitch(
        new_file_name=new_info.get("title") or new_info["key"],
        current_file_name=current_name,
        changes_panel=not already_shown,
    )


async def _require_displayable_html(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    content_id: str,
) -> unique_sdk.Content.ContentInfo:
    if _CONTENT_ID.fullmatch(content_id) is None:
        raise SpaceConfigError(
            f"{content_id!r} is not a knowledge-base content ID. A content ID looks like "
            "cont_abc123. `unique-cli upload` prints it after the file name."
        )
    try:
        info = await upstream.get_content_info(user_id, company_id, content_id)
    except unique_sdk.UniqueError as error:
        _LOGGER.warning("Could not look up the file for the side panel", exc_info=True)
        raise SpaceConfigError(f"The file {content_id} could not be looked up.") from error
    if info is None:
        raise SpaceConfigError(f"The file {content_id} was not found, or this user cannot read it.")

    mime_type = info["mimeType"].split(";")[0].strip().lower()
    if mime_type not in _HTML_MIME_TYPES:
        raise SpaceConfigError(
            f"The file {content_id} is {mime_type}, not HTML. The side panel shows a "
            "single .html file; upload it with an .html name so its type is detected."
        )
    if info["byteSize"] > _MAX_HTML_BYTES:
        raise SpaceConfigError(
            f"The file {content_id} is {info['byteSize']} bytes. The side panel opens HTML "
            f"files up to {_MAX_HTML_BYTES} bytes (7 MiB)."
        )
    return info


async def _name_of(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    content_id: str,
) -> str | None:
    try:
        info = await upstream.get_content_info(user_id, company_id, content_id)
    except unique_sdk.UniqueError:
        _LOGGER.warning("Could not look up the file the side panel shows now", exc_info=True)
        return None
    return (info.get("title") or info["key"]) if info is not None else None
