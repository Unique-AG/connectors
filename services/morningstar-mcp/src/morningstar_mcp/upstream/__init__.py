# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00

"""Morningstar: the token endpoint that swaps a user's username and password for a bearer
token, and the MCP server this MCP proxies, which takes it.
"""

from morningstar_mcp.upstream.client import open_upstream
from morningstar_mcp.upstream.client import ProxiedClient
from morningstar_mcp.upstream.client import TOKEN_SECONDS
from morningstar_mcp.upstream.client import Upstream
from morningstar_mcp.upstream.client import UpstreamError
from morningstar_mcp.upstream.client import UpstreamUnavailableError
from morningstar_mcp.upstream.settings import UpstreamSettings

__all__ = [
    "TOKEN_SECONDS",
    "ProxiedClient",
    "Upstream",
    "UpstreamError",
    "UpstreamSettings",
    "UpstreamUnavailableError",
    "open_upstream",
]
