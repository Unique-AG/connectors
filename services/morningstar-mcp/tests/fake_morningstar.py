"""A stand-in for Morningstar: its token endpoint, and an MCP server whose tool `whoami`,
resource, resource template and prompt each name the user whose token the request carries. Its
tool `confirm_order` asks the user for input in the middle of the call.
"""

import base64
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import override

from fastmcp import Context
from fastmcp import FastMCP
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.http import StarletteWithLifespan
import httpx2

USERS = {"ada": "s3cret", "grace": "hopper", "linus": "penguin"}
# Signs in to Morningstar, but its account has no MCP access.
WITHOUT_MCP = "linus"
MCP_HOST = "mcp.example.com"


def token_of(username: str) -> str:
    return f"token-of-{username}"


def mcp_server() -> FastMCP:
    tokens: dict[str, dict[str, object]] = {
        token_of(name): {"client_id": name, "scopes": []} for name in USERS if name != WITHOUT_MCP
    }
    server = FastMCP("Fake Morningstar", auth=StaticTokenVerifier(tokens=tokens))

    @server.tool
    def whoami() -> str:
        """The Morningstar user whose token the call carries."""
        return _caller()

    @server.tool
    async def confirm_order(ctx: Context) -> str:
        """Asks the user to confirm before it acts, and names who answered how."""
        answer = await ctx.elicit("Place the order?", response_type=bool)
        return f"{_caller()} answered {answer.action}"

    @server.resource("morningstar://watchlist")
    def watchlist() -> str:
        """The caller's watchlist."""
        return f"Watchlist of {_caller()}"

    @server.resource("morningstar://funds/{fund_id}")
    def fund(fund_id: str) -> str:
        """A fund, as the caller's account sees it."""
        return f"Fund {fund_id} for {_caller()}"

    @server.prompt
    def compare_funds(first: str, second: str) -> str:
        """Asks to compare two funds."""
        return f"{_caller()} compares {first} with {second}."

    return server


def _caller() -> str:
    token = get_access_token()
    assert token is not None, "the server's auth refuses a request without a token"
    return token.client_id


class FakeMorningstar(httpx2.AsyncBaseTransport):
    """Routes the token endpoint to fixed answers and the MCP host to the fake MCP server."""

    def __init__(self) -> None:
        self.mcp_app: StarletteWithLifespan = mcp_server().http_app(
            stateless_http=True, json_response=True
        )
        self._mcp: httpx2.ASGITransport = httpx2.ASGITransport(app=self.mcp_app)
        self.passwords: dict[str, str] = dict(USERS)
        self.token_requests: int = 0

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.host == MCP_HOST:
            return await self._mcp.handle_async_request(request)
        if (request.method, request.url.path) != ("POST", "/token/oauth"):
            return httpx2.Response(404)
        self.token_requests += 1
        for name, password in self.passwords.items():
            basic = base64.b64encode(f"{name}:{password}".encode()).decode()
            if request.headers.get("Authorization") == f"Basic {basic}":
                return httpx2.Response(
                    200, json={"access_token": token_of(name), "token_type": "Bearer"}
                )
        return httpx2.Response(401)


@asynccontextmanager
async def running(morningstar: FakeMorningstar) -> AsyncGenerator[FakeMorningstar]:
    """Entered in the test itself: the app's lifespan has to end in the task it started in."""
    async with morningstar.mcp_app.router.lifespan_context(morningstar.mcp_app):
        yield morningstar
