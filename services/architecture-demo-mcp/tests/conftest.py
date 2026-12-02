# mcp-scaffold-commit: 9a91a8864afe, timestamp: 2026-10-21T12:09:32+00:00

from collections.abc import AsyncGenerator, Awaitable, Callable

from fastmcp import Client
from fastmcp import FastMCP
from fastmcp.client.client import CallToolResult
import httpx2
from mcp_configs import ServerSettings
from pydantic import AnyHttpUrl
import pytest

from architecture_demo_mcp.persistence import Persistence
from architecture_demo_mcp.upstream import UpstreamSettings
from tests.offline_server import build_server
from tests.offline_server import fake_upstream_settings
from tests.offline_server import open_fake_persistence

type CallTool = Callable[[str, dict[str, object]], Awaitable[CallToolResult]]

ACME_META = {
    "ticker": "acme",
    "name": "Acme Corporation",
    "description": "Makes anvils and rockets.",
    "exchangeCode": "NASDAQ",
    "startDate": "1990-01-02",
    "endDate": "2026-10-20",
}
GLOBEX_META = {**ACME_META, "ticker": "globex", "name": "Globex Corporation"}
# A fund Tiingo lists but has never priced.
UNPRICED_META = {**ACME_META, "ticker": "unprx", "startDate": None, "endDate": None}
# Priced, but its prices fail to load.
FAILING_META = {**ACME_META, "ticker": "initech", "name": "Initech"}


def daily_bar(day: str, adj_close: float) -> dict[str, object]:
    return {
        "date": f"{day}T00:00:00.000Z",
        "close": adj_close * 2,
        "adjClose": adj_close,
        "adjHigh": adj_close + 1,
        "adjLow": adj_close - 1,
        "volume": 1000,
    }


ACME_OCTOBER = [
    daily_bar("2026-10-14", 100),
    daily_bar("2026-10-15", 110),
    daily_bar("2026-10-16", 99),
    daily_bar("2026-10-19", 121),
]
LATEST_CLOSES = {"ACME": daily_bar("2026-10-20", 120), "GLOBEX": daily_bar("2026-10-20", 40)}
IEX_QUOTES = [
    {"ticker": "acme", "last": 120.5, "tngoLast": 120.5, "prevClose": 119, "bidPrice": 120.4},
    {"ticker": "globex", "last": 40.25, "tngoLast": 40.25, "prevClose": 40, "askPrice": 40.3},
]
ACME_FUNDAMENTALS_META = {
    "permaTicker": "US000000000001",
    "ticker": "acme",
    "name": "Acme Corporation",
    "isActive": True,
    "isADR": False,
    "sector": "Industrials",
    "industry": "Machinery",
    "sicCode": 3559,
    "sicSector": "Manufacturing",
    "sicIndustry": "Special Industry Machinery",
    "reportingCurrency": "usd",
    "location": "California, USA",
    "companyWebsite": "https://www.acme.example",
    "secFilingWebsite": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000000001",
    "statementLastUpdated": "2026-10-01T00:00:00Z",
    "dailyLastUpdated": "2026-10-20T00:00:00Z",
}


class FakeTiingo:
    """Tiingo, answering from fixed data and keeping every request it got."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        match request.url.path.split("/")[1:]:
            case ["tiingo", "utilities", "search"]:
                return httpx2.Response(200, json=[{"ticker": "ACME", "name": "Acme Corporation"}])
            case ["tiingo", "daily", "ACME"]:
                return httpx2.Response(200, json=ACME_META)
            case ["tiingo", "daily", "GLOBEX"]:
                return httpx2.Response(200, json=GLOBEX_META)
            case ["tiingo", "daily", "UNPRX"]:
                return httpx2.Response(200, json=UNPRICED_META)
            case ["tiingo", "daily", "INITECH"]:
                return httpx2.Response(200, json=FAILING_META)
            case ["tiingo", "daily", "ACME", "prices"] if "startDate" in request.url.params:
                return httpx2.Response(200, json=self._october(request))
            case ["tiingo", "daily", ticker, "prices"] if ticker in LATEST_CLOSES:
                return httpx2.Response(200, json=[LATEST_CLOSES[ticker]])
            case ["iex"]:
                return httpx2.Response(200, json=IEX_QUOTES)
            case ["tiingo", "fundamentals", "meta"]:
                return httpx2.Response(200, json=[ACME_FUNDAMENTALS_META])
            case _:
                return httpx2.Response(404, json={"detail": "Not found."})

    def paths(self) -> list[str]:
        return [request.url.path for request in self.requests]

    @staticmethod
    def _october(request: httpx2.Request) -> list[dict[str, object]]:
        params = dict(request.url.params.items())
        start, end = params["startDate"], params.get("endDate", "9999-12-31")
        return [bar for bar in ACME_OCTOBER if start <= str(bar["date"])[:10] <= end]


@pytest.fixture
def zitadel_discovery(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The discovery URLs the proxy fetched, answered without a network for any issuer."""
    requested: list[str] = []

    def get(url: str, **_: object) -> httpx2.Response:
        requested.append(url)
        issuer = url.removesuffix("/.well-known/openid-configuration")
        configuration = {
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/oauth/v2/authorize",
            "token_endpoint": f"{issuer}/oauth/v2/token",
            "jwks_uri": f"{issuer}/oauth/v2/keys",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
        }
        return httpx2.Response(200, json=configuration, request=httpx2.Request("GET", url))

    monkeypatch.setattr(httpx2, "get", get)
    return requested


@pytest.fixture
def server_settings() -> ServerSettings:
    """Every field given, so neither the environment nor `.env` changes what the tests see."""
    return ServerSettings(
        host="127.0.0.1",
        port=8000,
        mcp_base_url=AnyHttpUrl("http://127.0.0.1:8000"),
        mcp_allowed_origins=[AnyHttpUrl("http://localhost:6274")],
    )


@pytest.fixture
def upstream_settings() -> UpstreamSettings:
    return fake_upstream_settings()


@pytest.fixture
def tiingo() -> FakeTiingo:
    return FakeTiingo()


@pytest.fixture
def upstream_transport(tiingo: FakeTiingo) -> httpx2.MockTransport:
    return httpx2.MockTransport(tiingo)


@pytest.fixture
async def persistence() -> AsyncGenerator[Persistence]:
    async with open_fake_persistence() as fake:
        yield fake


@pytest.fixture
def server(
    upstream_settings: UpstreamSettings,
    persistence: Persistence,
    upstream_transport: httpx2.MockTransport,
) -> FastMCP:
    return build_server(upstream_settings, persistence, upstream_transport)


@pytest.fixture
def call_tool(server: FastMCP) -> CallTool:
    """Calls a tool through a real FastMCP client, as the platform does."""

    async def call(name: str, arguments: dict[str, object]) -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(name, arguments, raise_on_error=False)

    return call
