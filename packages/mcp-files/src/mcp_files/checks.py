from fnmatch import fnmatch
from pathlib import PurePath
from typing import NamedTuple
from urllib.parse import parse_qs
from urllib.parse import quote
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel
from pydantic import ValidationError

from mcp_files.errors import FileTransferError
from mcp_files.errors import internal
from mcp_files.errors import megabytes
from mcp_files.models import FileInput
from mcp_files.models import FileRules
from mcp_files.models import UploadLink

_ALLOWED_HEADERS = frozenset({"if-match"})


class _FilesMeta(BaseModel):
    uploads: list[UploadLink] = []


class Source(NamedTuple):
    """A checked link: its address is ours, only the key came from the caller."""

    url: str
    headers: dict[str, str]


def check_metadata(value: object, rules: FileRules) -> FileInput:
    if isinstance(value, dict) and "data" in value:
        raise FileTransferError(
            "inline_data", "Inline file data is not supported. Send the file through node-chat."
        )
    try:
        file = FileInput.model_validate(value)
    except ValidationError as error:
        raise internal(f"malformed file argument: {_fields(error)}") from None
    if file.size == 0:
        raise FileTransferError("empty", f"{file.label} is empty.")
    if rules.max_size is not None and file.size > rules.max_size:
        size, limit = megabytes(file.size), megabytes(rules.max_size)
        if size == limit:
            size, limit = f"{file.size} bytes", f"{rules.max_size} bytes"
        raise FileTransferError(
            "too_big", f"{file.label} is {size}. This tool accepts up to {limit}."
        )
    if rules.accept and not _is_accepted(file, rules.accept):
        suffix = PurePath(file.name or "").suffix
        kind = f"is a {suffix} file" if suffix else f"has type {file.mime_type}"
        raise FileTransferError(
            "wrong_type",
            f"{file.label} {kind}. This tool accepts: {', '.join(rules.accept)}.",
        )
    return file


def read_links(meta: object) -> dict[str, UploadLink]:
    try:
        links = _FilesMeta.model_validate(meta or {}).uploads
    except ValidationError as error:
        raise internal(f"malformed uploads: {_fields(error)}") from None
    by_id = {link.file_id: link for link in links}
    if len(by_id) != len(links):
        raise internal("two uploads share a fileId")
    return by_id


def check_link(link: UploadLink | None, stream_url: str) -> Source:
    """Any client can send a link, so its address must be exactly the configured one,
    and only `If-Match` passes.
    """
    if link is None:
        raise internal("no upload link for the file")
    try:
        sent, ours = httpx.URL(link.url), httpx.URL(stream_url)
        query = parse_qs(urlsplit(link.url).query, keep_blank_values=True)
    except httpx.InvalidURL, ValueError:
        raise internal("upload link is not a URL") from None
    if sent.userinfo or sent.copy_with(query=None, fragment=None) != ours:
        raise internal("upload link is not the configured stream address")
    keys = query.pop("key", [])
    if len(keys) != 1 or not keys[0] or query:
        raise internal("upload link must carry one key and nothing else")
    headers = {name.lower(): value for name, value in link.headers.items()}
    if refused := headers.keys() - _ALLOWED_HEADERS:
        raise internal(f"upload link carries refused headers: {', '.join(sorted(refused))}")
    if not all(value.isascii() and value.isprintable() for value in headers.values()):
        raise internal("upload link header value is not printable ASCII")
    return Source(url=f"{stream_url}?key={quote(keys[0], safe='')}", headers=headers)


def _is_accepted(file: FileInput, accept: tuple[str, ...]) -> bool:
    name, kind = (file.name or "").lower(), file.mime_type.partition(";")[0].strip().lower()
    # No name, no extension to judge: the tool checks the name it ends up using.
    if not name and any(entry.startswith(".") for entry in accept):
        return True
    return any(
        name.endswith(entry.lower()) if entry.startswith(".") else fnmatch(kind, entry.lower())
        for entry in accept
    )


def _fields(error: ValidationError) -> str:
    """Which fields were wrong, without their values: a link's value is a secret."""
    return ", ".join(".".join(map(str, item["loc"])) or "value" for item in error.errors())
