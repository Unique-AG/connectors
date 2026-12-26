"""search_web end to end, from the tool to Unique's web search."""

import asyncio
import io
import json
from typing import cast

from fastmcp.client.client import CallToolResult
import httpx2
from mcp_types import TextContent
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
import pytest

from referrals_mcp.contexts import WebSearchError
from referrals_mcp.contexts import WebSearches
from referrals_mcp.contexts import WebSearchRequest
from referrals_mcp.upstream import open_upstream
from referrals_mcp.upstream import UpstreamSettings
from tests.calls import error_text
from tests.offline_server import build_server
from tests.offline_server import FakeSpace
from tests.offline_server import McpClient
from tests.offline_server import PollingClient
from tests.offline_server import POOL

SEARCH = "/web-search-api/search"


def page(content: str = "", *, number: int = 1) -> dict[str, object]:
    return {
        "url": f"https://times.example/{number}",
        "title": f"Article {number}",
        "snippet": "Example Widgets was sold.",
        "content": content,
    }


def found(*pages: dict[str, object], engine: str = "google") -> dict[str, object]:
    return {
        "object": "web-search.search",
        "engine": engine,
        "query": "Example Widgets",
        "results": list(pages),
    }


@pytest.fixture
def space() -> FakeSpace:
    space = FakeSpace()
    space.search = found(page())
    return space


async def search(client: McpClient, **arguments: object) -> CallToolResult:
    return await client.call_tool(
        "search_web", {"query": "Example Widgets", **arguments}, raise_on_error=False
    )


def answered(result: CallToolResult) -> dict[str, object]:
    assert not result.is_error
    (content,) = result.content
    assert isinstance(content, TextContent)
    return cast(dict[str, object], json.loads(content.text))


async def test_searches_with_the_deployment_s_defaults(client: McpClient, space: FakeSpace) -> None:
    result = await search(client)

    assert answered(result) == {
        "engine": "google",
        "results": [
            {
                "title": "Article 1",
                "url": "https://times.example/1",
                "snippet": "Example Widgets was sold.",
                "content_cut": False,
            }
        ],
    }
    assert result.structured_content is None
    assert space.bodies(SEARCH) == [
        {"query": "Example Widgets", "fetchSize": 10, "includeContent": False}
    ]
    assert space.requests[0].headers["x-user-id"] == POOL[0]


@pytest.mark.parametrize(
    "engine",
    ["aws", "bing", "brave", "custom_api", "firecrawl", "google", "perplexity", "vertexai"],
)
async def test_searches_with_the_engine_asked_for(
    client: McpClient, *, space: FakeSpace, engine: str
) -> None:
    space.search = found(page(), engine=engine)

    result = await search(client, engine=engine)

    assert answered(result)["engine"] == engine
    assert space.bodies(SEARCH)[0]["searchEngineConfig"] == {"engine": engine}


@pytest.mark.parametrize(
    ("crawler", "sent"),
    [("basic", "Basic"), ("firecrawl", "Firecrawl"), ("jina", "Jina"), ("tavily", "Tavily")],
)
async def test_reads_the_pages_with_the_crawler_asked_for(
    client: McpClient, *, space: FakeSpace, crawler: str, sent: str
) -> None:
    space.search = found(page("The article's text."))

    result = await search(client, crawler=crawler)

    assert "The article's text." in str(answered(result)["results"])
    (body,) = space.bodies(SEARCH)
    assert body["crawlerConfig"] == {"crawler": sent}
    assert body["includeContent"] is True


@pytest.mark.parametrize(
    "arguments",
    [
        {"engine": "altavista"},
        {"engine": {"engine": "custom_api", "apiEndpoint": "http://internal.example"}},
        {"crawler": "wget"},
        {"crawler": {"crawler": "Jina", "proxyUrl": "http://internal.example"}},
        {"searchEngineConfig": {"engine": "google"}},
        {"max_results": 21},
        {"max_results": 0},
        {"query": " "},
    ],
)
async def test_refuses_anything_but_a_known_name_before_it_searches(
    client: McpClient, *, space: FakeSpace, arguments: dict[str, object]
) -> None:
    result = await search(client, **arguments)

    assert result.is_error
    assert space.requests == []


async def test_returns_no_more_pages_than_asked_for(client: McpClient, space: FakeSpace) -> None:
    space.search = found(*(page(number=number) for number in range(5)))

    result = await search(client, max_results=2)

    assert len(cast(list[object], answered(result)["results"])) == 2
    assert space.bodies(SEARCH)[0]["fetchSize"] == 2


@pytest.mark.parametrize(("pages", "kept"), [(1, 10_000), (20, 5_000)])
async def test_cuts_long_pages_to_what_a_result_may_hold(
    client: McpClient, *, space: FakeSpace, pages: int, kept: int
) -> None:
    space.search = found(*(page("x" * 20_000, number=number) for number in range(pages)))

    result = await search(client, include_content=True, max_results=20)

    results = cast(list[dict[str, object]], answered(result)["results"])
    assert {len(str(shown["content"])) for shown in results} == {kept}
    assert all(shown["content_cut"] for shown in results)


async def test_says_nothing_was_found(client: McpClient, space: FakeSpace) -> None:
    space.search = found()

    assert answered(await search(client)) == {"engine": "google", "results": []}


@pytest.mark.parametrize(
    ("status", "arguments", "reason"),
    [
        (
            400,
            {"engine": "brave", "crawler": "jina"},
            "The search was refused, most likely because the engine `brave` or the crawler `jina` "
            "is not turned on here. Choose another, or leave it out to use the default.",
        ),
        (400, {}, "The web search failed. Try again later, or with another engine."),
        (
            422,
            {"engine": "brave"},
            "The web search failed. Try again later, or with another engine.",
        ),
    ],
)
async def test_a_failure_says_what_to_do_and_quotes_nothing_from_unique(
    client: McpClient,
    *,
    space: FakeSpace,
    server_log: io.StringIO,
    exporter: InMemorySpanExporter,
    status: int,
    arguments: dict[str, object],
    reason: str,
) -> None:
    space.search_status = status
    space.search = {"message": "Errbodycanary - companyId: company_fake"}

    result = await search(client, query="Querycanary", **arguments)

    assert error_text(result) == reason
    seen = server_log.getvalue() + "".join(span.to_json() for span in exporter.get_finished_spans())
    assert "A web search failed" in seen
    assert [
        secret for secret in ("Errbodycanary", "company_fake", "Querycanary") if secret in seen
    ] == []


async def test_is_offered_only_when_turned_on(
    upstream_settings: UpstreamSettings, space: FakeSpace
) -> None:
    server = build_server(upstream_settings, space.transport(), web_search=False)

    async with PollingClient(server) as client:
        tools = {tool.name for tool in await client.list_tools()}
        result = await search(client)

    assert "research_network" in tools
    assert "search_web" not in tools
    assert result.is_error
    assert space.requests == []


class SlowSearch:
    """Answers no search until `answers` is set."""

    def __init__(self) -> None:
        self.answers: asyncio.Event = asyncio.Event()
        self.asked: int = 0

    async def __call__(self, _request: httpx2.Request) -> httpx2.Response:
        self.asked += 1
        _ = await self.answers.wait()
        return httpx2.Response(200, json=found(page()))

    async def until_asked(self, times: int) -> None:
        async with asyncio.timeout(5):
            while self.asked < times:
                await asyncio.sleep(0.01)


async def test_refuses_a_client_one_search_too_many_at_once(
    upstream_settings: UpstreamSettings,
) -> None:
    slow = SlowSearch()

    async with PollingClient(build_server(upstream_settings, httpx2.MockTransport(slow))) as client:
        running = [asyncio.create_task(search(client)) for _ in range(5)]
        await slow.until_asked(5)
        refused = await search(client)
        slow.answers.set()
        results = await asyncio.gather(*running)
        after = await search(client)

    assert error_text(refused) == (
        "5 web searches are already running, the most at once, so this one did not run. "
        "Try again when one of them has finished."
    )
    assert not any(result.is_error for result in [*results, after])
    assert slow.asked == 6


async def test_one_client_s_searches_leave_another_s_alone(
    upstream_settings: UpstreamSettings,
) -> None:
    slow = SlowSearch()
    request = WebSearchRequest(query="Example Widgets", max_results=1)

    async with open_upstream(upstream_settings, httpx2.MockTransport(slow)) as upstreams:
        searches = WebSearches(upstream=upstreams.of(POOL[0]), max_running_per_client=1)
        first = asyncio.create_task(searches.search(request, client_key="one"))
        await slow.until_asked(1)
        with pytest.raises(WebSearchError):
            _ = await searches.search(request, client_key="one")
        other = asyncio.create_task(searches.search(request, client_key="other"))
        await slow.until_asked(2)
        slow.answers.set()

        assert (await first).engine == (await other).engine == "google"
