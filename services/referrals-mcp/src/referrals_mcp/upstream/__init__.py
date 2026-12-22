# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

"""unique-api, called inside the cluster or through Unique's API gateway as one of the pool
users of one company, through the client `uv run poe codegen` generates from `openapi.yml`.
"""

from mcp_openapi.upstream import UpstreamError

from referrals_mcp.upstream.client import open_upstream
from referrals_mcp.upstream.client import Upstream
from referrals_mcp.upstream.client import Upstreams
from referrals_mcp.upstream.content import content_file
from referrals_mcp.upstream.generated.operations import SPACE_CONTROLLER_CREATE_CHAT
from referrals_mcp.upstream.generated.operations import SPACE_CONTROLLER_CREATE_MESSAGE
from referrals_mcp.upstream.generated.operations import SPACE_CONTROLLER_DELETE_CHAT
from referrals_mcp.upstream.generated.operations import SPACE_CONTROLLER_GET_ALL_MESSAGES
from referrals_mcp.upstream.generated.vendor_requests import CreateSpaceChatRequestDtoInput
from referrals_mcp.upstream.generated.vendor_requests import CreateSpaceMessageRequestDtoInput
from referrals_mcp.upstream.generated.vendor_requests import SpaceControllerCreateChatRequest
from referrals_mcp.upstream.generated.vendor_requests import SpaceControllerCreateMessageRequest
from referrals_mcp.upstream.generated.vendor_requests import SpaceControllerDeleteChatPath
from referrals_mcp.upstream.generated.vendor_requests import SpaceControllerDeleteChatRequest
from referrals_mcp.upstream.generated.vendor_requests import SpaceControllerGetAllMessagesPath
from referrals_mcp.upstream.generated.vendor_requests import SpaceControllerGetAllMessagesQuery
from referrals_mcp.upstream.generated.vendor_requests import SpaceControllerGetAllMessagesRequest
from referrals_mcp.upstream.generated.vendor_responses import MessageDto
from referrals_mcp.upstream.settings import UpstreamSettings

__all__ = [
    "SPACE_CONTROLLER_CREATE_CHAT",
    "SPACE_CONTROLLER_CREATE_MESSAGE",
    "SPACE_CONTROLLER_DELETE_CHAT",
    "SPACE_CONTROLLER_GET_ALL_MESSAGES",
    "CreateSpaceChatRequestDtoInput",
    "CreateSpaceMessageRequestDtoInput",
    "MessageDto",
    "SpaceControllerCreateChatRequest",
    "SpaceControllerCreateMessageRequest",
    "SpaceControllerDeleteChatPath",
    "SpaceControllerDeleteChatRequest",
    "SpaceControllerGetAllMessagesPath",
    "SpaceControllerGetAllMessagesQuery",
    "SpaceControllerGetAllMessagesRequest",
    "Upstream",
    "UpstreamError",
    "UpstreamSettings",
    "Upstreams",
    "content_file",
    "open_upstream",
]
