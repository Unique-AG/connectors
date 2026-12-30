"""The links of upload_file and download_file: `PUT` and `GET /files/{key}`.

They carry no sign-in, only the key, so a shell or a browser can use them. The bytes pass
through this server and are never kept here.
"""

from collections.abc import Callable
from email.utils import encode_rfc2231
from http import HTTPStatus
import logging
from pathlib import Path
import secrets
from typing import cast, override

from fastmcp import FastMCP
from jinja2 import Environment
from jinja2 import FileSystemLoader
from starlette.requests import Request
from starlette.responses import HTMLResponse
from starlette.responses import JSONResponse
from starlette.responses import Response
from starlette.responses import StreamingResponse
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

from unique_workspace_mcp import contexts
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError
from unique_workspace_mcp.upstream import Upstreams

_LOGGER = logging.getLogger(__name__)
_PAGES = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=True)
_PRIVATE = {
    # The address is the permission, so neither a cache nor the next site may see it.
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def mount_transfer_routes(
    mcp: FastMCP, opened: Callable[[], tuple[Upstreams, contexts.Links]]
) -> None:
    @mcp.custom_route("/files/{key}", methods=["GET"])
    async def get(request: Request) -> Response:
        upstreams, links = opened()
        key = cast(str, request.path_params["key"])
        try:
            ticket = await links.look_up(key)
            if isinstance(ticket, contexts.UploadTicket):
                return _upload_page(ticket)
            # Starlette sends HEAD here too, and a look must not use the link up.
            if request.method == "HEAD":
                return _refusal(HTTPStatus.METHOD_NOT_ALLOWED, "Fetch the file with GET.")
            ticket = await links.use(key)
        except contexts.ExpiredLinkError:
            return _expired()
        assert isinstance(ticket, contexts.DownloadTicket)
        return _Download(upstreams.of(ticket.user), ticket.content_id)

    @mcp.custom_route("/files/{key}", methods=["PUT"])
    async def put(request: Request) -> Response:
        upstreams, links = opened()
        key = cast(str, request.path_params["key"])
        try:
            ticket = await links.look_up(key)
        except contexts.ExpiredLinkError:
            return _expired()
        if not isinstance(ticket, contexts.UploadTicket):
            return _expired()
        length = request.headers.get("Content-Length", "")
        if not length.isdecimal():
            return _refusal(HTTPStatus.LENGTH_REQUIRED, "Send the file with a Content-Length.")
        byte_size = int(length)
        if byte_size > links.max_upload_bytes:
            return _refusal(
                HTTPStatus.CONTENT_TOO_LARGE,
                f"The file is larger than the {links.max_upload_bytes} bytes allowed.",
            )
        try:
            _ = await links.use(key)
            stored = await contexts.store_file(
                upstreams.of(ticket.user),
                ticket.path,
                request.stream(),
                byte_size=byte_size,
                mime_type=ticket.mime_type,
                overwrite=ticket.replaces is not None,
                folder_id=ticket.folder_id,
                replaces=ticket.replaces,
            )
        except contexts.ExpiredLinkError:
            return _expired()
        except contexts.FileSystemError as error:
            return _refusal(HTTPStatus.CONFLICT, str(error))
        except UpstreamError:
            return _upstream_failed()
        return JSONResponse(stored.model_dump(mode="json"), HTTPStatus.CREATED, headers=_PRIVATE)

    # The routes are registered by the decorator alone.
    del get, put


class _Download(Response):
    """Holds the file open in Unique only while it is being sent."""

    def __init__(self, upstream: Upstream, content_id: str) -> None:
        super().__init__()
        self._upstream: Upstream = upstream
        self._content_id: str = content_id

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        response: Response
        try:
            file = await contexts.locate_file(self._upstream, self._content_id)
            async with self._upstream.open_file(file.id) as stored:
                headers = {
                    **_PRIVATE,
                    # Always saved and never shown, so no file runs as a page of this server.
                    "Content-Disposition": "attachment; "
                    f"filename*={encode_rfc2231(file.name, 'utf-8')}",
                }
                length = stored.headers.get("Content-Length")
                if length is not None:
                    headers["Content-Length"] = length
                response = StreamingResponse(
                    stored.aiter_bytes(),
                    headers=headers,
                    media_type=file.info.mime_type or "application/octet-stream",
                )
                await response(scope, receive, send)
                return
        except contexts.FileSystemError as error:
            response = _refusal(HTTPStatus.NOT_FOUND, str(error))
        except UpstreamError:
            response = _upstream_failed()
        await response(scope, receive, send)


def _upload_page(ticket: contexts.UploadTicket) -> Response:
    nonce = secrets.token_urlsafe(16)
    page = _PAGES.get_template("upload.html.jinja").render(path=ticket.path, nonce=nonce)
    policy = (
        f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    return HTMLResponse(page, headers={**_PRIVATE, "Content-Security-Policy": policy})


def _expired() -> Response:
    return _refusal(HTTPStatus.GONE, "This link was used or is not valid any more. Get a new one.")


def _upstream_failed() -> Response:
    _LOGGER.warning("A file transfer failed at Unique", exc_info=True)
    return _refusal(HTTPStatus.BAD_GATEWAY, "Unique did not complete the transfer. Get a new link.")


def _refusal(status: HTTPStatus, message: str) -> Response:
    return JSONResponse({"error": message}, status, headers=_PRIVATE)
