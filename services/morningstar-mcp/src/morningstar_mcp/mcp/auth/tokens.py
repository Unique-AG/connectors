"""Who a call acts for, and the Morningstar token it carries, read from the store through the
`shared` contract.
"""

from collections.abc import Awaitable, Callable, Sequence
from contextvars import ContextVar
import logging
import time
from typing import override

from fastmcp.exceptions import ToolError
from fastmcp.prompts import Prompt
from fastmcp.prompts import PromptResult
from fastmcp.resources import Resource
from fastmcp.resources import ResourceResult
from fastmcp.resources import ResourceTemplate
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import CallNext
from fastmcp.server.middleware import Middleware
from fastmcp.server.middleware import MiddlewareContext
from fastmcp.tools import Tool
from fastmcp.tools import ToolResult
from mcp.shared.exceptions import MCPError
import mcp_types as mt
from pydantic import BaseModel

from morningstar_mcp.shared import AuthStore
from morningstar_mcp.shared import KeyedLocks
from morningstar_mcp.shared import UpstreamCredentials
from morningstar_mcp.shared import UpstreamToken
from morningstar_mcp.shared import UserSignIn
from morningstar_mcp.upstream import UpstreamError

# How long before Morningstar's token ends that it counts as ended: enough for clocks that
# differ and a request already on its way.
TOKEN_MARGIN_SECONDS = 60
SIGN_IN_AGAIN = "Your Morningstar sign-in has ended. Sign in to this MCP again."
_LOGGER = logging.getLogger(__name__)

type FetchToken = Callable[[UpstreamCredentials], Awaitable[UpstreamToken | None]]


class CallerRequest(BaseModel):
    """What one request's calls to Morningstar share: the user it acts for, the token they
    carry, and whether the request signed that user out.
    """

    subject: str
    token: UpstreamToken
    signed_out: bool = False


_REQUEST: ContextVar[CallerRequest | None] = ContextVar("caller_request", default=None)


def current_subject() -> str:
    """The signed-in user the current call acts for, which FastMCP keeps from their token."""
    token = get_access_token()
    if token is None or token.subject is None:
        raise ToolError(SIGN_IN_AGAIN)
    return token.subject


class UpstreamTokens:
    """The Morningstar token each user's calls carry: the kept one while it lasts, then, with
    `store_password`, the next one Morningstar issues for the kept password. A user it cannot
    get a token for is signed out, so the client's next request gets the 401 that makes it sign
    in again: the client does so only on a 401, not on an error a tool returns.
    """

    def __init__(
        self, store: Callable[[], AuthStore], fetch_token: FetchToken, *, store_password: bool
    ) -> None:
        self._store: Callable[[], AuthStore] = store
        self._fetch_token: FetchToken = fetch_token
        self._store_password: bool = store_password
        # Calls that find the same ended token at once fetch the next one once, not each.
        self._renewing: KeyedLocks = KeyedLocks()

    async def current(self, subject: str) -> UserSignIn | None:
        """What is kept for `subject`, with a token that still works. None when nothing usable is
        kept, or Morningstar no longer takes the password, such as after the user changed it.
        Raises UpstreamError when Morningstar cannot say.
        """
        sign_in = await self._store().get_sign_in(subject)
        if sign_in is None or _lasts(sign_in.token):
            return sign_in
        async with self._renewing(subject):
            return await self._renewed(subject, refused=None)

    async def refused(self, subject: str, token: UpstreamToken) -> UpstreamToken | None:
        """Morningstar refused `token` before it ended: the next token, fetched with the kept
        password, or None once the user is signed out. None too, but signed in still, when
        Morningstar cannot answer, so the next call tries again.
        """
        async with self._renewing(subject):
            try:
                sign_in = await self._renewed(subject, refused=token)
            except UpstreamError:
                _LOGGER.warning("Morningstar could not renew a refused token", exc_info=True)
                return None
        if sign_in is None:
            await self.sign_out(subject, holding=token)
            return None
        return sign_in.token

    async def for_request(self) -> CallerRequest | None:
        """The token of the user the current request acts for, or None once they are signed
        out.
        """
        subject = current_subject()
        sign_in = await self.current(subject)
        if sign_in is None:
            await self.sign_out(subject)
            return None
        return CallerRequest(subject=subject, token=sign_in.token)

    async def lost_access(self, subject: str, token: UpstreamToken) -> None:
        """Morningstar refused `token`, renewed for the request, too: the account lost its MCP
        access. Signs the user out, unless they signed in again since.
        """
        await self.sign_out(subject, holding=token)

    async def sign_out(self, subject: str, *, holding: UpstreamToken | None = None) -> None:
        """Signs the user out of every client and forgets what was kept for them, unless they
        signed in again since: while what is kept still holds `holding`, or without it, while
        nothing kept for them lasts.
        """
        now = time.time()
        if not await self._store().revoke_subject(
            subject,
            now=now,
            holding=holding,
            unless_lasting_past=None if holding is not None else now + TOKEN_MARGIN_SECONDS,
        ):
            return
        request = _REQUEST.get()
        if request is not None and request.subject == subject:
            request.signed_out = True

    async def _renewed(self, subject: str, *, refused: UpstreamToken | None) -> UserSignIn | None:
        store = self._store()
        sign_in = await store.get_sign_in(subject)
        if sign_in is None:
            return None
        if _lasts(sign_in.token) and sign_in.token != refused:
            # Another call renewed it while this one waited.
            return sign_in
        if not self._store_password or sign_in.password is None:
            return None
        fresh = await self._fetch_token(
            UpstreamCredentials(username=sign_in.username, password=sign_in.password)
        )
        if fresh is not None:
            renewed = sign_in.model_copy(update={"token": fresh})
            if await store.renew_sign_in(
                subject, renewed, replacing=sign_in.token, now=time.time()
            ):
                return renewed
        # The user may have signed in again while Morningstar answered, with a new password even:
        # that sign-in stands, and neither this answer nor a refusal of the old password ends it.
        newer = await store.get_sign_in(subject)
        if newer is not None and newer.token != sign_in.token and _lasts(newer.token):
            return newer
        return None


def has_caller() -> bool:
    """Whether `CallerTokenMiddleware` resolved a token for the current request."""
    return _REQUEST.get() is not None


def caller_request() -> CallerRequest:
    """What `CallerTokenMiddleware` resolved for the current request. A request it did not
    resolve one for, such as an in-process client's, carries no token, and so gets no tools.
    """
    request = _REQUEST.get()
    if request is None:
        raise ToolError(SIGN_IN_AGAIN)
    return request


class CallerTokenMiddleware(Middleware):
    """Resolves the caller's token before any request reaches the proxy, and says to sign in
    again once the caller is signed out.

    The proxy lists what Morningstar serves before it calls a tool, reads a resource or gets a
    prompt, so an ended sign-in would otherwise reach the user as a list that failed.
    """

    def __init__(self, tokens: UpstreamTokens) -> None:
        self._tokens: UpstreamTokens = tokens

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        return await self._acting(context, call_next, lambda: ToolError(SIGN_IN_AGAIN))

    @override
    async def on_list_tools(
        self,
        context: MiddlewareContext[mt.ListToolsRequest],
        call_next: CallNext[mt.ListToolsRequest, Sequence[Tool]],
    ) -> Sequence[Tool]:
        # Only a tool call has an error result, and the server masks any error but an MCPError.
        return await self._acting(context, call_next, _sign_in_again)

    @override
    async def on_read_resource(
        self,
        context: MiddlewareContext[mt.ReadResourceRequestParams],
        call_next: CallNext[mt.ReadResourceRequestParams, ResourceResult],
    ) -> ResourceResult:
        return await self._acting(context, call_next, _sign_in_again)

    @override
    async def on_get_prompt(
        self,
        context: MiddlewareContext[mt.GetPromptRequestParams],
        call_next: CallNext[mt.GetPromptRequestParams, PromptResult],
    ) -> PromptResult:
        return await self._acting(context, call_next, _sign_in_again)

    @override
    async def on_list_resources(
        self,
        context: MiddlewareContext[mt.ListResourcesRequest],
        call_next: CallNext[mt.ListResourcesRequest, Sequence[Resource]],
    ) -> Sequence[Resource]:
        return await self._acting(context, call_next, _sign_in_again)

    @override
    async def on_list_resource_templates(
        self,
        context: MiddlewareContext[mt.ListResourceTemplatesRequest],
        call_next: CallNext[mt.ListResourceTemplatesRequest, Sequence[ResourceTemplate]],
    ) -> Sequence[ResourceTemplate]:
        return await self._acting(context, call_next, _sign_in_again)

    @override
    async def on_list_prompts(
        self,
        context: MiddlewareContext[mt.ListPromptsRequest],
        call_next: CallNext[mt.ListPromptsRequest, Sequence[Prompt]],
    ) -> Sequence[Prompt]:
        return await self._acting(context, call_next, _sign_in_again)

    async def _acting[T, R](
        self,
        context: MiddlewareContext[T],
        call_next: CallNext[T, R],
        signed_out: Callable[[], Exception],
    ) -> R:
        # An in-process client, such as the architecture check's, carries no token.
        if get_access_token() is None:
            return await call_next(context)
        request = await self._tokens.for_request()
        if request is None:
            raise signed_out()
        resolved = _REQUEST.set(request)
        try:
            result = await call_next(context)
        except Exception:
            if request.signed_out:
                raise signed_out() from None
            raise
        finally:
            _REQUEST.reset(resolved)
        if request.signed_out:
            raise signed_out()
        return result


def _sign_in_again() -> MCPError:
    return MCPError(code=mt.INVALID_REQUEST, message=SIGN_IN_AGAIN)


def _lasts(token: UpstreamToken) -> bool:
    return token.expires_at - TOKEN_MARGIN_SECONDS > time.time()
