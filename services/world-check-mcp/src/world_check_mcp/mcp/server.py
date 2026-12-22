# mcp-scaffold-version: 0.0.1, timestamp: 2026-10-22T06:27:45+00:00

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastmcp.server.providers import FileSystemProvider
import httpx2
from mcp_configs import ElicitationSettings
from mcp_configs import RateLimitSettings
from mcp_observability import access_token_subject
from mcp_observability import mount_ops_routes
from mcp_observability import observability_mcp_middleware
from mcp_observability import RateLimitMiddleware
from mcp_observability import validate_trace_declarations

from world_check_mcp.mcp.approval import ApprovalGate
from world_check_mcp.mcp.approval import request_state_security
from world_check_mcp.mcp.deadline import ToolDeadlineMiddleware
from world_check_mcp.persistence import Persistence
from world_check_mcp.upstream import open_upstream
from world_check_mcp.upstream import upstream_http
from world_check_mcp.upstream import upstream_tools
from world_check_mcp.upstream import UpstreamSettings
from world_check_mcp.upstream import WebApp

INSTRUCTIONS = (
    "Screens people and organizations in LSEG World-Check One and returns sanctions, PEP, "
    "and adverse-media results for KYC and third-party due diligence.\n"
    "\n"
    "Matches are candidates, not confirmed identities. Start with list_groups for a group id. "
    "A case argument takes an internal caseSystemId or an external caseId, and get_case says "
    "which one matched. screen_entity and passport_check derive a case_id from their details, "
    "so a retry after the first call saved its case is refused as already screened, and "
    "rescreen_case screens it again. Two calls at the same time are not guarded. "
    "resolve_result and verify_passport_check save a regulatory record only after the user "
    "approves it in the client. Every limit has a default and a maximum, and next_page "
    "continues a list."
)


def create_server(
    upstream: UpstreamSettings,
    open_persistence: Callable[[], AbstractAsyncContextManager[Persistence]],
    transport: httpx2.AsyncBaseTransport | None = None,
    *,
    elicitation: ElicitationSettings,
    auth: AuthProvider | None = None,
    rate_limit: RateLimitSettings | None = None,
) -> FastMCP:
    """Build the server. `open_persistence` opens every store, so the tests can open their own."""
    http = upstream_http(upstream, transport)

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncGenerator[dict[str, object]]:
        async with (
            open_upstream(http, upstream) as upstream_resource,
            open_persistence() as persistence_resource,
        ):
            yield {
                "upstream": upstream_resource,
                "web_app": WebApp(url=upstream.web_url),
                "persistence": persistence_resource,
                "approvals": ApprovalGate(
                    store=persistence_resource.store,
                    ttl_seconds=elicitation.timeout_before_cancel_seconds,
                ),
            }

    # Every signed-in user shares one LSEG service account, so one caller must not use up its
    # quota for the others.
    rate_limiting = (
        [RateLimitMiddleware(rate_limit, get_request_key=access_token_subject)]
        if rate_limit is not None
        else []
    )
    mcp = FastMCP(
        name="World Check MCP",
        version=version("world-check-mcp"),
        instructions=INSTRUCTIONS,
        # An unexpected error, such as a database error with its SQL, reaches the client as the
        # tool's name alone. A ToolError still reaches it as raised.
        mask_error_details=True,
        lifespan=lifespan,
        request_state_security=request_state_security(elicitation),
        auth=auth,
        # Outermost: the caller's access token redacted from every line, one line per tool call,
        # which replaces FastMCP's per-call lines that can quote the input, and the call metrics.
        middleware=[*observability_mcp_middleware(), *rate_limiting, ToolDeadlineMiddleware()],
    )
    mcp.add_provider(upstream_tools(http))
    tools = FileSystemProvider(Path(__file__).parent / "tools")
    assert not tools.failed_files, f"tool files failed to load: {dict(tools.failed_files)}"
    mcp.add_provider(tools)
    mount_ops_routes(mcp)
    validate_trace_declarations()
    return mcp
