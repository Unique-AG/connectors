"""What the holdings tools share: a quarter written `2026-Q3`, and a stateless cursor into one
filing's positions, largest first. A filing never changes, so a cursor always opens the same page.
"""

import base64
import binascii
from datetime import date
import re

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


def encode_cursor(accession: str, *, offset: int) -> str:
    return base64.urlsafe_b64encode(f"{accession}|{offset}".encode()).decode()


def decode_cursor(cursor: str, *, accession: str) -> int:
    try:
        cursor_accession, offset = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise InvalidCursorError from error
    if cursor_accession != accession or not (offset.isascii() and offset.isdecimal()):
        raise InvalidCursorError
    return int(offset)
