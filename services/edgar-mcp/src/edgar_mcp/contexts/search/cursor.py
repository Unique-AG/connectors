"""A search cursor holds the next offset, the end date and a fingerprint of the search, never the
query.
"""

import base64
import binascii
from datetime import date
import hashlib

from pydantic import BaseModel

from edgar_mcp.contexts.filings import InvalidCursorError


class SearchSpec(BaseModel):
    """A search as asked."""

    query: str
    ciks: list[int]
    forms: list[str]
    since: date | None
    until: date | None

    def fingerprint(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


class SearchPosition(BaseModel):
    offset: int
    # The day the search ends: `until`, or for an open end the day of its first page, so every
    # page of one search reads the same dates.
    until: date | None


def encode_cursor(spec: SearchSpec, position: SearchPosition) -> str:
    until = position.until.isoformat() if position.until else ""
    return base64.urlsafe_b64encode(
        f"{spec.fingerprint()}|{position.offset}|{until}".encode()
    ).decode()


def decode_cursor(cursor: str, *, spec: SearchSpec) -> SearchPosition:
    """Where `cursor` continues. A cursor of another search is an InvalidCursorError."""
    try:
        fingerprint, offset, until = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        end = date.fromisoformat(until) if until else None
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise InvalidCursorError from error
    dated = spec.since is not None or spec.until is not None
    if (
        fingerprint != spec.fingerprint()
        or not (offset.isascii() and offset.isdecimal())
        or dated != (end is not None)
        or (spec.until is not None and end != spec.until)
    ):
        raise InvalidCursorError
    return SearchPosition(offset=int(offset), until=end)
