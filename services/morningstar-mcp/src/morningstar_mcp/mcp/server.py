# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from contextlib import asynccontextmanager
from contextlib import suppress
from functools import partial
from importlib.metadata import version
import logging
from pathlib import Path
from typing import NoReturn, override

from fastmcp import FastMCP
from fastmcp.prompts import Prompt
from fastmcp.resources import Resource
from fastmcp.resources import ResourceTemplate
from fastmcp.server.providers import FileSystemProvider
from fastmcp.server.providers.proxy import ProxyProvider
from fastmcp.tools import Tool
from fastmcp.utilities.versions import VersionSpec
import httpx2
from mcp.shared.exceptions import MCPError
from mcp_configs import RateLimitSettings
from mcp_observability import access_token_subject
from mcp_observability import mount_ops_routes
from mcp_observability import observability_mcp_middleware
from mcp_observability import RateLimitMiddleware
from mcp_observability import validate_trace_declarations
import mcp_types as mt

from morningstar_mcp.mcp.auth import AuthSettings
from morningstar_mcp.mcp.auth import caller_request
from morningstar_mcp.mcp.auth import CallerTokenMiddleware
from morningstar_mcp.mcp.auth import CredentialsAuthProvider
from morningstar_mcp.mcp.auth import has_caller
from morningstar_mcp.mcp.auth import UpstreamTokens
from morningstar_mcp.persistence import Persistence
from morningstar_mcp.shared import AuthStore
from morningstar_mcp.shared import UpstreamCredentials
from morningstar_mcp.shared import UpstreamToken
from morningstar_mcp.upstream import open_upstream
from morningstar_mcp.upstream import ProxiedClient
from morningstar_mcp.upstream import Upstream
from morningstar_mcp.upstream import UpstreamSettings

# How often what can no longer be used is deleted, and users a new key or setting signed out are.
PURGE_EVERY_SECONDS = 5 * 60
_LOGGER = logging.getLogger(__name__)

INSTRUCTIONS = (
    "Gives each user Morningstar's MCP tools, signed in with their own Morningstar account."
)


def create_server(
    upstream: UpstreamSettings,
    open_persistence: Callable[[], AbstractAsyncContextManager[Persistence]],
    transport: httpx2.AsyncBaseTransport | None = None,
    *,
    auth: AuthSettings,
    rate_limit: RateLimitSettings | None,
    base_url: str,
) -> FastMCP:
    """Build the server. `open_persistence` opens every store, so the tests can open their own.

    Users sign in at `base_url` with their Morningstar account, and the server serves
    Morningstar's MCP tools as its own: each call is proxied with the token of the user it acts
    for, on a session of its own.
    """
    opened: list[tuple[Upstream, Persistence]] = []

    def opened_upstream() -> Upstream:
        assert opened, "the server lifespan opens the upstream before the first request"
        return opened[-1][0]

    def auth_store() -> AuthStore:
        assert opened, "the server lifespan opens the store before the first request"
        return opened[-1][1].auth

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncGenerator[dict[str, object]]:
        async with (
            open_upstream(upstream, transport) as upstream_resource,
            open_persistence() as persistence_resource,
        ):
            resources = (upstream_resource, persistence_resource)
            opened.append(resources)
            # Before serving, and it must succeed: a user a new key or setting signs out gets the
            # 401 at once, and no kept password outlives MCP_AUTH_STORE_PASSWORD=false.
            await sign_in.purge()
            purging = asyncio.create_task(_purge_every(PURGE_EVERY_SECONDS, sign_in.purge))
            try:
                yield {"upstream": upstream_resource, "persistence": persistence_resource}
            finally:
                purging.cancel()
                with suppress(asyncio.CancelledError):
                    await purging
                opened.remove(resources)

    async def fetch_token(credentials: UpstreamCredentials) -> UpstreamToken | None:
        return await opened_upstream().fetch_token(credentials)

    tokens = UpstreamTokens(auth_store, fetch_token, store_password=auth.store_password)
    sign_in = CredentialsAuthProvider(
        base_url=base_url, settings=auth, store=auth_store, upstream=opened_upstream, tokens=tokens
    )

    def morningstar() -> ProxiedClient:
        request = caller_request()
        return opened_upstream().mcp_client(
            request.token,
            renew=partial(tokens.refused, request.subject),
            sign_out=partial(tokens.lost_access, request.subject),
        )

    mcp = FastMCP(
        name="Morningstar MCP",
        version=version("morningstar-mcp"),
        instructions=INSTRUCTIONS,
        # An unexpected error, such as a database error with its SQL, reaches the client as the
        # tool's name alone. A ToolError still reaches it as raised.
        mask_error_details=True,
        # Outermost: the caller's access token redacted from every line, one line per tool call,
        # which replaces FastMCP's per-call lines that can quote the input, and the call metrics.
        middleware=[
            *observability_mcp_middleware(),
            *(
                [RateLimitMiddleware(rate_limit, get_request_key=access_token_subject)]
                if rate_limit is not None
                else []
            ),
            CallerTokenMiddleware(tokens),
        ],
        lifespan=lifespan,
        auth=sign_in,
    )
    # A provider that fails to list would otherwise be dropped with a warning that quotes its
    # error, and the client would see no tools rather than the failure.
    mcp.provider_error_strategy = "raise"
    mcp.add_provider(_MorningstarProxy(morningstar))
    tools = FileSystemProvider(Path(__file__).parent / "tools")
    assert not tools.failed_files, f"tool files failed to load: {dict(tools.failed_files)}"
    mcp.add_provider(tools)
    mount_ops_routes(mcp)
    validate_trace_declarations()
    return mcp


class _MorningstarProxy(ProxyProvider):
    """Morningstar's tools, resources and prompts. A request that acts for nobody, such as an
    in-process client's, gets none of them. A list that fails reaches the client in words of
    our own: Morningstar's error text can name the user.
    """

    @override
    async def _list_tools(self) -> Sequence[Tool]:
        return await _listed("tools", super()._list_tools)

    @override
    async def _get_tool(self, name: str, version: VersionSpec | None = None) -> Tool | None:
        return await super()._get_tool(name, version) if has_caller() else None

    @override
    async def _get_tool_by_hash(self, tool_hash: str, tool_name: str) -> Tool | None:
        return await super()._get_tool_by_hash(tool_hash, tool_name) if has_caller() else None

    @override
    async def _list_resources(self) -> Sequence[Resource]:
        return await _listed("resources", super()._list_resources)

    @override
    async def _get_resource(self, uri: str, version: VersionSpec | None = None) -> Resource | None:
        return await super()._get_resource(uri, version) if has_caller() else None

    @override
    async def _list_resource_templates(self) -> Sequence[ResourceTemplate]:
        return await _listed("resource templates", super()._list_resource_templates)

    @override
    async def _get_resource_template(
        self, uri: str, version: VersionSpec | None = None
    ) -> ResourceTemplate | None:
        return await super()._get_resource_template(uri, version) if has_caller() else None

    @override
    async def _list_prompts(self) -> Sequence[Prompt]:
        return await _listed("prompts", super()._list_prompts)

    @override
    async def _get_prompt(self, name: str, version: VersionSpec | None = None) -> Prompt | None:
        return await super()._get_prompt(name, version) if has_caller() else None


async def _listed[T](what: str, listing: Callable[[], Awaitable[Sequence[T]]]) -> Sequence[T]:
    if not has_caller():
        return []
    try:
        return await listing()
    except Exception:
        _LOGGER.warning("Morningstar's MCP server could not list its %s", what, exc_info=True)
        raise MCPError(
            code=mt.INTERNAL_ERROR,
            message=f"Morningstar's MCP server could not list its {what}. Try again.",
        ) from None


async def _purge_every(seconds: float, purge: Callable[[], Awaitable[None]]) -> NoReturn:
    while True:
        await asyncio.sleep(seconds)
        await _purge(purge)


async def _purge(purge: Callable[[], Awaitable[None]]) -> None:
    try:
        await purge()
    except Exception:
        # The next run tries again, but until one succeeds no user a new key or setting signs
        # out is signed out.
        _LOGGER.exception("Purging expired sign-ins failed")
