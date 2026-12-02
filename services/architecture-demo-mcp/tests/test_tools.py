from typing import cast

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.client import CallToolResult
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.auth import StaticTokenVerifier
import httpx2
from mcp_configs import ServerSettings
from mcp_types import TextContent
import pytest

from architecture_demo_mcp.mcp import http_app
from architecture_demo_mcp.persistence import list_positions
from architecture_demo_mcp.persistence import Persistence
from architecture_demo_mcp.upstream import UpstreamSettings
from tests.conftest import ACME_FUNDAMENTALS_META
from tests.conftest import ACME_META
from tests.conftest import CallTool
from tests.conftest import daily_bar
from tests.conftest import FakeTiingo
from tests.conftest import IEX_QUOTES
from tests.offline_server import build_server

ACME_PERFORMANCE = {
    "ticker": "ACME",
    "first_date": "2026-10-14",
    "last_date": "2026-10-19",
    "trading_days": 4,
    "first_close": 100.0,
    "last_close": 121.0,
    "total_return": 0.21,
    "annualized_volatility": 2.582276,
    "max_drawdown": 0.1,
    "period_high": 122.0,
    "period_low": 98.0,
}


def _tiingo_with_a_zero_close(request: httpx2.Request) -> httpx2.Response:
    match request.url.path.split("/")[1:]:
        case ["tiingo", "daily", "ACME"]:
            return httpx2.Response(200, json=ACME_META)
        case ["tiingo", "daily", "ACME", "prices"] if "startDate" in request.url.params:
            closes = [("2026-10-14", 100), ("2026-10-15", 0), ("2026-10-16", 110)]
            return httpx2.Response(200, json=[daily_bar(day, close) for day, close in closes])
        case ["tiingo", "daily", "ACME", "prices"]:
            return httpx2.Response(200, json=[daily_bar("2026-10-20", 0)])
        case _:
            return httpx2.Response(404, json={"detail": "Not found."})


@pytest.fixture
def call_tool_with_a_zero_close(
    upstream_settings: UpstreamSettings, persistence: Persistence
) -> CallTool:
    server = build_server(
        upstream_settings, persistence, httpx2.MockTransport(_tiingo_with_a_zero_close)
    )

    async def call(name: str, arguments: dict[str, object]) -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(name, arguments, raise_on_error=False)

    return call


def _error_text(result: CallToolResult) -> str:
    assert result.is_error
    (content,) = result.content
    assert isinstance(content, TextContent)
    return content.text


async def test_the_server_serves_the_spec_operations_and_its_own_tools(server: FastMCP) -> None:
    async with Client(server) as client:
        tools = await client.list_tools()

    assert sorted(tool.name for tool in tools) == [
        "get_crypto_prices",
        "get_crypto_top_of_book",
        "get_daily_meta",
        "get_daily_prices",
        "get_forex_top_of_book",
        "get_fundamentals_daily",
        "get_fundamentals_meta",
        "get_fundamentals_statements",
        "get_iex_top_of_book",
        "get_price_performance",
        "get_ticker_distributions",
        "get_ticker_splits",
        "list_news",
        "record_position",
        "search_assets",
    ]


async def test_a_served_operation_answers_straight_from_the_spec(
    call_tool: CallTool, tiingo: FakeTiingo
) -> None:
    result = await call_tool("search_assets", {"query": "acme"})

    assert result.structured_content == {"result": [{"ticker": "ACME", "name": "Acme Corporation"}]}
    (request,) = tiingo.requests
    assert request.headers["Authorization"] == "Token dummy-api-key"


async def test_get_daily_prices_titles_the_prices_by_ticker_and_dates(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_daily_prices",
        {"ticker": "acme", "start_date": "2026-10-14", "end_date": "2026-10-19"},
    )

    prices = result.structured_content
    assert prices is not None
    assert prices["title"] == "ACME daily prices, 2026-10-14 to 2026-10-19"
    assert prices["ticker"] == "ACME"
    rows = cast(list[dict[str, object]], prices["prices"])
    assert [(price["date"], price["adj_close"]) for price in rows] == [
        ("2026-10-14", 100),
        ("2026-10-15", 110),
        ("2026-10-16", 99),
        ("2026-10-19", 121),
    ]


async def test_get_daily_prices_titles_the_latest_day_alone_by_its_date(
    call_tool: CallTool,
) -> None:
    result = await call_tool("get_daily_prices", {"ticker": "globex"})

    assert result.structured_content is not None
    assert result.structured_content["title"] == "GLOBEX daily prices, 2026-10-20"


async def test_get_iex_top_of_book_titles_the_quotes_by_their_tickers(
    call_tool: CallTool, tiingo: FakeTiingo
) -> None:
    result = await call_tool("get_iex_top_of_book", {"tickers": ["acme", "globex"]})

    book = result.structured_content
    assert book is not None
    assert book["title"] == "IEX top of book: ACME, GLOBEX"
    quotes = cast(list[dict[str, object]], book["quotes"])
    assert [(quote["ticker"], quote["last"]) for quote in quotes] == [
        ("ACME", 120.5),
        ("GLOBEX", 40.25),
    ]
    (request,) = tiingo.requests
    assert request.url.params["tickers"] == "ACME,GLOBEX"


async def test_get_fundamentals_meta_describes_each_company_without_a_link(
    call_tool: CallTool, tiingo: FakeTiingo
) -> None:
    result = await call_tool("get_fundamentals_meta", {"tickers": ["acme"]})

    assert result.structured_content == {
        "companies": [
            {
                "ticker": "ACME",
                "perma_ticker": "US000000000001",
                "name": "Acme Corporation",
                "is_active": True,
                "is_adr": False,
                "sector": "Industrials",
                "industry": "Machinery",
                "sic_code": 3559,
                "sic_sector": "Manufacturing",
                "sic_industry": "Special Industry Machinery",
                "reporting_currency": "usd",
                "location": "California, USA",
                "statement_last_updated": "2026-10-01T00:00:00Z",
                "daily_last_updated": "2026-10-20T00:00:00Z",
            }
        ]
    }
    (content,) = result.content
    assert isinstance(content, TextContent)
    assert "http" not in content.text
    (request,) = tiingo.requests
    assert request.url.params["tickers"] == "ACME"


async def test_get_fundamentals_meta_drops_a_company_without_a_ticker(
    upstream_settings: UpstreamSettings, persistence: Persistence
) -> None:
    rows = [{**ACME_FUNDAMENTALS_META, "ticker": None}, ACME_FUNDAMENTALS_META]
    transport = httpx2.MockTransport(lambda _: httpx2.Response(200, json=rows))
    async with Client(build_server(upstream_settings, persistence, transport)) as client:
        result = await client.call_tool("get_fundamentals_meta", {})

    assert result.structured_content is not None
    companies = cast(list[dict[str, object]], result.structured_content["companies"])
    assert [company["ticker"] for company in companies] == ["ACME"]


SEVEN_TICKERS = ["ACME", "GLOBEX", "INITECH", "HOOLI", "UMBRELLA", "STARK", "WAYNE"]


@pytest.mark.parametrize(
    ("tool", "arguments", "rows", "title"),
    [
        pytest.param(
            "get_iex_top_of_book",
            {"tickers": SEVEN_TICKERS},
            [{"ticker": ticker.lower()} for ticker in SEVEN_TICKERS],
            "IEX top of book: ACME, GLOBEX, INITECH, HOOLI, UMBRELLA and 2 more",
            id="more tickers than the title names",
        ),
        pytest.param(
            "get_iex_top_of_book", {"tickers": ["ACME"]}, [], "IEX top of book", id="no quotes"
        ),
        pytest.param(
            "get_iex_top_of_book",
            {"tickers": ["ACME"]},
            [{"ticker": None, "last": 1.0}, IEX_QUOTES[0]],
            "IEX top of book: ACME",
            id="a quote without a ticker",
        ),
        pytest.param("get_daily_prices", {"ticker": "acme"}, [], "ACME daily prices", id="no bars"),
        pytest.param(
            "get_daily_prices",
            {"ticker": "acme"},
            [{**daily_bar("2026-10-16", 99), "date": None}, daily_bar("2026-10-19", 121)],
            "ACME daily prices, 2026-10-19",
            id="a bar without a date",
        ),
        pytest.param(
            "get_daily_prices",
            {"ticker": "acme", "start_date": "2026-10-14", "resample_freq": "weekly"},
            [daily_bar("2026-10-16", 99), daily_bar("2026-10-23", 121)],
            "ACME weekly prices, periods ending 2026-10-16 to 2026-10-23",
            id="weekly periods",
        ),
        pytest.param(
            "get_daily_prices",
            {"ticker": "acme", "start_date": "2026-10-14", "resample_freq": "monthly"},
            [daily_bar("2026-10-30", 121)],
            "ACME monthly prices, period ending 2026-10-30",
            id="one monthly period",
        ),
    ],
)
async def test_a_price_result_is_titled_by_what_tiingo_sent(
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    *,
    tool: str,
    arguments: dict[str, object],
    rows: list[dict[str, object]],
    title: str,
) -> None:
    transport = httpx2.MockTransport(lambda _: httpx2.Response(200, json=rows))
    async with Client(build_server(upstream_settings, persistence, transport)) as client:
        result = await client.call_tool(tool, arguments)

    assert result.structured_content is not None
    assert result.structured_content["title"] == title


async def test_get_price_performance_summarizes_the_period(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_price_performance",
        {"ticker": " acme ", "start_date": "2026-10-14", "end_date": "2026-10-19"},
    )

    assert result.structured_content == ACME_PERFORMANCE


async def test_get_price_performance_answers_a_second_ask_from_the_cache(
    call_tool: CallTool, tiingo: FakeTiingo
) -> None:
    arguments: dict[str, object] = {
        "ticker": "ACME",
        "start_date": "2026-10-14",
        "end_date": "2026-10-19",
    }

    first = await call_tool("get_price_performance", arguments)
    second = await call_tool("get_price_performance", arguments)

    assert first.structured_content == second.structured_content == ACME_PERFORMANCE
    assert tiingo.paths() == ["/tiingo/daily/ACME/prices"]


async def test_get_price_performance_rejects_a_period_that_ends_before_it_starts(
    call_tool: CallTool, tiingo: FakeTiingo
) -> None:
    result = await call_tool(
        "get_price_performance",
        {"ticker": "ACME", "start_date": "2026-10-19", "end_date": "2026-10-14"},
    )

    assert _error_text(result) == "The period ends on 2026-10-14, before 2026-10-19."
    assert tiingo.requests == []


async def test_get_price_performance_needs_two_trading_days(call_tool: CallTool) -> None:
    result = await call_tool(
        "get_price_performance",
        {"ticker": "ACME", "start_date": "2026-10-19", "end_date": "2026-10-19"},
    )

    assert _error_text(result) == (
        "Tiingo has 1 trading day(s) of ACME in the period, and a performance needs at least 2."
    )


async def test_get_price_performance_skips_a_day_without_a_positive_close(
    call_tool_with_a_zero_close: CallTool,
) -> None:
    result = await call_tool_with_a_zero_close(
        "get_price_performance",
        {"ticker": "ACME", "start_date": "2026-10-14", "end_date": "2026-10-16"},
    )

    performance = cast(dict[str, object], result.structured_content)
    assert (performance["trading_days"], performance["total_return"]) == (2, 0.1)


async def test_record_position_values_the_whole_portfolio(call_tool: CallTool) -> None:
    await call_tool(
        "record_position",
        {"portfolio": "core", "ticker": "acme", "quantity": 10, "cost_basis": 100},
    )
    result = await call_tool(
        "record_position",
        {"portfolio": "core", "ticker": "GLOBEX", "quantity": 5, "cost_basis": 50},
    )

    assert result.structured_content == {
        "portfolio": "core",
        "positions": [
            {
                "ticker": "ACME",
                "quantity": 10.0,
                "cost_basis": 100.0,
                "last_close": 120.0,
                "last_close_date": "2026-10-20",
                "market_value": 1200.0,
                "unrealized_pnl": 200.0,
                "weight": 0.857143,
            },
            {
                "ticker": "GLOBEX",
                "quantity": 5.0,
                "cost_basis": 50.0,
                "last_close": 40.0,
                "last_close_date": "2026-10-20",
                "market_value": 200.0,
                "unrealized_pnl": -50.0,
                "weight": 0.142857,
            },
        ],
        "cost": 1250.0,
        "market_value": 1400.0,
        "unrealized_pnl": 150.0,
        "unrealized_return": 0.12,
    }


async def test_record_position_replaces_an_earlier_holding(
    call_tool: CallTool, persistence: Persistence
) -> None:
    await call_tool(
        "record_position",
        {"portfolio": "core", "ticker": "ACME", "quantity": 10, "cost_basis": 100},
    )
    await call_tool(
        "record_position",
        {"portfolio": "core", "ticker": "ACME", "quantity": 4, "cost_basis": 90},
    )

    (position,) = await list_positions(persistence=persistence, owner="local", portfolio="core")
    assert (position.ticker, position.quantity, position.cost_basis) == ("ACME", 4.0, 90.0)


async def test_record_position_takes_no_owner_from_the_client(
    call_tool: CallTool, persistence: Persistence
) -> None:
    result = await call_tool(
        "record_position",
        {"portfolio": "core", "ticker": "ACME", "quantity": 1, "cost_basis": 10, "owner": "other"},
    )

    assert "owner" in _error_text(result)
    assert await list_positions(persistence=persistence, owner="other", portfolio="core") == []
    assert await list_positions(persistence=persistence, owner="local", portfolio="core") == []


async def test_record_position_rejects_a_ticker_tiingo_never_priced(
    call_tool: CallTool, persistence: Persistence
) -> None:
    result = await call_tool(
        "record_position",
        {"portfolio": "core", "ticker": "UNPRX", "quantity": 1, "cost_basis": 10},
    )

    assert _error_text(result) == (
        "Tiingo has no prices for UNPRX, so a position in it cannot be valued."
    )
    assert await list_positions(persistence=persistence, owner="local", portfolio="core") == []


async def test_record_position_rejects_a_ticker_tiingo_does_not_list(
    call_tool: CallTool, persistence: Persistence
) -> None:
    result = await call_tool(
        "record_position",
        {"portfolio": "core", "ticker": "NOPE", "quantity": 1, "cost_basis": 10},
    )

    assert _error_text(result) == (
        "Tiingo does not list NOPE, so a position in it cannot be valued."
    )
    assert await list_positions(persistence=persistence, owner="local", portfolio="core") == []


async def test_record_position_leaves_a_position_whose_latest_close_is_zero_unpriced(
    call_tool_with_a_zero_close: CallTool,
) -> None:
    result = await call_tool_with_a_zero_close(
        "record_position",
        {"portfolio": "core", "ticker": "ACME", "quantity": 10, "cost_basis": 100},
    )

    assert not result.is_error
    valuation = cast(dict[str, object], result.structured_content)
    (position,) = cast(list[dict[str, object]], valuation["positions"])
    assert (position["last_close"], position["weight"]) == (None, None)
    assert valuation["market_value"] == 0.0


async def test_record_position_leaves_a_ticker_it_cannot_price_unpriced(
    call_tool: CallTool, persistence: Persistence
) -> None:
    await call_tool(
        "record_position",
        {"portfolio": "core", "ticker": "ACME", "quantity": 10, "cost_basis": 100},
    )
    result = await call_tool(
        "record_position",
        {"portfolio": "core", "ticker": "INITECH", "quantity": 2, "cost_basis": 30},
    )

    assert not result.is_error
    valuation = cast(dict[str, object], result.structured_content)
    assert [
        (position["ticker"], position["last_close"])
        for position in cast(list[dict[str, object]], valuation["positions"])
    ] == [("ACME", 120.0), ("INITECH", None)]
    assert (valuation["market_value"], valuation["unrealized_pnl"]) == (1200.0, 200.0)
    stored = await list_positions(persistence=persistence, owner="local", portfolio="core")
    assert [position.ticker for position in stored] == ["ACME", "INITECH"]


@pytest.mark.parametrize("bound", ["quantity", "cost_basis"])
@pytest.mark.parametrize("value", ["inf", "Infinity", "nan", 1e13])
async def test_record_position_rejects_an_amount_without_a_finite_valuation(
    *, call_tool: CallTool, persistence: Persistence, bound: str, value: object
) -> None:
    arguments: dict[str, object] = {
        "portfolio": "core",
        "ticker": "ACME",
        "quantity": 10,
        "cost_basis": 100,
    }

    result = await call_tool("record_position", {**arguments, bound: value})

    assert result.is_error
    assert await list_positions(persistence=persistence, owner="local", portfolio="core") == []


async def test_each_signed_in_caller_sees_only_the_positions_it_records(
    *,
    upstream_settings: UpstreamSettings,
    upstream_transport: httpx2.MockTransport,
    server_settings: ServerSettings,
    persistence: Persistence,
) -> None:
    signed_in = StaticTokenVerifier(
        tokens={
            "token-a": {"client_id": "client", "scopes": [], "sub": "owner-a"},
            "token-b": {"client_id": "client", "scopes": [], "sub": "owner-b"},
        }
    )
    server = build_server(upstream_settings, persistence, upstream_transport, auth=signed_in)
    app = http_app(server, server_settings)

    def over_asgi(
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
        *,
        follow_redirects: bool = False,
    ) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            headers=headers,
            timeout=timeout,
            auth=auth,
            follow_redirects=follow_redirects,
        )

    async def record(token: str, ticker: str) -> CallToolResult:
        transport = StreamableHttpTransport(
            f"{server_settings.base_url}/mcp", auth=token, httpx_client_factory=over_asgi
        )
        async with Client(transport) as client:
            return await client.call_tool(
                "record_position",
                {"portfolio": "core", "ticker": ticker, "quantity": 1, "cost_basis": 100},
            )

    async with app.router.lifespan_context(app):
        await record("token-a", "ACME")
        seen_by_b = await record("token-b", "GLOBEX")

    valuation = cast(dict[str, object], seen_by_b.structured_content)
    positions = cast(list[dict[str, object]], valuation["positions"])
    assert [position["ticker"] for position in positions] == ["GLOBEX"]
    owned = await list_positions(persistence=persistence, owner="owner-a", portfolio="core")
    assert [position.ticker for position in owned] == ["ACME"]
    assert await list_positions(persistence=persistence, owner="local", portfolio="core") == []


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer unknown-token"}])
async def test_the_http_app_refuses_a_caller_without_a_known_token(
    *,
    upstream_settings: UpstreamSettings,
    upstream_transport: httpx2.MockTransport,
    server_settings: ServerSettings,
    persistence: Persistence,
    headers: dict[str, str],
) -> None:
    signed_in = StaticTokenVerifier(
        tokens={"token-a": {"client_id": "client", "scopes": [], "sub": "owner-a"}}
    )
    server = build_server(upstream_settings, persistence, upstream_transport, auth=signed_in)
    app = http_app(server, server_settings)
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "record_position",
            "arguments": {"portfolio": "core", "ticker": "ACME", "quantity": 1, "cost_basis": 100},
        },
    }

    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=str(server_settings.base_url)
        ) as client,
    ):
        response = await client.post(
            "/mcp",
            json=call,
            headers={"Accept": "application/json, text/event-stream", **headers},
        )

    assert response.status_code == 401
    for owner in ("owner-a", "local"):
        assert await list_positions(persistence=persistence, owner=owner, portfolio="core") == []
