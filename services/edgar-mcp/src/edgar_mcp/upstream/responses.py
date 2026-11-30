"""The SEC's JSON, as models. Field names follow Python; the SEC's own are the aliases."""

from datetime import date
from typing import Annotated, ClassVar

from pydantic import AfterValidator
from pydantic import AliasChoices
from pydantic import AwareDatetime
from pydantic import BaseModel
from pydantic import BeforeValidator
from pydantic import ConfigDict
from pydantic import Field
from pydantic.alias_generators import to_camel


def _empty_as_none(value: object) -> object:
    return None if value == "" else value


OptionalDate = Annotated[date | None, BeforeValidator(_empty_as_none)]


def _decimal_only(ciks: list[str]) -> list[str]:
    return [cik for cik in ciks if cik.isascii() and cik.isdecimal()]


class _SecModel(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, frozen=True
    )


class Fetched[T](BaseModel):
    """An SEC answer and when it was fetched, which may be earlier than now: it was cached."""

    value: T
    fetched_at: AwareDatetime


class CompanyTicker(BaseModel):
    """An entry of `company_tickers.json`. A company with several listed classes has one each."""

    cik: int = Field(validation_alias=AliasChoices("cik_str", "cik"))
    ticker: str
    title: str


class FundTicker(BaseModel):
    """A share class of a mutual fund or ETF, from `company_tickers_mf.json`. The file names no
    fund: `cik` is the trust that files for it.
    """

    cik: int
    series_id: str
    class_id: str
    symbol: str


class FundTickersFile(BaseModel):
    fields: list[str]
    data: list[tuple[int, str, str, str]]


class FilingColumns(_SecModel):
    """Filings as the SEC lists them: one list per field, newest first, all of one length."""

    accession_number: list[str]
    filing_date: list[date]
    report_date: list[OptionalDate]
    form: list[str]
    items: list[str]
    primary_document: list[str]
    primary_doc_description: list[str]


class SubmissionsFile(_SecModel):
    """A page of a company's older filings, beyond the newest thousand or so."""

    name: str
    filing_count: int
    filing_from: date
    filing_to: date


class SubmissionsFilings(_SecModel):
    recent: FilingColumns
    files: list[SubmissionsFile] = []


class Submissions(_SecModel):
    """A company's `submissions` JSON: who it is and its newest filings."""

    name: str
    tickers: list[str] = []
    exchanges: list[str | None] = []
    sic_description: str | None = None
    fiscal_year_end: str | None = None
    filings: SubmissionsFilings


class SearchTotal(BaseModel):
    value: int
    relation: str = Field(description="`eq` when `value` is exact, `gte` past 10,000.")


class SearchSource(BaseModel):
    """What full-text search keeps of a matching document. The SEC's names, in snake case."""

    # A malformed CIK is dropped, so a hit left without one is skipped rather than failing.
    ciks: Annotated[list[str], AfterValidator(_decimal_only)]
    display_names: list[str]
    form: str
    file_type: str | None = None
    file_description: str | None = None
    xsl: str | None = None
    file_date: date
    period_ending: OptionalDate = None
    items: list[str] = []


class SearchHit(BaseModel):
    id: str = Field(
        alias="_id",
        description="`{accession}:{file}`, e.g. `0000320193-26-000026:aapl-20260926.htm`.",
    )
    source: SearchSource = Field(alias="_source")


class SearchHits(BaseModel):
    total: SearchTotal
    hits: list[SearchHit]


class SearchPage(BaseModel):
    """A page of up to 100 documents from EDGAR full-text search, most relevant first."""

    hits: SearchHits


class EntitySource(BaseModel):
    entity: str = Field(description="The name, with its tickers in brackets when it has any.")
    tickers: str | None = None


class EntityHit(BaseModel):
    cik: int = Field(alias="_id")
    source: EntitySource = Field(alias="_source")


class EntityHits(BaseModel):
    total: SearchTotal
    hits: list[EntityHit]


class EntityPage(BaseModel):
    """The SEC's name lookup: the 10 filers that best match, people included."""

    hits: EntityHits


class FrameFact(_SecModel):
    """One company's figure in a frame: the one it reported for the period that best fits the
    frame's calendar period.
    """

    accn: str
    cik: int
    entity_name: str
    # Absent for an instant, such as a balance-sheet date.
    start: date | None = None
    end: date
    val: float


class Frame(_SecModel):
    """One concept's figure for every company that reported it, for one calendar period."""

    label: str = ""
    data: list[FrameFact]
