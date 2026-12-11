# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import httpx2
from mcp_openapi.openapi import load_spec
from mcp_openapi.retry import RetryAfterPolicy
from mcp_openapi.upstream import OperationClient

from public_sources_mcp.upstream.settings import UpstreamSettings

# The name the contexts and tools import the client by, kept the same in every MCP whatever
# the client is. It is an alias, not an abstraction: its API is the client's own.
Upstream = OperationClient

SPEC = load_spec((Path(__file__).parent / "openapi.yml").read_text())
# unique-api answers each request at the version it names, so name the one the spec describes.
_API_VERSION = str(cast(dict[str, object], SPEC["info"])["version"])


@asynccontextmanager
async def open_upstream(
    settings: UpstreamSettings,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncGenerator[Upstream]:
    retry = settings.retry
    policy = RetryAfterPolicy(
        max_attempts=retry.max_attempts,
        max_wait_seconds=retry.max_wait_seconds,
        statuses=retry.statuses,
    )
    # Trusted inside the cluster; the gateway also checks the app key. Never `x-service-id`: the
    # space routes refuse it.
    headers = {
        "x-company-id": settings.company_id,
        "x-user-id": settings.user_id,
        "x-api-version": _API_VERSION,
        "Accept": "application/json",
    }
    if settings.api_key is not None and settings.app_id is not None:
        headers["Authorization"] = f"Bearer {settings.api_key.get_secret_value()}"
        headers["x-app-id"] = settings.app_id
    async with httpx2.AsyncClient(
        base_url=str(settings.api_url).rstrip("/"),
        timeout=settings.timeout_seconds,
        transport=transport,
        headers=headers,
    ) as http:
        yield Upstream(SPEC, http, retry_policy=policy)
