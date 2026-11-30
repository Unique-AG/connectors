"""Reads companyfacts.zip entries as gzipped JSON without decompressing them: a ZIP entry is a
raw deflate stream, and a gzip member is the same stream between a header and a trailer of its
CRC and size, which the ZIP's directory already holds.
"""

from datetime import datetime
import gzip
import re
import struct
from typing import BinaryIO
import zipfile
import zlib

from pydantic import BaseModel
from pydantic import TypeAdapter

from edgar_mcp.persistence import CompanyFactsEntry

# A local file header is 30 bytes, its name's and extra field's lengths in its last four.
_LOCAL_HEADER_BYTES = 30
_LOCAL_SIGNATURE = b"PK\x03\x04"
_GZIP_HEADER = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff"
_ENTRY_NAME = re.compile(r"CIK(\d{10})\.json")
# The SEC writes `cik` and `entityName` before `facts`, so the first few KB hold the name.
_NAME = re.compile(rb'"entityName"\s*:\s*("(?:[^"\\]|\\.)*")')
_NAME_PREFIX_BYTES = 4096


def company_entries(archive: zipfile.ZipFile) -> dict[int, zipfile.ZipInfo]:
    """Every company's entry, by CIK. Entries not named like `CIK0000320193.json` are skipped."""
    entries: dict[int, zipfile.ZipInfo] = {}
    for info in archive.infolist():
        if match := _ENTRY_NAME.fullmatch(info.filename):
            entries[int(match.group(1))] = info
    return entries


def entry_date(info: zipfile.ZipInfo) -> datetime:
    return datetime(*info.date_time)


def read_entries(
    file: BinaryIO, infos: list[tuple[int, zipfile.ZipInfo]]
) -> list[CompanyFactsEntry]:
    """The entries `infos` names, read from the ZIP `file`, with their JSON gzipped."""
    return [_read_entry(file, cik, info) for cik, info in infos]


def _read_entry(file: BinaryIO, cik: int, info: zipfile.ZipInfo) -> CompanyFactsEntry:
    raw = _raw_data(file, info)
    if info.compress_type == zipfile.ZIP_DEFLATED:
        body = _GZIP_HEADER + raw + struct.pack("<II", info.CRC, info.file_size & 0xFFFFFFFF)
        prefix = zlib.decompressobj(-zlib.MAX_WBITS).decompress(raw, _NAME_PREFIX_BYTES)
    else:
        assert info.compress_type == zipfile.ZIP_STORED, f"unexpected compression of {cik}"
        body = gzip.compress(raw)
        prefix = raw[:_NAME_PREFIX_BYTES]
    return CompanyFactsEntry(
        cik=cik,
        entity_name=_entity_name(prefix, body),
        zip_entry_date=entry_date(info),
        json_bytes=info.file_size,
        body=body,
    )


def _raw_data(file: BinaryIO, info: zipfile.ZipInfo) -> bytes:
    """The entry's data as stored, after its local header, whose name and extra field may differ
    in length from the central directory's.
    """
    file.seek(info.header_offset)
    header = file.read(_LOCAL_HEADER_BYTES)
    assert header[:4] == _LOCAL_SIGNATURE, f"no local header for {info.filename}"
    name_length = int.from_bytes(header[26:28], "little")
    extra_length = int.from_bytes(header[28:30], "little")
    file.seek(info.header_offset + _LOCAL_HEADER_BYTES + name_length + extra_length)
    return file.read(info.compress_size)


def _entity_name(prefix: bytes, body: bytes) -> str:
    if match := _NAME.search(prefix):
        return _JSON_STRING.validate_json(match.group(1))
    return _EntityName.model_validate_json(gzip.decompress(body)).entityName


_JSON_STRING = TypeAdapter(str)


class _EntityName(BaseModel):
    entityName: str = ""  # noqa: N815 - the SEC's field name
