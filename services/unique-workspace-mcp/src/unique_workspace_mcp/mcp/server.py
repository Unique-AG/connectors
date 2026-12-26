# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager
from contextlib import asynccontextmanager
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastmcp.server.providers import FileSystemProvider
from fastmcp.skills.provider import SkillsDirectoryProvider
from fastmcp_tasks import TasksExtension
import httpx2
from mcp_configs import RateLimitSettings
from mcp_observability import access_token_subject
from mcp_observability import mount_ops_routes
from mcp_observability import observability_mcp_middleware
from mcp_observability import RateLimitMiddleware
from mcp_observability import validate_trace_declarations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.space_tools import SpaceToolsMiddleware
from unique_workspace_mcp.mcp.transfer_routes import mount_transfer_routes
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.upstream import open_upstream
from unique_workspace_mcp.upstream import UniqueUser
from unique_workspace_mcp.upstream import Upstreams
from unique_workspace_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Unique's knowledge base as a file system, and every Unique space the signed-in user can open "
    "as a subagent. "
    "Files: ls, tree, find and stat to look around, read_file and write_file for text, mkdir, "
    "move, copy and delete to change things, upload_file and download_file for the files "
    "themselves. A path starts at the root `/`, and an id works wherever a path does. "
    "Spaces: each has a tool of its own, `ask_…`, whose description says what it is for; "
    "list_spaces and ask_space reach the others. A space sees nothing of this conversation, so "
    "give it all it needs. It can take minutes: run it as a background task where the client can, "
    "else call get_space_answer until it is done."
)
_HERE = Path(__file__).parent


def create_server(
    upstream: UpstreamSettings,
    open_persistence: Callable[[], AbstractAsyncContextManager[Persistence]],
    transport: httpx2.AsyncBaseTransport | None = None,
    *,
    auth: AuthProvider | None,
    local_user: UniqueUser | None,
    rate_limit: RateLimitSettings | None,
    links: contexts.Links,
    spaces: contexts.SpaceSettings,
) -> FastMCP:
    """Build the server. `open_persistence` opens every store, so the tests can open their own.
    `local_user` is whom a server without sign-in acts for.
    """
    if auth is not None and local_user is not None:
        raise ValueError("A server that signs users in acts for them, never for a local user")
    opened: list[Upstreams] = []

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncGenerator[dict[str, object]]:
        async with open_upstream(upstream, transport) as upstreams, open_persistence():
            opened.append(upstreams)
            try:
                yield {
                    "upstreams": upstreams,
                    "local_user": local_user,
                    "links": links,
                    "spaces": contexts.SpaceDirectory(spaces),
                    "space_settings": spaces,
                }
            finally:
                opened.remove(upstreams)

    mcp = FastMCP(
        name="Unique Workspace MCP",
        version=version("unique-workspace-mcp"),
        instructions=INSTRUCTIONS,
        # An unexpected error, such as a database error with its SQL, reaches the client as the
        # tool's name alone. A ToolError still reaches it as raised.
        mask_error_details=True,
        # The caller's access token redacted from every line, one line per tool call, which
        # replaces FastMCP's per-call lines that can quote the input, and the call metrics. Only
        # the space tools go before them, so a space counts as `ask_space`.
        middleware=[
            SpaceToolsMiddleware(),
            *observability_mcp_middleware(),
            *(
                [RateLimitMiddleware(rate_limit, get_request_key=access_token_subject)]
                if rate_limit is not None
                else []
            ),
        ],
        lifespan=lifespan,
        # None serves on loopback only. `run_server` refuses anything else.
        auth=auth,
    )
    tools = FileSystemProvider(_HERE / "tools")
    assert not tools.failed_files, f"tool files failed to load: {dict(tools.failed_files)}"
    mcp.add_provider(tools)
    mcp.add_provider(SkillsDirectoryProvider(_HERE.parent / "skills"))
    # In memory, so a task lives and is asked about on one replica, and a restart ends it. The
    # chat stays in Unique. A result is kept for as long as the longest run, and an hour more.
    mcp.add_extension(
        TasksExtension(
            url="memory://",
            execution_ttl=timedelta(seconds=spaces.max_run_seconds + 3600),
            concurrency=spaces.max_running_tasks,
        )
    )
    mount_transfer_routes(mcp, links, lambda: opened[-1])
    mount_ops_routes(mcp)
    validate_trace_declarations()
    return mcp
