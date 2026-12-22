# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from importlib.metadata import version
import logging
from pathlib import Path

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastmcp.server.providers import FileSystemProvider
from fastmcp.server.providers import Provider
import httpx2
from mcp_configs import RateLimitSettings
from mcp_observability import access_token_subject
from mcp_observability import mount_ops_routes
from mcp_observability import observability_mcp_middleware
from mcp_observability import RateLimitMiddleware
from mcp_observability import validate_trace_declarations
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from edgar_mcp import contexts
from edgar_mcp.mcp.middleware import CallDeadlineMiddleware
from edgar_mcp.mcp.settings import ToolsSettings
from edgar_mcp.persistence import cull_expired_entries_periodically
from edgar_mcp.persistence import database_answers
from edgar_mcp.persistence import open_persistence
from edgar_mcp.persistence import Persistence
from edgar_mcp.upstream import open_upstream
from edgar_mcp.upstream import UpstreamSettings

INSTRUCTIONS = (
    "Answers questions about US public companies from SEC EDGAR: who a company is, what it "
    "filed, its reported financials, what a filing says, and who owns it. Every record "
    "taken from a filing links to that filing on sec.gov."
)
_CULL_EVERY_SECONDS = 15 * 60
_LOGGER = logging.getLogger(__name__)
TOOLS_FOLDER = Path(__file__).parent / "tools"


def create_server(
    upstream: UpstreamSettings,
    persistence: Persistence,
    transport: httpx2.AsyncBaseTransport | None = None,
    *,
    tools: ToolsSettings,
    company_facts: contexts.CompanyFactsSettings,
    auth: AuthProvider | None = None,
    rate_limit: RateLimitSettings | None = None,
) -> FastMCP:
    """Build the server. The tests pass their own `persistence` and `transport`."""
    provider = FileSystemProvider(TOOLS_FOLDER)
    assert not provider.failed_files, f"tool files failed to load: {dict(provider.failed_files)}"

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncGenerator[dict[str, object]]:
        await _warn_of_unknown_tools(provider, tools.tools)
        async with (
            open_persistence(persistence),
            open_upstream(
                upstream, transport, cache=persistence.response_cache, pacer=persistence.pacer
            ) as upstream_resource,
            asyncio.TaskGroup() as background,
        ):
            recent_filers = contexts.RecentFilers()
            tasks = [
                background.create_task(
                    cull_expired_entries_periodically(persistence, every=_CULL_EVERY_SECONDS)
                ),
                background.create_task(
                    contexts.keep_company_facts_loaded(
                        upstream=upstream_resource, persistence=persistence, settings=company_facts
                    )
                ),
            ]
            if company_facts.same_day_enabled:
                tasks.append(
                    background.create_task(
                        contexts.keep_recent_filers(
                            recent_filers,
                            upstream=upstream_resource,
                            persistence=persistence,
                            settings=company_facts,
                        )
                    )
                )
            try:
                yield {
                    "upstream": upstream_resource,
                    "persistence": persistence,
                    "recent_filers": recent_filers,
                }
            finally:
                for task in tasks:
                    task.cancel()

    # Every signed-in user shares the deployment's one SEC budget, which one caller's agent in a
    # loop must not use up for the others.
    rate_limiting = (
        [RateLimitMiddleware(rate_limit, get_request_key=access_token_subject)]
        if rate_limit is not None
        else []
    )
    mcp = FastMCP(
        name="EDGAR MCP",
        version=version("edgar-mcp"),
        instructions=INSTRUCTIONS,
        # An unexpected error, such as a database error with its SQL, reaches the client as the
        # tool's name alone. A ToolError still reaches it as raised.
        mask_error_details=True,
        lifespan=lifespan,
        auth=auth,
        # Outermost: the caller's access token redacted from every line, one line per tool call,
        # which replaces FastMCP's per-call lines that can quote the input, and the call metrics.
        middleware=[*observability_mcp_middleware(), *rate_limiting, CallDeadlineMiddleware()],
    )
    # A tool MCP_TOOLS leaves out is never listed, so an environment enables a tool only once
    # its checks pass there.
    mcp.add_provider(provider.enable(names=set(tools.tools), components={"tool"}, only=True))

    @mcp.custom_route("/ready", methods=["GET"])
    async def ready(_: Request) -> PlainTextResponse:
        if await database_answers(persistence):
            return PlainTextResponse("ready")
        return PlainTextResponse("database unavailable", status_code=503)

    mount_ops_routes(mcp)
    validate_trace_declarations()
    return mcp


async def _warn_of_unknown_tools(provider: Provider, enabled: frozenset[str]) -> None:
    """A name in MCP_TOOLS that no tool has, such as a typo, would otherwise hide that tool
    without a word.
    """
    if unknown := sorted(enabled - {tool.name for tool in await provider.list_tools()}):
        _LOGGER.warning("MCP_TOOLS names tools this server does not have", extra={"tools": unknown})
