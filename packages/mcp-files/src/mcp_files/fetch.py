import base64
import hashlib
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from fastmcp.server.dependencies import get_context

from mcp_files.checks import Source
from mcp_files.errors import FileTransferError
from mcp_files.errors import internal
from mcp_files.extension import SOURCES_STATE
from mcp_files.models import FileInput

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
_BY_STATUS = {
    404: ("gone", "{} no longer exists. Add it to the chat again."),
    410: ("expired", "{} could not be read: its link expired. Call this tool again."),
    412: ("changed", "{} changed after this call started. Call this tool again."),
}


@asynccontextmanager
async def fetch_file(file: FileInput) -> AsyncGenerator[Path]:
    """Downloads the file to disk and gives its path, which is gone when the block ends. Call it
    after any question to the user, because the link is short-lived.
    """
    sources: dict[str, Source] = await get_context().get_state(SOURCES_STATE) or {}
    with TemporaryDirectory(prefix="mcp-files-") as folder:
        path = Path(folder) / "file"
        try:
            source = sources.get(file.id)
            if source is None:
                raise internal("the files extension did not check this file")
            await _download(source, file, path)
        except FileTransferError as error:
            _LOGGER.warning("file transfer failed code=%s detail=%s", error.code, error.detail)
            raise
        yield path


async def _download(source: Source, file: FileInput, path: Path) -> None:
    digest, received = hashlib.sha256(), 0
    headers = {**source.headers, "accept-encoding": "identity"}
    try:
        # trust_env=False: a proxy from the environment would see the key.
        async with (
            httpx.AsyncClient(timeout=_TIMEOUT, trust_env=False) as client,
            client.stream("GET", source.url, headers=headers) as response,
        ):
            _check_status(response.status_code, file)
            with path.open("wb") as target:
                async for chunk in response.aiter_raw():
                    received += len(chunk)
                    if received > file.size:
                        raise FileTransferError(
                            "size_mismatch", f"{file.label} is larger than announced."
                        )
                    digest.update(chunk)
                    target.write(chunk)
    except httpx.HTTPError as error:
        # The error's text holds the link, and the link holds the key.
        if received:
            raise _interrupted(file, type(error).__name__) from None
        raise _unavailable(type(error).__name__) from None
    if received < file.size:
        raise _interrupted(file, f"{received} of {file.size} bytes")
    if file.digest and _encoded(digest.digest()) != file.digest.value.rstrip("="):
        raise FileTransferError("integrity", f"{file.label} failed its integrity check.")


def _check_status(status: int, file: FileInput) -> None:
    if status == 200:
        return
    if known := _BY_STATUS.get(status):
        code, message = known
        raise FileTransferError(code, message.format(file.label), detail=f"HTTP {status}")
    if status >= 500:
        raise _unavailable(f"HTTP {status}")
    raise internal(f"HTTP {status}")


def _interrupted(file: FileInput, detail: str) -> FileTransferError:
    return FileTransferError(
        "interrupted",
        f"{file.label} did not arrive completely. Call this tool again.",
        detail=detail,
    )


def _unavailable(detail: str) -> FileTransferError:
    return FileTransferError(
        "unavailable", "The file service is unavailable. Try again shortly.", detail=detail
    )


def _encoded(digest: bytes) -> str:
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")
