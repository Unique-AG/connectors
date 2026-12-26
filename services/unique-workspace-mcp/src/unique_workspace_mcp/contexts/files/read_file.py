from codecs import BOM_UTF16_BE
from codecs import BOM_UTF16_LE
from email.message import EmailMessage
from http import HTTPStatus
import re
from typing import Literal

from pydantic import BaseModel
from pydantic import Field
from pydantic import TypeAdapter

from unique_workspace_mcp.contexts.files.errors import FileSystemError
from unique_workspace_mcp.contexts.files.locate import locate_file
from unique_workspace_mcp.contexts.files.models import StoredFile
from unique_workspace_mcp.upstream import ContentText
from unique_workspace_mcp.upstream import Upstream
from unique_workspace_mcp.upstream import UpstreamError

_LARGEST_TEXT_BYTES = 10 * 1024 * 1024
_TEXT_TYPES = frozenset(
    {
        "application/json",
        "application/javascript",
        "application/sql",
        "application/x-sh",
        "application/x-yaml",
        "application/xml",
        "application/yaml",
    }
)
# Notes for the search index, which are not part of the document.
_INDEX_NOTES = re.compile(r"<\|(info|document)\|>.*?<\|/\1\|>", re.DOTALL)
_CONTENTS = TypeAdapter(list[ContentText])


async def read_file(upstream: Upstream, target: str, *, offset: int, max_chars: int) -> FileText:
    """The file's text from `offset`: a text file as it is stored, any other as the text Unique
    extracted from it.
    """
    file = await locate_file(upstream, target)
    if _is_text(file.info.mime_type):
        source, text = "file", await _stored_text(upstream, file)
    else:
        source, text = "extracted", await _extracted_text(upstream, file)
    end = min(offset + max_chars, len(text))
    return FileText(
        path=file.path,
        id=file.id,
        source=source,
        text=text[offset:end],
        total_chars=len(text),
        next_offset=end if end < len(text) else None,
    )


def _is_text(mime_type: str | None) -> bool:
    kind = (mime_type or "").partition(";")[0].strip().lower()
    return kind.startswith("text/") or kind in _TEXT_TYPES


async def _stored_text(upstream: Upstream, file: StoredFile) -> str:
    content = bytearray()
    async with upstream.open_file(file.id) as response:
        async for chunk in response.aiter_bytes():
            content += chunk
            if len(content) > _LARGEST_TEXT_BYTES:
                raise FileSystemError(
                    f"{file.path} is too large to read here. Create a download link instead."
                )
    return _decoded(bytes(content), file)


def _decoded(content: bytes, file: StoredFile) -> str:
    declared = EmailMessage()
    declared["Content-Type"] = file.info.mime_type or "text/plain"
    charset = declared.get_content_charset()
    if charset is None:
        charset = "utf-16" if content.startswith((BOM_UTF16_LE, BOM_UTF16_BE)) else "utf-8"
    try:
        return content.decode(charset, errors="replace").removeprefix("\ufeff")
    except LookupError:
        raise FileSystemError(
            f"{file.path} is in an encoding this service cannot read, {charset}. Create a "
            "download link instead."
        ) from None


async def _extracted_text(upstream: Upstream, file: StoredFile) -> str:
    no_text = FileSystemError(
        f"Unique has no text for {file.path} (ingestion state: "
        f"{file.info.ingestion_state or 'unknown'}). Create a download link to get the file itself."
    )
    try:
        contents = await upstream.request(
            "POST", "/content/search", _CONTENTS, json={"where": {"id": {"equals": file.id}}}
        )
    except UpstreamError as error:
        if error.status_code in {HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY}:
            raise no_text from None
        raise
    chunks = sorted(
        (chunk for content in contents if content.id == file.id for chunk in content.chunks),
        key=lambda chunk: chunk.order or 0,
    )
    if not chunks:
        raise no_text
    return "\n".join(_INDEX_NOTES.sub("", chunk.text).strip() for chunk in chunks)


class FileText(BaseModel):
    """Part of a file's text."""

    path: str = Field(description="The file's path.")
    id: str = Field(description="The file's id.")
    source: Literal["file", "extracted"] = Field(
        description="`file` for a text file's own content, `extracted` for the text Unique took "
        "out of a document such as a PDF, without its layout."
    )
    text: str = Field(description="The text from the requested offset.")
    total_chars: int = Field(description="How many characters the whole text has.")
    next_offset: int | None = Field(
        description="Pass it as offset to read on. Null once the end is reached."
    )
