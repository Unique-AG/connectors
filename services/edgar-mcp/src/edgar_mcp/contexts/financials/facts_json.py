"""A company's facts as the SEC's companyfacts JSON holds them: per taxonomy and concept, one
list of facts per unit. The same figure appears once for every filing that reported it.
"""

from datetime import date
import gzip
from typing import ClassVar

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class Fact(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    # Absent for an instant, such as a balance-sheet date.
    start: date | None = None
    end: date
    val: float
    accn: str
    form: str
    filed: date
    # The fiscal year and period of the filing, not of the figure: a 10-K repeats prior years
    # under its own `fy`.
    fy: int | None = None
    fp: str | None = None


class Concept(BaseModel):
    label: str | None = None
    units: dict[str, list[Fact]] = {}


class CompanyFactsJson(BaseModel):
    entity_name: str = Field(default="", alias="entityName")
    # Taxonomy (`us-gaap`, `ifrs-full`, `dei`) to concept name to concept.
    facts: dict[str, dict[str, Concept]] = {}


def parse_company_facts(body: bytes) -> CompanyFactsJson:
    """The gzipped JSON a load stored. Slow for a large company: call it in a worker thread."""
    return CompanyFactsJson.model_validate_json(gzip.decompress(body))


def find_concept(facts: CompanyFactsJson, concept: str) -> Concept | None:
    """`concept` as `taxonomy:Name`, e.g. `us-gaap:Revenues`."""
    taxonomy, _, name = concept.partition(":")
    return facts.facts.get(taxonomy, {}).get(name)
