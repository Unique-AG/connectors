from typing import override

from fastmcp.server.http import HostOriginGuardMiddleware
from mcp_configs import LoggingSettings
from mcp_observability import (
    SecretRedaction,
    configure_observability,
    observability_http_middleware,
)
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.types import Receive, Scope, Send

from tiingo_mcp.server import create_server
from tiingo_mcp.settings import Settings

OPS_PATHS = frozenset({"/probe", "/health", "/metrics"})


class _OpsExemptGuard(HostOriginGuardMiddleware):
    """FastMCP's Host/Origin guard, except for the ops routes that probes call by container IP."""

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] in OPS_PATHS:
            await self.app(scope, receive, send)
        else:
            await super().__call__(scope, receive, send)


def host_origin_guard(settings: Settings, origins: list[str]) -> Middleware:
    return Middleware(
        _OpsExemptGuard,
        allowed_hosts=settings.allowed_hosts,
        allowed_origins=[settings.base_url, *origins],
        mode="strict",
    )


def main() -> None:
    # BaseSettings loads these required credentials from the environment at runtime.
    settings = Settings()  # pyright: ignore[reportCallIssue]
    # Before anything logs. Tracing reads its settings (OTEL_*) from the environment.
    configure_observability(
        service_name="tiingo-mcp",
        own_loggers=("tiingo_mcp",),
        logging=LoggingSettings(),
        redaction=SecretRedaction(secrets=settings.secret_values()),
    )
    origins = [str(url).rstrip("/") for url in settings.mcp_allowed_origins]
    mcp = create_server(settings)
    mcp.run(
        transport="streamable-http",
        host=settings.host,
        port=settings.port,
        path="/mcp",
        # Tools keep no per-session state and use no server-to-client requests.
        stateless_http=True,
        # FastMCP's own guard would also cover the ops routes, so _OpsExemptGuard replaces it.
        host_origin_protection=False,
        middleware=[
            # First: the request id, the bearer token redacted from every line, and the
            # HTTP metrics.
            *observability_http_middleware(),
            host_origin_guard(settings, origins),
            Middleware(
                CORSMiddleware,
                allow_origins=origins,
                allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
                allow_headers=[
                    "Authorization",
                    "Content-Type",
                    "Mcp-Protocol-Version",
                    "Mcp-Session-Id",
                ],
                expose_headers=["WWW-Authenticate", "Mcp-Session-Id"],
            ),
        ],
        # `None`, not `{}`: uvicorn's default config puts its lines on plain-text handlers.
        uvicorn_config={"access_log": False, "log_config": None},
    )


if __name__ == "__main__":
    main()
