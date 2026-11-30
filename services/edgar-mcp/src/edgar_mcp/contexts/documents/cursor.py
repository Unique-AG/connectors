"""A position in a filing: document, section and page offset, as an opaque cursor."""

import base64
import binascii

from pydantic import BaseModel

from edgar_mcp.contexts.filings import InvalidCursorError


class Position(BaseModel):
    accession: str
    file: str
    section: str
    offset: int


def encode_cursor(position: Position) -> str:
    raw = "|".join([position.accession, position.file, position.section, str(position.offset)])
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str, *, accession: str) -> Position:
    try:
        parts = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
    except (binascii.Error, UnicodeDecodeError) as error:
        raise InvalidCursorError from error
    if (
        len(parts) != 4
        or parts[0] != accession
        or not (parts[3].isascii() and parts[3].isdecimal())
    ):
        raise InvalidCursorError
    return Position(accession=parts[0], file=parts[1], section=parts[2], offset=int(parts[3]))
