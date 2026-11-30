"""Where the next call continues: the filing date it reads back from, and how many filings of
that date it has already read. Several filings often share a date, so the date alone would read
some twice or skip them.
"""

import base64
import binascii
from datetime import date

from pydantic import BaseModel


class Position(BaseModel):
    cik: int
    until: date
    skip: int


class InvalidInsiderCursorError(Exception):
    def __init__(self) -> None:
        super().__init__(
            "The cursor is not one this tool gave for this company. Call again without it."
        )


def encode_cursor(position: Position) -> str:
    raw = f"{position.cik}|{position.until.isoformat()}|{position.skip}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str, *, cik: int) -> Position:
    try:
        cursor_cik, until, skip = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        position = Position(cik=int(cursor_cik), until=date.fromisoformat(until), skip=int(skip))
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise InvalidInsiderCursorError from error
    if position.cik != cik or position.skip < 0:
        raise InvalidInsiderCursorError
    return position
