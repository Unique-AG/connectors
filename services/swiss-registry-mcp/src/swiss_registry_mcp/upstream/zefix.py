import asyncio
from typing import Literal

import httpx2
from mcp_openapi.retry import RetryPolicy
from pydantic import TypeAdapter

from swiss_registry_mcp.upstream.http import fetch
from swiss_registry_mcp.upstream.http import parse
from swiss_registry_mcp.upstream.http import UpstreamError
from swiss_registry_mcp.upstream.http import UpstreamNotFoundError
from swiss_registry_mcp.upstream.zefix_models import Firm
from swiss_registry_mcp.upstream.zefix_models import LegalForm
from swiss_registry_mcp.upstream.zefix_models import SearchPage
from swiss_registry_mcp.upstream.zefix_models import SearchQuery

_FIRM = TypeAdapter(Firm)
_SEARCH_PAGE = TypeAdapter(SearchPage)
_LEGAL_FORMS = TypeAdapter(list[LegalForm])
# Every search and detail waits for the legal forms, so an outage must not hold them long.
_LEGAL_FORMS_DEADLINE_SECONDS = 10


class ZefixClient:
    """The public Zefix API's client. Each request is retried by `retry_policy` for at most
    `deadline` seconds.
    """

    def __init__(
        self, http: httpx2.AsyncClient, retry_policy: RetryPolicy, deadline: float
    ) -> None:
        self._http: httpx2.AsyncClient = http
        self._retry_policy: RetryPolicy = retry_policy
        self.deadline: float = deadline
        self._legal_forms: list[LegalForm] | None = None
        self._legal_forms_lock: asyncio.Lock = asyncio.Lock()

    async def search_firms(self, query: SearchQuery) -> SearchPage:
        """The firms `query` matches. Zefix answers 404 when none does."""
        body = query.model_dump(by_alias=True, exclude_none=True)
        page = await self._request("POST", "/firm/search.json", _SEARCH_PAGE, json=body)
        return page or SearchPage(firms=[])

    async def get_firm(self, ehraid: int) -> Firm | None:
        return await self._request("GET", f"/firm/{ehraid}/withoutShabPub.json", _FIRM)

    async def legal_forms(self) -> list[LegalForm]:
        """Every legal form, fetched once and kept until the process restarts."""
        if self._legal_forms is not None:
            return self._legal_forms
        deadline = min(self.deadline, _LEGAL_FORMS_DEADLINE_SECONDS)
        try:
            async with asyncio.timeout(deadline), self._legal_forms_lock:
                if self._legal_forms is None:
                    forms = await self._request(
                        "GET", "/legalForm", _LEGAL_FORMS, deadline=deadline
                    )
                    if forms is None:
                        raise UpstreamError("Zefix lists no legal forms")
                    self._legal_forms = forms
                return self._legal_forms
        except TimeoutError as error:
            raise UpstreamError(f"Zefix did not list the legal forms in {deadline:g} s") from error

    async def _request[T](
        self,
        method: Literal["GET", "POST"],
        path: str,
        adapter: TypeAdapter[T],
        *,
        json: object = None,
        deadline: float | None = None,
    ) -> T | None:
        """The body parsed with `adapter`, or None on a 404."""
        request = self._http.build_request(method, path, json=json)
        try:
            content = await fetch(
                self._http,
                self._retry_policy,
                request,
                deadline=self.deadline if deadline is None else deadline,
            )
        except UpstreamNotFoundError:
            return None
        return parse(adapter, content)
