from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx2
from mcp_configs import RetrySettings
from mcp_openapi.retry import RetryAfterPolicy

from swiss_registry_mcp.upstream.http import open_http
from swiss_registry_mcp.upstream.settings import UpstreamSettings
from swiss_registry_mcp.upstream.shab import ShabClient
from swiss_registry_mcp.upstream.shab_archive import ShabArchiveClient
from swiss_registry_mcp.upstream.zefix import ZefixClient


class Upstream:
    """The three public APIs this MCP fronts: Zefix, the commercial register, SHAB, the gazette
    that publishes its notices, and the SHAB archive on shab.ch, which holds the older ones.
    """

    def __init__(
        self, *, zefix: ZefixClient, shab: ShabClient, shab_archive: ShabArchiveClient
    ) -> None:
        self.zefix: ZefixClient = zefix
        self.shab: ShabClient = shab
        self.shab_archive: ShabArchiveClient = shab_archive


@asynccontextmanager
async def open_upstream(
    settings: UpstreamSettings,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncGenerator[Upstream]:
    zefix, shab = settings.zefix, settings.shab
    shab_policy = _policy(shab.retry)
    async with (
        open_http(zefix.api_url, zefix.timeout_seconds, transport) as zefix_http,
        open_http(shab.api_url, shab.timeout_seconds, transport) as shab_http,
        open_http(shab.archive_api_url, shab.timeout_seconds, transport) as archive_http,
    ):
        yield Upstream(
            zefix=ZefixClient(zefix_http, _policy(zefix.retry), zefix.total_timeout_seconds),
            shab=ShabClient(shab_http, shab_policy, shab.total_timeout_seconds),
            shab_archive=ShabArchiveClient(archive_http, shab_policy, shab.total_timeout_seconds),
        )


def _policy(retry: RetrySettings) -> RetryAfterPolicy:
    return RetryAfterPolicy(
        max_attempts=retry.max_attempts,
        max_wait_seconds=retry.max_wait_seconds,
        statuses=retry.statuses,
    )
