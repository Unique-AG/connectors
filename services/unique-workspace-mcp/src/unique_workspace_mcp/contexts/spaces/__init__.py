"""The Unique spaces a user can open, each asked as a subagent."""

from unique_workspace_mcp.contexts.spaces.conversation import ask
from unique_workspace_mcp.contexts.spaces.conversation import look_at
from unique_workspace_mcp.contexts.spaces.conversation import Question
from unique_workspace_mcp.contexts.spaces.conversation import Source
from unique_workspace_mcp.contexts.spaces.conversation import SpaceAnswerError
from unique_workspace_mcp.contexts.spaces.conversation import SpaceReply
from unique_workspace_mcp.contexts.spaces.conversation import SpaceStoppedError
from unique_workspace_mcp.contexts.spaces.conversation import stop
from unique_workspace_mcp.contexts.spaces.conversation import wait_for_answer
from unique_workspace_mcp.contexts.spaces.directory import Space
from unique_workspace_mcp.contexts.spaces.directory import SpaceDirectory
from unique_workspace_mcp.contexts.spaces.directory import TOOL_PREFIX
from unique_workspace_mcp.contexts.spaces.settings import SpaceSettings

__all__ = [
    "TOOL_PREFIX",
    "Question",
    "Source",
    "Space",
    "SpaceAnswerError",
    "SpaceDirectory",
    "SpaceReply",
    "SpaceSettings",
    "SpaceStoppedError",
    "ask",
    "look_at",
    "stop",
    "wait_for_answer",
]
