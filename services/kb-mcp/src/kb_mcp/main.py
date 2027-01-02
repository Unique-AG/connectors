import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import override

from dotenv import load_dotenv
from fastmcp import FastMCP
from fastmcp.server.providers import FileSystemProvider
from fastmcp.server.providers.base import Provider
from fastmcp.server.providers.skills import SkillsDirectoryProvider
from mcp_configs import ElicitationSettings, LoggingSettings, RateLimitSettings
from mcp_elicitation import create_request_state_security
from mcp_files import FilesExtension
from mcp_observability import (
    RateLimitMiddleware,
    SecretRedaction,
    access_token_subject,
    configure_observability,
    mount_ops_routes,
    observability_http_middleware,
    observability_mcp_middleware,
)
from starlette.middleware import Middleware
from unique_toolkit.monitoring.memory import start_memory_trimmer

from kb_mcp.auth import build_auth
from kb_mcp.common.references import (
    SERVER_INSTRUCTIONS_CITATION_GUIDANCE,
    SERVER_INSTRUCTIONS_SKILL_POINTER,
)
from kb_mcp.common.tree_cache import expire_idle_trees_loop
from kb_mcp.favicon import add_favicon_route
from kb_mcp.health import PoolHealthMiddleware
from kb_mcp.http_client import install_pooled_http_client
from kb_mcp.server_icons import SERVER_ICONS
from kb_mcp.settings import ENV_FILE, Settings, get_settings

_LOGGER = logging.getLogger(__name__)


class _DowngradeMemoryTrimNoise(logging.Filter):
    """Relabel the per-cycle "[MEMORY-TRIM:...]" log as DEBUG; other records on
    this logger (warnings, exceptions, the SIGTERM notice) pass through."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str) and record.msg.startswith("[MEMORY-TRIM:%s]"):
            record.levelno = logging.DEBUG
            record.levelname = logging.getLevelName(logging.DEBUG)
        return True


# What unique-kb-mcp/SKILL.md documents, not "every tool that exists" —
# a future tool the skill never mentions must not gate it.
_SKILL_REQUIRED_TOOLS = frozenset(
    {"content_tree", "content_metadata", "search", "read_file"}
)


def skill_tools_fully_enabled(settings: Settings) -> bool:
    """A narrower KB_MCP_ENABLED_TOOLS allowlist would advertise a skill
    naming tools not on tools/list."""
    return _SKILL_REQUIRED_TOOLS <= settings.enabled_tools


def server_instructions(skill_available: bool) -> str:
    """Point at the skill resource only if it's actually being served."""
    if not skill_available:
        return SERVER_INSTRUCTIONS_CITATION_GUIDANCE
    return f"{SERVER_INSTRUCTIONS_CITATION_GUIDANCE}\n\n{SERVER_INSTRUCTIONS_SKILL_POINTER}"


def add_files_extension(mcp: FastMCP, settings: Settings) -> None:
    if "upload_file" in settings.enabled_tools:
        assert settings.file_stream_url is not None
        mcp.add_extension(FilesExtension(settings.file_stream_url))


def apply_enabled_tools(mcp: FastMCP, settings: Settings) -> None:
    hidden = settings.disabled_tool_names()
    if hidden:
        mcp.disable(names=set(hidden), components={"tool"})
    _LOGGER.info(
        "MCP tools enabled: %s",
        ",".join(sorted(settings.enabled_tools)),
    )


@asynccontextmanager
async def tree_cache_expire_lifespan(_mcp: FastMCP) -> AsyncIterator[None]:
    """TTLCache is lazy; this drops idle trees on the event loop, then trims."""
    task = asyncio.create_task(
        expire_idle_trees_loop(),
        name="tree-cache-expire",
    )
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def main() -> None:
    # unique_toolkit and the tracing setup read os.environ directly.
    # None would make load_dotenv fall back to searching for any .env.
    if ENV_FILE is not None:
        load_dotenv(ENV_FILE, override=False)

    settings = get_settings()
    # Tracing is opt-in via OTEL_* (e.g. OTEL_TRACES_EXPORTER=console locally).
    configure_observability(
        service_name="kb-mcp",
        own_loggers=("kb_mcp",),
        logging=LoggingSettings(),
        redaction=SecretRedaction(secrets=settings.secret_values()),
    )
    logging.getLogger("unique_toolkit.monitoring.memory").addFilter(
        _DowngradeMemoryTrimNoise()
    )
    start_memory_trimmer()
    # Before FastMCP(...): that imports the tool modules, and unique_sdk pins
    # whichever client exists the first time anything issues a request.
    install_pooled_http_client(settings)

    oidc_proxy = build_auth(settings)

    skill_available = skill_tools_fully_enabled(settings)
    providers: list[Provider] = [FileSystemProvider(Path(__file__).parent / "tools")]
    if skill_available:
        providers.append(SkillsDirectoryProvider(Path(__file__).parent / "skills"))

    mcp = FastMCP(
        "Unique Knowledge Base Search MCP",
        instructions=server_instructions(skill_available),
        icons=SERVER_ICONS,
        auth=oidc_proxy,
        providers=providers,
        lifespan=tree_cache_expire_lifespan,
        # Outermost: the caller's access token redacted from every line, one line per
        # tool call, which replaces FastMCP's per-call lines that can quote the input, and
        # the call metrics.
        middleware=[
            *observability_mcp_middleware(),
            RateLimitMiddleware(
                RateLimitSettings(), get_request_key=access_token_subject
            ),
        ],
        mask_error_details=True,
        request_state_security=create_request_state_security(ElicitationSettings()),
    )
    apply_enabled_tools(mcp, settings)
    add_files_extension(mcp, settings)
    add_favicon_route(mcp)
    mount_ops_routes(mcp)

    # No CORS: /mcp is server-side and OAuth redirects are top-level navigation.
    middleware = [
        # First: the request id, the bearer token redacted from every line logged below it,
        # and the HTTP metrics, which leave /probe out.
        *observability_http_middleware(),
        # Answers /probe from the pool's health, before the route behind it.
        Middleware(PoolHealthMiddleware),
    ]

    # No allowed_hosts: the DNS-rebinding guard is off by default in FastMCP
    # 3.4.x, so passing it alone does nothing.
    mcp.run(
        transport=settings.transport_scheme,
        host=settings.local_base_url.host,
        port=settings.local_base_url.port,
        middleware=middleware,
        # `None`, not `{}`: uvicorn's default config puts its lines on plain-text handlers, out
        # of the JSON stream and its redaction.
        uvicorn_config={"access_log": False, "log_config": None},
    )


if __name__ == "__main__":
    main()
