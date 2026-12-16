from datetime import date
import re
from typing import Annotated, ClassVar, Literal, Self

from pydantic import AfterValidator
from pydantic import AliasGenerator
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator
from pydantic.alias_generators import to_camel

type Language = Literal["de", "fr", "it", "en"]

_VENDOR_NAMES = ConfigDict(
    alias_generator=AliasGenerator(validation_alias=to_camel), validate_by_name=True
)


class Localized(BaseModel):
    de: str | None = None
    fr: str | None = None
    it: str | None = None
    en: str | None = None

    def pick(self, language: Language) -> str | None:
        """The text in `language`, else in German, else in any language it has."""
        texts = {"de": self.de, "fr": self.fr, "it": self.it, "en": self.en}
        return texts[language] or next((text for text in texts.values() if text), None)


class LegalForm(BaseModel):
    id: int
    name: Localized
    kurzform: Localized = Field(default_factory=Localized)


class FirmRef(BaseModel):
    """A firm as a search row lists it, and as a detail names a related firm."""

    model_config: ClassVar[ConfigDict] = _VENDOR_NAMES

    name: str
    ehraid: int
    uid: str | None = None
    uid_formatted: str | None = None
    chid: str | None = None
    chid_formatted: str | None = None
    legal_seat: str | None = None
    legal_form_id: int | None = None
    status: str | None = None
    shab_date: date | None = None
    delete_date: date | None = None
    cantonal_excerpt_web: str | None = None

    @model_validator(mode="after")
    def _chid_from_formatted(self) -> Self:
        if not self.chid and self.chid_formatted:
            self.chid = re.sub(r"[^0-9A-Z]", "", self.chid_formatted.upper())
        return self


def _unique(firms: list[FirmRef]) -> list[FirmRef]:
    return list({firm.ehraid: firm for firm in firms}.values())


# Zefix repeats an entry in a detail's lists, such as a branch it records twice.
type FirmRefs = Annotated[list[FirmRef], AfterValidator(_unique)]


class Address(BaseModel):
    model_config: ClassVar[ConfigDict] = _VENDOR_NAMES

    care_of: str | None = None
    street: str | None = None
    house_number: str | None = None
    addon: str | None = None
    po_box: str | None = None
    swiss_zip_code: str | None = None
    town: str | None = None


class OldName(BaseModel):
    name: str


class Firm(FirmRef):
    """A firm's detail. `auditFirmFor`, which can list thousands of clients, is left out."""

    purpose: str | None = None
    address: Address | None = None
    main_offices: FirmRefs | None = None
    further_main_offices: FirmRefs | None = None
    branch_offices: FirmRefs | None = None
    has_taken_over: FirmRefs | None = None
    was_taken_over_by: FirmRefs | None = None
    audit_firms: FirmRefs | None = None
    old_names: list[OldName] | None = None


class SearchPage(BaseModel):
    model_config: ClassVar[ConfigDict] = _VENDOR_NAMES

    firms: list[FirmRef] = Field(validation_alias="list")
    has_more_results: bool = False


class SearchQuery(BaseModel):
    """The body of `POST /firm/search.json`. The API ignores an offset, so there is none."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        alias_generator=AliasGenerator(serialization_alias=to_camel)
    )

    name: str | None
    active_only: bool
    language_key: Language
    max_entries: int
    legal_forms: list[int] | None
    registry_offices: list[int] | None
