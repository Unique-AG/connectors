"""Reads companyfacts.zip as the rows `company_facts` stores, a chunk at a time.

The ZIP's directory, at the end of the file, lists every entry with its name, date, offset,
sizes and CRC-32. `companies` reads only that, so a load knows every company and the date of its
data before reading any body, and picks the ones that changed.

`read_chunks` then reads those entries' bodies, a chunk of about `max_bytes` at a time, so memory
holds one chunk and never the file. A deflated entry is a raw deflate stream, and a gzip member
is the same stream between a 10-byte header and a trailer of the CRC-32 and the size, which the
directory gives. So the stored body is the entry's bytes copied between those, not compressed
again. Each entry is still decompressed once, to check its CRC-32 and size before it is stored,
and to read the company's name from the start of its JSON. A corrupt entry fails the whole load,
so the next one downloads the file again.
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
    """An open companyfacts.zip, read from `file`."""

    def __init__(self, file: BinaryIO) -> None:
        self._file: BinaryIO = file

    def companies(self) -> list[ZipCompany]:
        """Every company's entry, from the ZIP's directory. Entries not named like
        `CIK0000320193.json` are skipped.
        """
        with zipfile.ZipFile(self._file) as archive:
            return [
                ZipCompany.of(int(match.group(1)), info)
                for info in archive.infolist()
                if (match := _ENTRY_NAME.fullmatch(info.filename))
            ]

    def read_chunks(
        self, companies: Iterable[ZipCompany], /, *, max_bytes: int
    ) -> Iterator[list[CompanyFactsEntry]]:
        """The entries of `companies`, checked and gzipped, in chunks whose compressed bodies
        reach about `max_bytes`, read as each chunk is asked for.
        """
        chunk: list[CompanyFactsEntry] = []
        chunk_bytes = 0
        for company in companies:
            entry = self._read(company)
            chunk.append(entry)
            chunk_bytes += len(entry.body)
            if chunk_bytes >= max_bytes:
                yield chunk
                chunk, chunk_bytes = [], 0
        if chunk:
            yield chunk

    def _read(self, company: ZipCompany) -> CompanyFactsEntry:
        stored = self._stored_bytes(company)
        try:
            content = zlib.decompress(stored, -zlib.MAX_WBITS) if company.deflated else stored
        except zlib.error as error:
            raise CorruptCompanyFactsError(company.cik) from error
        if zlib.crc32(content) != company.crc or len(content) != company.json_bytes:
            raise CorruptCompanyFactsError(company.cik)
        if company.deflated:
            trailer = struct.pack("<II", company.crc, company.json_bytes & 0xFFFFFFFF)
            body = _GZIP_HEADER + stored + trailer
        else:
            body = gzip.compress(stored)
        return CompanyFactsEntry(
            cik=company.cik,
            entity_name=_entity_name(content),
            zip_entry_date=company.entry_date,
            json_bytes=company.json_bytes,
            body=body,
        )

    def _stored_bytes(self, company: ZipCompany) -> bytes:
        """The entry's bytes as stored, after its local header, whose name and extra field may
        differ in length from the directory's.
        """
        self._file.seek(company.header_offset)
        header = self._file.read(_LOCAL_HEADER_BYTES)
        if header[:4] != _LOCAL_SIGNATURE:
            raise CorruptCompanyFactsError(company.cik)
        name_length = int.from_bytes(header[26:28], "little")
        extra_length = int.from_bytes(header[28:30], "little")
        self._file.seek(company.header_offset + _LOCAL_HEADER_BYTES + name_length + extra_length)
        return self._file.read(company.stored_bytes)


def _entity_name(content: bytes) -> str:
    if match := _NAME.search(content[:_NAME_PREFIX_BYTES]):
        return _JSON_STRING.validate_json(match.group(1))
    return _EntityName.model_validate_json(content).entityName


_JSON_STRING = TypeAdapter(str)


class ZipCompany(BaseModel):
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
    def of(cls, cik: int, info: zipfile.ZipInfo) -> ZipCompany:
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
