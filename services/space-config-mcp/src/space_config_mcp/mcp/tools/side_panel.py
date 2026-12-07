from typing import Annotated

from fastmcp.dependencies import Depends
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.tools import tool
from mcp_configs import ElicitationSettings
from mcp_types import InputRequiredResult
from mcp_types import ToolAnnotations
from pydantic import Field
from unique_mcp.meta.context_requirements import ContextRequirements
from unique_mcp.meta.keys import MetaKeys
from unique_mcp.meta.part import merge_tool_meta

from space_config_mcp import contexts
from space_config_mcp.mcp.confirmation import confirm_switch
from space_config_mcp.mcp.confirmation import request_digest
from space_config_mcp.mcp.dependencies import get_caller
from space_config_mcp.mcp.dependencies import get_elicitation
from space_config_mcp.mcp.dependencies import get_persistence
from space_config_mcp.mcp.dependencies import get_space_id
from space_config_mcp.mcp.dependencies import get_upstream
from space_config_mcp.persistence import Persistence
from space_config_mcp.shared import SidePanel
from space_config_mcp.shared import SpaceConfigError
from space_config_mcp.upstream import Upstream

_META = merge_tool_meta(
    {},
    ContextRequirements(required=[MetaKeys.USER_ID, MetaKeys.COMPANY_ID, MetaKeys.ASSISTANT_ID]),
)


@tool(
    title="Get Side Panel",
    meta=_META,
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True),
)
async def get_side_panel(
    *,
    upstream: Upstream = Depends(get_upstream),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> SidePanel:
    """Show which knowledge-base file the current space's side panel displays.

    The side panel is the HTML page the chat opens beside the conversation. Call this before
    set_side_panel to see what is shown now, and afterwards to check the result. The result
    names the file, its size, its older versions and anything that stops the panel from showing it.
    """
    user_id, company_id = caller
    return await contexts.get_side_panel(
        upstream=upstream, user_id=user_id, company_id=company_id, space_id=space_id
    )


@tool(
    title="Set Side Panel",
    meta=_META,
    annotations=ToolAnnotations(destructive_hint=True, idempotent_hint=True),
)
async def set_side_panel(
    *,
    content_id: Annotated[
        str,
        Field(
            description=(
                "Knowledge-base content ID of the HTML file to show, such as cont_abc123. "
                "`unique-cli upload` prints it after the file name. Upload the file first."
            ),
            pattern=r"^cont_[A-Za-z0-9]+$",
        ),
    ],
    fullscreen: Annotated[
        bool | None,
        Field(description="Open the panel full screen. Omit to keep the current choice."),
    ] = None,
    clear_file_path: Annotated[
        bool,
        Field(
            description=(
                "Remove the panel's `filePath` setting. The chat tries `filePath` before "
                "`contentId`, so this is needed when get_side_panel shows a file_path."
            )
        ),
    ] = False,
    ctx: Context,
    upstream: Upstream = Depends(get_upstream),
    persistence: Persistence = Depends(get_persistence),
    elicitation: ElicitationSettings = Depends(get_elicitation),
    caller: tuple[str, str] = Depends(get_caller),
    space_id: str = Depends(get_space_id),
) -> SidePanel | InputRequiredResult:
    """Make the current space's side panel show an uploaded knowledge-base HTML file.

    Every user of the space sees the new file, in every chat. Upload the HTML file with
    `unique-cli upload` first and pass the content ID it prints. Re-uploading the same file name
    to the same folder adds a version under the same content ID, which the panel follows, so
    updating the page needs no call to this tool. Only switching to a different file does.
    A client that supports it asks the user to approve the switch first. If the user declines,
    nothing is changed: do not call again unless they ask. The chat opens the panel with the
    new file after a reload. Captures a pre-update snapshot before applying the change.
    """
    user_id, company_id = caller
    try:
        switch = await contexts.plan_side_panel_switch(
            upstream=upstream,
            user_id=user_id,
            company_id=company_id,
            space_id=space_id,
            content_id=content_id,
            clear_file_path=clear_file_path,
        )
        if switch.changes_panel:
            decision = confirm_switch(
                ctx,
                settings=elicitation,
                about=request_digest(
                    user_id=user_id,
                    space_id=space_id,
                    content_id=content_id,
                    fullscreen=fullscreen,
                    clear_file_path=clear_file_path,
                ),
                message=_question(switch),
            )
            if isinstance(decision, InputRequiredResult):
                return decision
            if decision == "declined":
                raise ToolError(
                    "The user did not approve the switch, so the side panel is unchanged. "
                    "This is not a failure: say that it was not approved, and do not call this "
                    "tool again unless the user asks."
                )
        return await contexts.set_side_panel(
            upstream=upstream,
            persistence=persistence,
            user_id=user_id,
            company_id=company_id,
            space_id=space_id,
            content_id=content_id,
            fullscreen=fullscreen,
            clear_file_path=clear_file_path,
        )
    except SpaceConfigError as exc:
        raise ToolError(str(exc)) from exc


def _question(switch: contexts.SidePanelSwitch) -> str:
    now = (
        f"It shows {switch.current_file_name!r} now."
        if switch.current_file_name is not None
        else "It shows no file now."
    )
    return (
        f"Show {switch.new_file_name!r} in the side panel of this space? "
        f"Every user of the space sees it in every chat. {now} "
        "Tick the box and select Confirm to switch. Declining leaves the panel unchanged."
    )
