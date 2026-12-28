import asyncio
from collections.abc import AsyncGenerator, AsyncIterable, Mapping
from contextlib import asynccontextmanager
from http import HTTPStatus
from http.cookiejar import CookieJar
from http.cookiejar import DefaultCookiePolicy
import logging
import math
import re
from typing import cast, Literal

from fastmcp.exceptions import ToolError
import httpx2
from mcp_openapi.retry import RetryAfterPolicy
from mcp_openapi.retry import RetryPolicy
from pydantic import TypeAdapter
from pydantic import ValidationError
from pydantic_core import to_json

from unique_workspace_mcp.upstream.models import EvaluatedFlags
from unique_workspace_mcp.upstream.models import GraphQLAnswer
from unique_workspace_mcp.upstream.models import UniqueUser
from unique_workspace_mcp.upstream.settings import UpstreamSettings

_LOGGER = logging.getLogger(__name__)
# unique-api answers each request at the version it names.
_API_VERSION = "2026-03-01"
# An id a client made up must not reach another route, such as `../space`.
_PATH = re.compile(r"(/[A-Za-z0-9_-]+)+")
_GRAPHQL = TypeAdapter(GraphQLAnswer)
_FLAGS = TypeAdapter(EvaluatedFlags)
_FLAGS_QUERY = "query EvaluateFlags { evaluateFlags { key enabled } }"
_PREPARING_ATTEMPTS = 10
_PREPARING_WAIT_SECONDS = 3.0
_LONGEST_PREPARING_WAIT_SECONDS = 15.0


class UpstreamError(ToolError):
    """The upstream failed, or its body does not fit the model. It reaches the MCP client."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code: int | None = status_code

    @property
    def is_lasting(self) -> bool:
        """Whether asking again gives the same answer. The retries are over by then."""
        return (
            self.status_code is not None
            and self.status_code < 500
            and self.status_code != HTTPStatus.TOO_MANY_REQUESTS
        )


class Upstream:
    """unique-api as one user, whose permissions Unique applies to every call.

    Each request is retried by `retry_policy`. The HTTP client is shared by every user, so the
    user is named on each request and never on the client.
    """

    def __init__(
        self,
        settings: UpstreamSettings,
        http: httpx2.AsyncClient,
        retry_policy: RetryPolicy,
        *,
        user: UniqueUser,
        headers: Mapping[str, str],
    ) -> None:
        self._settings: UpstreamSettings = settings
        self._http: httpx2.AsyncClient = http
        self._retry_policy: RetryPolicy = retry_policy
        self._headers: Mapping[str, str] = headers
        self.user: UniqueUser = user

    async def request[T](
        self,
        method: str,
        path: str,
        adapter: TypeAdapter[T],
        *,
        params: Mapping[str, str | int | float | bool] | None = None,
        json: object = None,
    ) -> T:
        """Sends `method` to `path` and parses the JSON body with `adapter`.

        `path` is relative to the base URL, which keeps the user's headers on it. Anything else is
        a ValueError. An error status, a transport error or a body that does not fit `adapter` is
        an UpstreamError.
        """
        request = self._http.build_request(
            method, _checked(path), params=params, json=json, headers=self._headers
        )
        return _parsed(await self._send(request), adapter)

    @property
    def has_user_settings(self) -> bool:
        return None not in (self._settings.user_settings_url, self._settings.feature_flags_url)

    async def flag_is_on(self, key: str) -> bool | None:
        """Whether a feature is on for the user's company. None when this server is not told."""
        if self._settings.feature_flags_url is None:
            return None
        flags = await self.query("flags", _FLAGS_QUERY, _FLAGS)
        return any(flag.key == key and flag.enabled for flag in flags.evaluate_flags)

    async def query[T](
        self,
        service: Literal["users", "flags"],
        document: str,
        adapter: TypeAdapter[T],
        *,
        variables: Mapping[str, str] | None = None,
    ) -> T:
        """Asks a GraphQL service of Unique what unique-api does not tell, and parses `data`."""
        url = {"users": self._settings.user_settings_url, "flags": self._settings.feature_flags_url}
        address = url[service]
        if address is None:
            raise UpstreamError(f"This server is not connected to Unique's {service} service.")
        request = self._http.build_request(
            "POST",
            str(address),
            json={"query": document, "variables": dict(variables or {})},
            headers=self._headers,
        )
        answer = _parsed(await self._send(request), _GRAPHQL)
        if answer.errors or answer.data is None:
            _LOGGER.warning("Unique's GraphQL service refused", extra={"service": service})
            raise UpstreamError(f"Unique's {service} service refused the request.")
        return _parsed(to_json(answer.data), adapter)

    @asynccontextmanager
    async def open_file(self, content_id: str) -> AsyncGenerator[httpx2.Response]:
        """The file's bytes as an open response, waiting while Unique still prepares them."""
        path = _checked(f"/content/{content_id}/file")
        for _ in range(_PREPARING_ATTEMPTS):
            request = self._http.build_request(
                "GET",
                path,
                # Uncompressed, so Content-Length is the number of bytes that follow.
                headers={**self._headers, "Accept": "*/*", "Accept-Encoding": "identity"},
                timeout=self._settings.transfer_timeout_seconds,
            )
            try:
                response = await self._http.send(request, stream=True)
            except httpx2.HTTPError as error:
                raise _transport_error(error) from error
            try:
                if response.status_code != HTTPStatus.ACCEPTED:
                    if response.is_error:
                        _ = await response.aread()
                    try:
                        _ = response.raise_for_status()
                    except httpx2.HTTPStatusError as error:
                        raise _status_error(error) from error
                    yield response
                    return
                wait = _preparing_wait(response)
            finally:
                await response.aclose()
            await asyncio.sleep(wait)
        raise UpstreamError("Unique is still preparing this file. Try again in a minute.")

    def page_of(self, folder_id: str, content_id: str) -> str | None:
        """The file's page in Unique's web app, when the app's address is configured."""
        if self._settings.app_url is None:
            return None
        app = httpx2.URL(str(self._settings.app_url))
        path = f"{app.path.rstrip('/')}/knowledge-upload/{folder_id}"
        return str(app.copy_with(path=path, params={"file": content_id}))

    async def store_file(
        self, write_url: str, body: AsyncIterable[bytes], *, mime_type: str, byte_size: int
    ) -> None:
        """Writes the bytes to the URL Unique gave for them. The URL itself is the permission, so
        the user is not sent to the storage host.
        """
        request = self._http.build_request(
            "PUT",
            self._storage_url(write_url),
            content=body,
            headers={
                "Content-Length": str(byte_size),
                "X-Ms-Blob-Content-Type": mime_type,
                "X-Ms-Blob-Type": "BlockBlob",
            },
            timeout=self._settings.transfer_timeout_seconds,
        )
        try:
            response = await self._http.send(request)
            _ = response.raise_for_status()
        except httpx2.HTTPStatusError as error:
            raise _status_error(error) from error
        except httpx2.HTTPError as error:
            raise _transport_error(error) from error

    async def _send(self, request: httpx2.Request) -> bytes:
        try:
            return await self._retry_policy.retrying()(self._attempt, request)
        except httpx2.HTTPStatusError as error:
            raise _status_error(error) from error
        except httpx2.HTTPError as error:
            raise _transport_error(error) from error

    async def _attempt(self, request: httpx2.Request) -> bytes:
        response = await self._http.send(request)
        _ = response.raise_for_status()
        return response.content

    def _storage_url(self, write_url: str) -> httpx2.URL:
        url = httpx2.URL(write_url)
        key = cast(str | None, url.params.get("key"))
        if self._settings.upload_url is None or key is None:
            return url
        return httpx2.URL(str(self._settings.upload_url)).copy_with(params={"key": key})


class Upstreams:
    """unique-api for whichever user a call acts for, over one connection pool."""

    def __init__(
        self, settings: UpstreamSettings, http: httpx2.AsyncClient, retry_policy: RetryPolicy
    ) -> None:
        self._settings: UpstreamSettings = settings
        self._http: httpx2.AsyncClient = http
        self._retry_policy: RetryPolicy = retry_policy

    def of(self, user: UniqueUser) -> Upstream:
        if self._settings.send_access_token:
            if user.access_token is None:
                raise UpstreamError("The sign-in has no access token for Unique. Sign in again.")
            identity = {"Authorization": f"Bearer {user.access_token}"}
        else:
            user = user.model_copy(update={"access_token": None})
            # Never `x-service-id`: the space routes refuse it.
            identity = {"x-company-id": user.company_id, "x-user-id": user.user_id}
        return Upstream(
            self._settings,
            self._http,
            self._retry_policy,
            user=user,
            headers={**identity, "x-api-version": _API_VERSION},
        )


def _parsed[T](content: bytes, adapter: TypeAdapter[T]) -> T:
    try:
        return adapter.validate_json(content)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, problem['loc'])) or 'body'}: {problem['msg']}"
            for problem in error.errors()
        )
        raise UpstreamError(f"Unexpected response: {problems}") from error


def _checked(path: str) -> str:
    if _PATH.fullmatch(path) is None:
        raise ValueError(f"{path} is not a path")
    return path


def _preparing_wait(response: httpx2.Response) -> float:
    try:
        wait = float(response.headers.get("Retry-After", _PREPARING_WAIT_SECONDS))
    except ValueError:
        wait = math.nan
    if math.isnan(wait):
        wait = _PREPARING_WAIT_SECONDS
    return min(max(wait, 0), _LONGEST_PREPARING_WAIT_SECONDS)


def _status_error(error: httpx2.HTTPStatusError) -> UpstreamError:
    response = error.response
    # A storage URL's query is a credential.
    url = error.request.url.copy_with(query=None)
    message = f"{response.status_code} {response.reason_phrase} for {error.request.method} {url}"
    # Looking a path up asks for a folder first, so a missing one is part of finding a file.
    missing = response.status_code == HTTPStatus.NOT_FOUND
    _LOGGER.log(logging.INFO if missing else logging.WARNING, message)
    return UpstreamError(message, status_code=response.status_code)


def _transport_error(error: httpx2.HTTPError) -> UpstreamError:
    return UpstreamError(str(error) or type(error).__name__)


@asynccontextmanager
async def open_upstream(
    settings: UpstreamSettings,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncGenerator[Upstreams]:
    retry = settings.retry
    policy = RetryAfterPolicy(
        max_attempts=retry.max_attempts,
        max_wait_seconds=retry.max_wait_seconds,
        statuses=retry.statuses,
    )
    async with httpx2.AsyncClient(
        base_url=str(settings.api_url).rstrip("/"),
        timeout=settings.timeout_seconds,
        transport=transport,
        headers={"Accept": "application/json"},
        # Every user shares this client, so no cookie set for one may reach another.
        cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
    ) as http:
        yield Upstreams(settings, http, policy)
