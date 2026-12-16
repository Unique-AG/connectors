from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from fastmcp import FastMCP
from fastmcp.server.auth.oidc_proxy import OIDCProxy
from fastmcp.server.providers import FileSystemProvider
from fastmcp.skills.provider import SkillsDirectoryProvider
from key_value.aio.stores.memory import MemoryStore
from mcp_configs import ElicitationSettings
from mcp_elicitation import create_request_state_security
from mcp_elicitation import Elicitation

from space_config_mcp.mcp.auth import build_auth
from space_config_mcp.mcp.auth.settings import AuthSettings
from space_config_mcp.persistence import open_persistence
from space_config_mcp.persistence import PersistenceSettings
from space_config_mcp.upstream import open_upstream
from space_config_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Read and update Unique AI space and module configuration. This server also serves an MCP "
    "resource, skill://unique-space-config-mcp/SKILL.md, on reading before writing, what asks "
    "the user, previewing and undoing a change, and showing an app in the side panel. List and "
    "read it before your first change if your client supports MCP resources: it is not loaded "
    "automatically."
)


def create_server(
    upstream: UpstreamSettings,
    persistence: PersistenceSettings,
    auth_settings: AuthSettings | None = None,
    *,
    elicitation: ElicitationSettings,
) -> FastMCP:
    oidc_proxy: OIDCProxy | None = build_auth(auth_settings) if auth_settings is not None else None
    # In memory: an answer on 2026-07-28 returns to the process that asked, so one replica or
    # sticky sessions. A client on 2025-11-25 is asked on the open call, so one process too.
    elicitation_resource = Elicitation(elicitation, store=MemoryStore())

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncGenerator[dict[str, object]]:
        async with (
            open_upstream(upstream) as upstream_resource,
            open_persistence(persistence) as persistence_resource,
        ):
            yield {
                "upstream": upstream_resource,
                "persistence": persistence_resource,
                "elicitation": elicitation_resource,
            }

    mcp = FastMCP(
        name="Space Config MCP",
        version=version("space-config-mcp"),
        instructions=INSTRUCTIONS,
        auth=oidc_proxy,
        mask_error_details=True,
        lifespan=lifespan,
        request_state_security=create_request_state_security(elicitation),
    )
    tools = FileSystemProvider(Path(__file__).parent / "tools")
    assert not tools.failed_files, f"tool files failed to load: {dict(tools.failed_files)}"
    mcp.add_provider(tools)
    mcp.add_provider(SkillsDirectoryProvider(Path(__file__).parent.parent / "skills"))
    return mcp
