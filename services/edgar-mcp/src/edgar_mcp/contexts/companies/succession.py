"""Whether a filer is a new registrant that took over an earlier company's registration.

A holding-company reorganization can move a ticker to a new CIK, as ExxonMobil Holdings Corp
took XOM from Exxon Mobil Corp in 2026. The new filer's own filings and figures start then, and
the earlier ones stay under the old CIK. EDGAR's data names no predecessor, and the filing's text
names it in words that don't resolve to a CIK, so the note points to the filing instead.
"""

from datetime import date

from pydantic import BaseModel

from edgar_mcp.upstream import Submissions

# Forms a successor issuer files under Rule 12g-3 to take over its predecessor's registration.
_SUCCESSION_FORMS = ("8-K12B", "8-K12G3")
_PERIODIC_FORMS = ("10-K", "10-Q", "20-F", "40-F")


class Succession(BaseModel):
    form: str
    filed: date
    url: str


def succession(cik: int, submissions: Submissions) -> Succession | None:
    """The filing by which the filer became a successor issuer, when it filed no periodic report
    before it. A company that kept its CIK through a reorganization, as most do, has reports from
    before and its history under its own CIK.
    """
    if submissions.filings.files:
        return None
    recent = submissions.filings.recent
    filings = list(zip(recent.form, recent.filing_date, recent.accession_number, strict=True))
    successions = [filing for filing in filings if filing[0].startswith(_SUCCESSION_FORMS)]
    if not successions:
        return None
    form, filed, accession = successions[-1]
    if any(other.startswith(_PERIODIC_FORMS) and day < filed for other, day, _ in filings):
        return None
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
    return Succession(form=form, filed=filed, url=f"{folder}/{accession}-index.htm")


def succession_note(name: str, found: Succession) -> str:
    return (
        f"{name} became the successor issuer to an earlier company on {found.filed.isoformat()} "
        f"(Form {found.form}, {found.url}), so its own filings and figures start then. The "
        "earlier company's are under that company's own CIK: the form names it, and find_company "
        "finds it by name."
    )
