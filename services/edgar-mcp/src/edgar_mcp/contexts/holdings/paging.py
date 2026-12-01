"""A quarter written `2026-Q3`, and a stateless cursor into one filing's positions."""

import base64
import binascii
from datetime import date
import re

from pydantic import BaseModel

from edgar_mcp.contexts.filings import InvalidCursorError

_QUARTER = re.compile(r"(\d{4})-Q([1-4])")
_FIRST_YEAR = 1993
_LAST_YEAR = 9996
_QUARTER_END = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}


class InvalidPeriodError(Exception):
    def __init__(self, period: str) -> None:
        super().__init__(f"'{period}' is not a quarter. Write it as `2026-Q3`.")


def quarter_end(quarter: str) -> date:
    match = _QUARTER.fullmatch(quarter.strip().upper())
    if match is None:
        raise InvalidPeriodError(quarter)
    year = int(match.group(1))
    if not _FIRST_YEAR <= year <= _LAST_YEAR:
        raise InvalidPeriodError(quarter)
    month, day = _QUARTER_END[int(match.group(2))]
    return date(year, month, day)


def quarter_name(day: date) -> str:
    return f"{day.year}-Q{(day.month - 1) // 3 + 1}"


_LATEST = "latest"


class Cursor(BaseModel):
    accession: str
    offset: int
    # Set by an answer for the latest report, which pages through the same report thereafter.
    latest: bool


def encode_cursor(accession: str, *, offset: int, latest: bool = False) -> str:
    fields = [accession, str(offset), *([_LATEST] if latest else [])]
    return base64.urlsafe_b64encode("|".join(fields).encode()).decode()


def read_cursor(cursor: str) -> Cursor:
    try:
        accession, offset, *marker = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise InvalidCursorError from error
    if marker not in ([], [_LATEST]) or not (offset.isascii() and offset.isdecimal()):
        raise InvalidCursorError
    return Cursor(accession=accession, offset=int(offset), latest=bool(marker))


def decode_cursor(cursor: str, *, accession: str) -> int:
    read = read_cursor(cursor)
    if read.accession != accession:
        raise InvalidCursorError
    return read.offset
