import logging

import unique_sdk

from space_config_mcp.contexts.side_panel.settings_block import side_panel_block
from space_config_mcp.shared import SidePanel
from space_config_mcp.shared import SidePanelFile
from space_config_mcp.shared import SidePanelFileVersion
from space_config_mcp.upstream import Upstream

_LOGGER = logging.getLogger(__name__)

_MAX_VERSIONS = 50


async def get_side_panel(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    space_id: str,
) -> SidePanel:
    """Read the space's side panel setting and describe the file it points at."""
    space = await upstream.get_space(user_id, company_id, space_id)
    block = side_panel_block(space)
    enabled = block.get("enabled") is True
    content_id = _text(block.get("contentId"))
    file_path = _text(block.get("filePath"))
    fullscreen = block.get("fullscreen")

    file: SidePanelFile | None = None
    file_warnings: list[str] = []
    if content_id is not None:
        file, file_warnings = await _describe_file(
            upstream=upstream, user_id=user_id, company_id=company_id, content_id=content_id
        )

    return SidePanel(
        enabled=enabled,
        content_id=content_id,
        file_path=file_path,
        fullscreen=fullscreen if isinstance(fullscreen, bool) else None,
        file=file,
        warnings=[
            *_setting_warnings(enabled=enabled, content_id=content_id, file_path=file_path),
            *file_warnings,
        ],
    )


def _setting_warnings(*, enabled: bool, content_id: str | None, file_path: str | None) -> list[str]:
    warnings: list[str] = []
    names_a_file = content_id is not None or file_path is not None
    if enabled and not names_a_file:
        warnings.append(
            "The side panel is enabled but names no file, so the chat does not open it."
        )
    if not enabled and names_a_file:
        warnings.append(
            "The side panel names a file but `enabled` is not true, so the chat does not open it."
        )
    if file_path is not None:
        warnings.append(
            "`filePath` is set. The chat tries it before `contentId`, so a user who has a file "
            "at that path sees it instead of the content ID's file."
        )
    return warnings


async def _describe_file(
    *,
    upstream: Upstream,
    user_id: str,
    company_id: str,
    content_id: str,
) -> tuple[SidePanelFile | None, list[str]]:
    try:
        info = await upstream.get_content_info(user_id, company_id, content_id)
    except unique_sdk.UniqueError:
        _LOGGER.warning("Could not look up the side panel file", exc_info=True)
        return None, [f"The file {content_id} could not be looked up."]
    if info is None:
        return None, [f"The file {content_id} was not found, or this user cannot read it."]

    warnings: list[str] = []
    try:
        versions = await upstream.list_content_versions(
            user_id, company_id, content_id, take=_MAX_VERSIONS
        )
    except unique_sdk.UniqueError:
        _LOGGER.warning("Could not read the side panel file's versions", exc_info=True)
        versions = []
        warnings.append(f"The version history of {content_id} could not be read.")

    file = SidePanelFile(
        content_id=content_id,
        name=info.get("title") or info["key"],
        mime_type=info["mimeType"],
        size_bytes=info["byteSize"],
        archived_versions=[
            SidePanelFileVersion(
                version_id=version["id"],
                version_number=version["versionNumber"],
                archived_at=version["archivedAt"],
                size_bytes=version["byteSize"],
            )
            for version in sorted(versions, key=lambda v: v["versionNumber"], reverse=True)
        ],
    )
    return file, warnings


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
