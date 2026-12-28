# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastmcp.server.providers import FileSystemProvider
from fastmcp.skills.provider import SkillsDirectoryProvider
import httpx2
from mcp_configs import RateLimitSettings
from mcp_observability import access_token_subject
from mcp_observability import mount_ops_routes
from mcp_observability import observability_mcp_middleware
from mcp_observability import RateLimitMiddleware
from mcp_observability import validate_trace_declarations

from unique_workspace_mcp import contexts
from unique_workspace_mcp.mcp.space_tasks import SpaceTasks
from unique_workspace_mcp.mcp.space_tools import SpaceLookupMiddleware
from unique_workspace_mcp.mcp.space_tools import SpaceToolsMiddleware
from unique_workspace_mcp.mcp.transfer_routes import mount_transfer_routes
from unique_workspace_mcp.persistence import Database
from unique_workspace_mcp.persistence import Persistence
from unique_workspace_mcp.upstream import open_upstream
from unique_workspace_mcp.upstream import Upstreams
from unique_workspace_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Unique's knowledge base as a file system, and every Unique space the signed-in user can "
    "open as a subagent. Start: whoami shows who the user is, their home folder, the top "
    "folders, their spaces and whether memory is on. Private results belong in the home folder. "
    "Skills: read_skill explains how to do each kind of job well. Read the one that fits first. "
    "Search: for a question about what documents say, search. It returns passages to cite. "
    "Files: ls, tree, find and stat to look around, read_file and write_file for text, mkdir, "
    "move, copy and delete to change things, upload_file and download_file for the files "
    "themselves, list_versions and restore_version to bring back what was overwritten. A path "
    "starts at the root `/`. An id works for whatever exists already; mkdir, write_file and "
    "upload_file take a path. Spaces: each has a tool of its own, `ask_…`, whose description "
    "says what it is for; list_spaces and ask_space reach the others. A space sees nothing of "
    "this conversation, so give it all it needs. It can take minutes: run it as a background "
    "task where the client can, else call get_space_answer until it is done. Memory: read_memory "
    "and write_memory, only while the user and their company have it on. Scheduled tasks: a space "
    "works on a prompt at set times with create_scheduled_task, then pause, change or delete it."
)
_HERE = Path(__file__).parent


def create_server(
    upstream: UpstreamSettings,
    open_persistence: Callable[[], AbstractAsyncContextManager[Persistence]],
    transport: httpx2.AsyncBaseTransport | None = None,
    *,
    auth: AuthProvider | None,
    rate_limit: RateLimitSettings | None,
    links: Callable[[Database], contexts.Links],
    spaces: contexts.SpaceSettings,
) -> FastMCP:
    """Build the server. `open_persistence` opens every store, so the tests can open their own."""
    opened: list[tuple[Upstreams, contexts.Links]] = []

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncGenerator[dict[str, object]]:
        async with (
            open_upstream(upstream, transport) as upstreams,
            open_persistence() as persistence,
        ):
            transfer_links = links(persistence.database)
            entry = (upstreams, transfer_links)
            opened.append(entry)
            try:
                yield {
                    "upstreams": upstreams,
                    "links": transfer_links,
                    "spaces": contexts.SpaceDirectory(spaces),
                    "space_settings": spaces,
                }
            finally:
                opened.remove(entry)

    mcp = FastMCP(
        name="Unique Workspace MCP",
        version=version("unique-workspace-mcp"),
        instructions=INSTRUCTIONS,
        # An unexpected error, such as a database error with its SQL, reaches the client as the
        # tool's name alone. A ToolError still reaches it as raised.
        mask_error_details=True,
        # Before the observability, so a space counts as `ask_space`. The lookup comes last, so
        # the rate limit counts a call before Unique is asked.
        middleware=[
            SpaceToolsMiddleware(),
            *observability_mcp_middleware(),
            *(
                [RateLimitMiddleware(rate_limit, get_request_key=access_token_subject)]
                if rate_limit is not None
                else []
            ),
            SpaceLookupMiddleware(),
        ],
        lifespan=lifespan,
        # None serves on loopback only. `run_server` refuses anything else.
        auth=auth,
    )
    tools = FileSystemProvider(_HERE / "tools")
    assert not tools.failed_files, f"tool files failed to load: {dict(tools.failed_files)}"
    mcp.add_provider(tools)
    mcp.add_provider(SkillsDirectoryProvider(_HERE.parent / "skills"))
    mcp.add_extension(SpaceTasks(spaces, upstreams=lambda: opened[-1][0]))
    mount_transfer_routes(mcp, lambda: opened[-1])
    mount_ops_routes(mcp)
    validate_trace_declarations()
    return mcp
