# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import httpx2
from mcp_openapi.openapi import load_spec
from mcp_openapi.retry import RetryAfterPolicy
from mcp_openapi.upstream import OperationClient

from referrals_mcp.upstream.settings import UpstreamSettings

# The name the contexts and tools import the client by, kept the same in every MCP whatever
# the client is. It is an alias, not an abstraction: its API is the client's own.
Upstream = OperationClient
SPEC = load_spec((Path(__file__).parent / "openapi.yml").read_text())
# unique-api answers each request at the version it names, so name the one the spec describes.
_API_VERSION = str(cast(dict[str, object], SPEC["info"])["version"])


class Upstreams:
    """A client per Unique user, opened on first use: every call of a job goes as the user it
    leased, a user since taken out of the pool too.
    """

    def __init__(
        self, settings: UpstreamSettings, transport: httpx2.AsyncBaseTransport | None
    ) -> None:
        self._settings: UpstreamSettings = settings
        self._transport: httpx2.AsyncBaseTransport | None = transport
        self._policy: RetryAfterPolicy = RetryAfterPolicy(
            max_attempts=settings.retry.max_attempts,
            max_wait_seconds=settings.retry.max_wait_seconds,
            statuses=settings.retry.statuses,
        )
        self._https: dict[str, httpx2.AsyncClient] = {}
        self._clients: dict[str, Upstream] = {}

    @property
    def pool(self) -> list[str]:
        """The users new jobs run as."""
        return list(self._settings.user_ids)

    @property
    def longest_call_seconds(self) -> float:
        """How long one call may take with its retries: every try timing out, and the longest
        wait between them.
        """
        retry = self._settings.retry
        return (
            retry.max_attempts * self._settings.timeout_seconds
            + (retry.max_attempts - 1) * retry.max_wait_seconds
        )

    def of(self, user_id: str) -> Upstream:
        client = self._clients.get(user_id)
        if client is None:
            http = self._https[user_id] = self._http(user_id)
            client = self._clients[user_id] = Upstream(SPEC, http, retry_policy=self._policy)
        return client

    async def aclose(self) -> None:
        for http in self._https.values():
            await http.aclose()

    def _http(self, user_id: str) -> httpx2.AsyncClient:
        settings = self._settings
        # Trusted inside the cluster; the gateway also checks the app key. Never `x-service-id`:
        # the space routes refuse it.
        headers = {
            "x-company-id": settings.company_id,
            "x-user-id": user_id,
            "x-api-version": _API_VERSION,
            "Accept": "application/json",
        }
        if settings.api_key is not None and settings.app_id is not None:
            headers["Authorization"] = f"Bearer {settings.api_key.get_secret_value()}"
            headers["x-app-id"] = settings.app_id
        return httpx2.AsyncClient(
            base_url=str(settings.api_url).rstrip("/"),
            timeout=settings.timeout_seconds,
            transport=self._transport,
            headers=headers,
        )


@asynccontextmanager
async def open_upstream(
    settings: UpstreamSettings,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncGenerator[Upstreams]:
    upstreams = Upstreams(settings, transport)
    try:
        yield upstreams
    finally:
        await upstreams.aclose()
