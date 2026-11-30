# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

"""The SEC's EDGAR APIs and archives, through a client of our own."""

from edgar_mcp.upstream.client import open_upstream
from edgar_mcp.upstream.client import Upstream
from edgar_mcp.upstream.client import UpstreamError
from edgar_mcp.upstream.settings import SecRetrySettings
from edgar_mcp.upstream.settings import UpstreamSettings

__all__ = [
    "SecRetrySettings",
    "Upstream",
    "UpstreamError",
    "UpstreamSettings",
    "open_upstream",
]
