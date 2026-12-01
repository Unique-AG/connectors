"""The SEC's feed of the latest filings (`browse-edgar?action=getcurrent`), as Atom.

It lists filings as EDGAR accepts them, newest first, over about the last three business days,
up to 100 per page. A `type` matches every form that starts with it: `10-Q` includes `10-Q/A`.
"""

from datetime import datetime
import re

from pydantic import AwareDatetime
from pydantic import BaseModel
from selectolax.lexbor import LexborHTMLParser
from selectolax.lexbor import LexborNode

_FILER_CIK = re.compile(r"/Archives/edgar/data/(\d+)/")
_ACCESSION = re.compile(r"accession-number=(\d{10}-\d{2}-\d{6})")


class CurrentFiling(BaseModel):
    """A filing in the feed: who filed which form, and when EDGAR accepted it."""

    cik: int
    form: str
    accession: str
    accepted: AwareDatetime

    @property
    def amendment(self) -> bool:
        return self.form.endswith("/A")


class CurrentFilingsPage(BaseModel):
    """A page of the feed: its filings of the form asked for, and how many entries it had."""

    entries: int
    filings: list[CurrentFiling]


def parse_current_filings(atom: bytes, *, form: str) -> CurrentFilingsPage:
    """The page's filings of `form` and its amendments; a ValueError when it is no Atom feed."""
    tree = LexborHTMLParser(atom)
    if not tree.css("feed"):
        raise ValueError("not an Atom feed")
    entries = tree.css("entry")
    filings = [
        filing
        for entry in entries
        if (filing := _filing(entry)) is not None and filing.form.startswith(form)
    ]
    return CurrentFilingsPage(entries=len(entries), filings=filings)


def _filing(entry: LexborNode) -> CurrentFiling | None:
    """None for an entry without a filer, form, accession or time with its offset."""
    link = _first(entry, "link")
    category = _first(entry, "category")
    identifier = _first(entry, "id")
    updated = _first(entry, "updated")
    cik = _FILER_CIK.search((link.attributes.get("href") or "") if link else "")
    accession = _ACCESSION.search(identifier.text() if identifier else "")
    form = (category.attributes.get("term") or "") if category else ""
    accepted = _time(updated.text().strip()) if updated else None
    if not (cik and accession and form and accepted):
        return None
    return CurrentFiling(
        cik=int(cik.group(1)), form=form, accession=accession.group(1), accepted=accepted
    )


def _time(text: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _first(entry: LexborNode, selector: str) -> LexborNode | None:
    return next(iter(entry.css(selector)), None)
