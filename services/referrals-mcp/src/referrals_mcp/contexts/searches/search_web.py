from collections import Counter
from http import HTTPStatus
import logging
from typing import ClassVar, Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from referrals_mcp.upstream import CrawlerConfig
from referrals_mcp.upstream import SearchEngineConfig
from referrals_mcp.upstream import SearchWebRequestDtoInput
from referrals_mcp.upstream import SearchWebResultDto
from referrals_mcp.upstream import Upstream
from referrals_mcp.upstream import UpstreamError
from referrals_mcp.upstream import WEB_SEARCH_API_CONTROLLER_SEARCH
from referrals_mcp.upstream import WebSearchApiControllerSearchRequest

_LOGGER = logging.getLogger(__name__)

# A host may drop a tool result over about 150,000 characters, so the pages share this many.
_MAX_CONTENT = 100_000
_MAX_PAGE_CONTENT = 10_000

type SearchEngine = Literal[
    "aws", "bing", "brave", "custom_api", "firecrawl", "google", "perplexity", "vertexai"
]
type Crawler = Literal["basic", "firecrawl", "jina", "tavily"]


class WebSearches:
    """The searches of this server, which hold one client to so many at once. They all run as
    one of Unique's users, so without a limit one client could take the others' share.
    """

    def __init__(self, *, upstream: Upstream, max_running_per_client: int) -> None:
        self._upstream: Upstream = upstream
        self._max_running: int = max_running_per_client
        self._running: Counter[str] = Counter()

    async def search(self, request: WebSearchRequest, *, client_key: str) -> WebSearchResults:
        if self._running[client_key] >= self._max_running:
            raise WebSearchError(
                f"{self._max_running} web searches are already running, the most at once, so this "
                "one did not run. Try again when one of them has finished."
            )
        self._running[client_key] += 1
        try:
            return await _search_web(upstream=self._upstream, request=request)
        finally:
            self._running[client_key] -= 1
            if not self._running[client_key]:
                del self._running[client_key]


async def _search_web(*, upstream: Upstream, request: WebSearchRequest) -> WebSearchResults:
    """Only names the engine and the crawler. Their configs also take an endpoint, headers and
    a proxy to call, which a caller from outside must never set.
    """
    body = SearchWebRequestDtoInput(
        query=request.query,
        fetch_size=request.max_results,
        include_content=request.include_content or request.crawler is not None,
    )
    if request.engine is not None:
        body.search_engine_config = SearchEngineConfig(engine=request.engine)
    if request.crawler is not None:
        # Unique capitalises its crawlers' names, and only theirs.
        body.crawler_config = CrawlerConfig(crawler=request.crawler.capitalize())
    try:
        found = await upstream.call(
            WEB_SEARCH_API_CONTROLLER_SEARCH, WebSearchApiControllerSearchRequest(body=body)
        )
    except UpstreamError as error:
        # Its message quotes the response, which names the company and may repeat the query.
        _LOGGER.warning("A web search failed", extra={"status_code": error.status_code})
        raise WebSearchError(_reason(request, error)) from None
    results = found.results[: request.max_results]
    page_content = min(_MAX_PAGE_CONTENT, _MAX_CONTENT // max(len(results), 1))
    return WebSearchResults(
        engine=found.engine, results=[_result(result, page_content) for result in results]
    )


def _reason(request: WebSearchRequest, error: UpstreamError) -> str:
    chosen = [
        f"{kind} `{name}`"
        for kind, name in (("engine", request.engine), ("crawler", request.crawler))
        if name is not None
    ]
    if error.status_code == HTTPStatus.BAD_REQUEST and chosen:
        return (
            f"The search was refused, most likely because the {' or the '.join(chosen)} is not "
            "turned on here. Choose another, or leave it out to use the default."
        )
    return "The web search failed. Try again later, or with another engine."


def _result(result: SearchWebResultDto, page_content: int) -> WebSearchResult:
    return WebSearchResult(
        title=result.title,
        url=result.url,
        snippet=result.snippet,
        content=result.content[:page_content] or None,
        content_cut=len(result.content) > page_content,
    )


class WebSearchRequest(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    query: str
    engine: SearchEngine | None = None
    crawler: Crawler | None = None
    include_content: bool = False
    max_results: int


class WebSearchResult(BaseModel):
    title: str = Field(description="The page's title.")
    url: str = Field(description="The page's address, to cite it by.")
    snippet: str = Field(description="What the engine shows of the page, or found on it.")
    content: str | None = Field(
        description="The page's text; null when it was not asked for or could not be read."
    )
    content_cut: bool = Field(description="Whether the page's text goes on after `content`.")


class WebSearchResults(BaseModel):
    engine: str = Field(description="The search engine that answered.")
    results: list[WebSearchResult] = Field(description="The pages found, best first.")


class WebSearchError(Exception):
    """The search failed, with a reason that is safe to show the caller."""
