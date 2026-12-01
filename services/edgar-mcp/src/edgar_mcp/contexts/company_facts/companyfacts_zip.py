"""Reads companyfacts.zip as the rows `company_facts` stores, one entry at a time.

The ZIP's directory, at the end of the file, lists every entry with its name, date, offset,
sizes and CRC-32. Opening the file reads only that, so `entries` walks every company and the
date of its data before any body is read, and a load picks the ones that changed as it goes.

`read_chunks` reads the bodies of the entries it is given, a chunk of about `max_bytes` at a
time, so memory holds one chunk and never the file. A deflated entry is a raw deflate stream, and
a gzip member is the same stream between a 10-byte header and a trailer of the CRC-32 and the
size, which the directory gives. So the stored body is the entry's bytes copied between those,
not compressed again. Each entry is still decompressed once, to check its CRC-32 and size before
it is stored, and to read the company's name from the start of its JSON. A corrupt entry fails
the whole load, so the next try reads the file again: a new download, or the same
`COMPANY_FACTS_ZIP_PATH` file in local development.
"""

from collections.abc import Iterable, Iterator
from datetime import datetime
import gzip
import re
import struct
from typing import BinaryIO, ClassVar
import zipfile
import zlib

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import TypeAdapter

from edgar_mcp.persistence import CompanyFactsEntry

_ENTRY_NAME = re.compile(r"CIK(\d{10})\.json")
# A local file header is 30 bytes, its name's and extra field's lengths in its last four.
_LOCAL_HEADER_BYTES = 30
_LOCAL_SIGNATURE = b"PK\x03\x04"
_GZIP_HEADER = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff"
# The SEC writes `cik` and `entityName` before `facts`, so the first few KB hold the name.
_NAME = re.compile(rb'"entityName"\s*:\s*("(?:[^"\\]|\\.)*")')
_NAME_PREFIX_BYTES = 4096


class CompanyFactsZip:
    """An open companyfacts.zip, read from `file`. Building one reads the ZIP's directory."""

    def __init__(self, file: BinaryIO) -> None:
        self._file: BinaryIO = file
        self._directory: list[zipfile.ZipInfo] = zipfile.ZipFile(file).infolist()

    def entries(self) -> Iterator[ZipEntry]:
        """Every company's entry, in the file's order, as the directory gives it. Entries not
        named like `CIK0000320193.json` are skipped.
        """
        for info in self._directory:
            if match := _ENTRY_NAME.fullmatch(info.filename):
                yield ZipEntry.of(int(match.group(1)), info)

    def entry_count(self) -> int:
        return sum(1 for info in self._directory if _ENTRY_NAME.fullmatch(info.filename))

    def read_chunks(
        self, entries: Iterable[ZipEntry], /, *, max_bytes: int
    ) -> Iterator[list[CompanyFactsEntry]]:
        """`entries`, checked and gzipped, in chunks whose compressed bodies reach about
        `max_bytes`. Each chunk is read when it is asked for, and `entries` is consumed as it
        goes, so it may itself be lazy.
        """
        chunk: list[CompanyFactsEntry] = []
        chunk_bytes = 0
        for zip_entry in entries:
            entry = self._read(zip_entry)
            chunk.append(entry)
            chunk_bytes += len(entry.body)
            if chunk_bytes >= max_bytes:
                yield chunk
                chunk, chunk_bytes = [], 0
        if chunk:
            yield chunk

    def _read(self, zip_entry: ZipEntry) -> CompanyFactsEntry:
        stored = self._stored_bytes(zip_entry)
        try:
            content = zlib.decompress(stored, -zlib.MAX_WBITS) if zip_entry.deflated else stored
        except zlib.error as error:
            raise CorruptCompanyFactsError(zip_entry.cik) from error
        if zlib.crc32(content) != zip_entry.crc or len(content) != zip_entry.json_bytes:
            raise CorruptCompanyFactsError(zip_entry.cik)
        if zip_entry.deflated:
            trailer = struct.pack("<II", zip_entry.crc, zip_entry.json_bytes & 0xFFFFFFFF)
            body = _GZIP_HEADER + stored + trailer
        else:
            body = gzip.compress(stored)
        return CompanyFactsEntry(
            cik=zip_entry.cik,
            entity_name=_entity_name(content),
            zip_entry_date=zip_entry.entry_date,
            json_bytes=zip_entry.json_bytes,
            body=body,
        )

    def _stored_bytes(self, zip_entry: ZipEntry) -> bytes:
        """The entry's bytes as stored, after its local header, whose name and extra field may
        differ in length from the directory's.
        """
        self._file.seek(zip_entry.header_offset)
        header = self._file.read(_LOCAL_HEADER_BYTES)
        if header[:4] != _LOCAL_SIGNATURE:
            raise CorruptCompanyFactsError(zip_entry.cik)
        name_length = int.from_bytes(header[26:28], "little")
        extra_length = int.from_bytes(header[28:30], "little")
        self._file.seek(zip_entry.header_offset + _LOCAL_HEADER_BYTES + name_length + extra_length)
        return self._file.read(zip_entry.stored_bytes)


def _entity_name(content: bytes) -> str:
    if match := _NAME.search(content[:_NAME_PREFIX_BYTES]):
        return _JSON_STRING.validate_json(match.group(1))
    return _EntityName.model_validate_json(content).entityName


_JSON_STRING = TypeAdapter(str)


class ZipEntry(BaseModel):
    """A company's entry in the ZIP's directory: where its bytes are, and what they must check
    out to.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    cik: int
    # The entry's date, which the ZIP gives without a time zone. It changes when the company's
    # data does.
    entry_date: datetime
    header_offset: int
    stored_bytes: int
    json_bytes: int
    crc: int
    deflated: bool

    @classmethod
    def of(cls, cik: int, info: zipfile.ZipInfo) -> ZipEntry:
        if info.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
            raise CorruptCompanyFactsError(cik)
        return cls(
            cik=cik,
            entry_date=datetime(*info.date_time),
            header_offset=info.header_offset,
            stored_bytes=info.compress_size,
            json_bytes=info.file_size,
            crc=info.CRC,
            deflated=info.compress_type == zipfile.ZIP_DEFLATED,
        )


class _EntityName(BaseModel):
    entityName: str = ""  # noqa: N815 - the SEC's field name


class CorruptCompanyFactsError(Exception):
    """An entry of companyfacts.zip does not match the ZIP's directory, or is compressed in a
    way the SEC does not use.
    """

    def __init__(self, cik: int) -> None:
        super().__init__(f"The entry of CIK {cik} in companyfacts.zip is corrupt")
