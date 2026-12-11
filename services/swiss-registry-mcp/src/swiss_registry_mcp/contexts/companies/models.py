from datetime import date

from pydantic import BaseModel
from pydantic import Field

from swiss_registry_mcp import upstream
from swiss_registry_mcp.contexts.sources import Source
from swiss_registry_mcp.contexts.sources import ZEFIX_SOURCE

MAX_LISTED = 20

_STATUSES = {"EXISTIEREND": "active", "IN_AUFLOESUNG": "in_liquidation", "GELOESCHT": "deleted"}


class CompanyNotFoundError(Exception):
    """No company in the register has the identifier asked for."""


class CompanyRef(BaseModel):
    """A company as another entry names it."""

    name: str = Field(description="The registered name.")
    uid: str | None = Field(description="The UID, such as CHE-123.456.789. Null for old entries.")
    legal_seat: str | None = Field(description="The municipality of the registered seat.")
    status: str | None = Field(
        description="active, in_liquidation or deleted, or Zefix's own word for another state."
    )


class CompanySummary(CompanyRef):
    """A company as a search lists it."""

    chid: str | None = Field(description="The CH-ID, such as CH-123-4567890-1.")
    legal_form: str | None = Field(description="The legal form, in the requested language.")
    legal_form_id: int | None = Field(description="The legal form's id, as `list_legal_forms`.")
    last_sogc_publication: date | None = Field(
        description="The day of the entry's latest notice in the gazette of commerce (SOGC)."
    )
    deletion_date: date | None = Field(description="The day it left the register, if it did.")
    register_excerpt_url: str | None = Field(
        description="The cantonal register's excerpt, with the board and the signatories."
    )


class Capped[T](BaseModel):
    items: list[T] = Field(description=f"At most the first {MAX_LISTED}, in Zefix's order.")
    total: int = Field(description="How many Zefix lists, so `total - len(items)` were cut.")


class Address(BaseModel):
    """The address of the registered seat."""

    care_of: str | None = Field(description="The c/o line.")
    street: str | None = Field(description="The street and house number.")
    addon: str | None = Field(description="An extra address line.")
    po_box: str | None = Field(description="The post office box.")
    zip_code: str | None = Field(description="The Swiss postal code.")
    town: str | None = Field(description="The town.")


class CompanyDetail(CompanySummary):
    """A company's register entry. Zefix's public data holds no capital and no board."""

    purpose: str | None = Field(description="The purpose, as registered, often in German.")
    address: Address | None
    head_office: CompanyRef | None = Field(
        description="The head office, when this entry is a branch. Null for a head office."
    )
    further_head_offices: Capped[CompanyRef] = Field(
        description="Other seats registered under the same UID."
    )
    branch_offices: Capped[CompanyRef] = Field(
        description="Branches, deleted ones included. `get_company_structure` adds addresses."
    )
    has_taken_over: Capped[CompanyRef] = Field(description="Companies it absorbed.")
    taken_over_by: Capped[CompanyRef] = Field(description="Companies that absorbed it.")
    audit_firms: Capped[CompanyRef] = Field(description="Its auditors.")
    earlier_names: Capped[str] = Field(description="Names it was registered under before.")
    source: Source


def company_ref(firm: upstream.FirmRef) -> CompanyRef:
    return CompanyRef(
        name=firm.name,
        uid=_uid(firm),
        legal_seat=firm.legal_seat,
        status=_status(firm),
    )


def company_summary(firm: upstream.FirmRef, legal_forms: dict[int, str]) -> CompanySummary:
    return CompanySummary(
        name=firm.name,
        uid=_uid(firm),
        legal_seat=firm.legal_seat,
        status=_status(firm),
        chid=firm.chid_formatted or firm.chid,
        legal_form=None if firm.legal_form_id is None else legal_forms.get(firm.legal_form_id),
        legal_form_id=firm.legal_form_id,
        last_sogc_publication=firm.shab_date,
        deletion_date=firm.delete_date,
        register_excerpt_url=firm.cantonal_excerpt_web,
    )


def company_detail(firm: upstream.Firm, legal_forms: dict[int, str]) -> CompanyDetail:
    summary = company_summary(firm, legal_forms)
    return CompanyDetail(
        name=summary.name,
        uid=summary.uid,
        legal_seat=summary.legal_seat,
        status=summary.status,
        chid=summary.chid,
        legal_form=summary.legal_form,
        legal_form_id=summary.legal_form_id,
        last_sogc_publication=summary.last_sogc_publication,
        deletion_date=summary.deletion_date,
        register_excerpt_url=summary.register_excerpt_url,
        purpose=firm.purpose,
        address=address(firm.address),
        head_office=company_ref(firm.main_offices[0]) if firm.main_offices else None,
        further_head_offices=capped_refs(firm.further_main_offices),
        branch_offices=capped_refs(firm.branch_offices),
        has_taken_over=capped_refs(firm.has_taken_over),
        taken_over_by=capped_refs(firm.was_taken_over_by),
        audit_firms=capped_refs(firm.audit_firms),
        earlier_names=Capped[str](
            items=[old.name for old in (firm.old_names or [])[:MAX_LISTED]],
            total=len(firm.old_names or []),
        ),
        source=ZEFIX_SOURCE,
    )


def capped_refs(firms: list[upstream.FirmRef] | None) -> Capped[CompanyRef]:
    firms = firms or []
    return Capped[CompanyRef](
        items=[company_ref(firm) for firm in firms[:MAX_LISTED]], total=len(firms)
    )


def address(given: upstream.Address | None) -> Address | None:
    if given is None:
        return None
    street = " ".join(filter(None, [given.street, given.house_number]))
    lines = (given.care_of, street, given.addon, given.po_box, given.swiss_zip_code, given.town)
    # A deleted entry keeps an address whose every field is empty.
    if not any(lines):
        return None
    care_of, street, addon, po_box, zip_code, town = (line or None for line in lines)
    return Address(
        care_of=care_of, street=street, addon=addon, po_box=po_box, zip_code=zip_code, town=town
    )


def _uid(firm: upstream.FirmRef) -> str | None:
    return firm.uid_formatted or firm.uid


def _status(firm: upstream.FirmRef) -> str | None:
    return _STATUSES.get(firm.status or "", firm.status)
