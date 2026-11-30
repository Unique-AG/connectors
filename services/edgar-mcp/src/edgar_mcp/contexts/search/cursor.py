"""Where a search continues: the next document's offset, and a fingerprint of the search it
belongs to. The query itself stays out of the cursor.
"""

import base64
import binascii
import hashlib

from pydantic import BaseModel

from edgar_mcp.contexts.filings import InvalidCursorError


class SearchSpec(BaseModel):
    query: str
    ciks: list[int]
    forms: list[str]
    since: str
    until: str

    def fingerprint(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


def encode_cursor(spec: SearchSpec, *, offset: int) -> str:
    return base64.urlsafe_b64encode(f"{spec.fingerprint()}|{offset}".encode()).decode()


def decode_cursor(cursor: str, *, spec: SearchSpec) -> int:
    """The offset `cursor` continues from. A cursor of another search is an InvalidCursorError."""
    try:
        fingerprint, offset = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise InvalidCursorError from error
    if fingerprint != spec.fingerprint() or not offset.isdigit():
        raise InvalidCursorError
    return int(offset)
