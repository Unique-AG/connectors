# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

from typing import ClassVar, Literal, TypedDict

from fastmcp import FastMCP
from fastmcp.server.http import StarletteWithLifespan
from mcp_configs import ServerSettings
from mcp_configs import shared_config
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict
from starlette.middleware import Middleware

from morningstar_mcp.mcp.middleware import http_middleware


class SessionSettings(BaseSettings):
    """MCP_STATEFUL_HTTP keeps a session per client, in the memory of the pod it started on, so
    Morningstar's MCP server can ask the user for input in the middle of a tool call. Run one
    replica with it: a request that reaches another pod finds no session.
    """

    model_config: ClassVar[SettingsConfigDict] = shared_config("MCP_")

    stateful_http: bool = False


def run_server(mcp: FastMCP, settings: ServerSettings, *, stateful: bool = False) -> None:
    """Serves `mcp` over streamable HTTP at `/mcp`, behind `http_middleware`.

    A server without an auth provider only binds to loopback: every tool would otherwise answer
    anyone who reaches the pod, with the MCP's own upstream credentials and storage.
    """
    if mcp.auth is None and not settings.binds_to_loopback:
        raise RuntimeError(
            f"{mcp.name} has no auth provider, so it only serves on loopback, not on "
            f"HOST={settings.host}. Pass one to FastMCP(auth=...) to serve beyond this machine."
        )
    mcp.run(
        transport="streamable-http",
        host=settings.host,
        port=settings.port,
        # `None`, not `{}`: uvicorn's default config puts its lines on plain-text handlers.
        uvicorn_config={"access_log": False, "log_config": None},
        **_http_options(mcp, settings, stateful=stateful),
    )


def http_app(
    mcp: FastMCP, settings: ServerSettings, *, stateful: bool = False
) -> StarletteWithLifespan:
    """The app `run_server` serves, for tests."""
    return mcp.http_app(
        transport="streamable-http", **_http_options(mcp, settings, stateful=stateful)
    )


class _HttpOptions(TypedDict):
    path: str
    stateless_http: bool
    host_origin_protection: Literal[False]
    middleware: list[Middleware]


def _http_options(mcp: FastMCP, settings: ServerSettings, *, stateful: bool) -> _HttpOptions:
    return {
        "path": "/mcp",
        # Without a session, the server cannot ask the client anything during a call, so an
        # elicitation from Morningstar's MCP server fails.
        "stateless_http": not stateful,
        # The guard in http_middleware replaces it, so the ops routes can skip it.
        "host_origin_protection": False,
        "middleware": http_middleware(mcp, settings),
    }
