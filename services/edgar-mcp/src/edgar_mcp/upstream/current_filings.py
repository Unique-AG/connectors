"""The SEC's feed of the latest filings (`browse-edgar?action=getcurrent`), Atom, newest first."""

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
    """A page of the feed: its filings of the form asked for, and its entries' count and oldest."""

    entries: int
    oldest: AwareDatetime | None
    filings: list[CurrentFiling]


def parse_current_filings(atom: bytes, *, form: str) -> CurrentFilingsPage:
    """The page's filings of `form` and its amendments; a ValueError when it is no Atom feed."""
    tree = LexborHTMLParser(atom)
    if not tree.css("feed"):
        raise ValueError("not an Atom feed")
    entries = tree.css("entry")
    # The SEC matches `type` as a prefix, so `10-Q` takes in `10-Q/A`, and it once ignored it.
    filings = [
        filing
        for entry in entries
        if (filing := _filing(entry)) is not None and filing.form.startswith(form)
    ]
    times = [time for entry in entries if (time := _updated(entry)) is not None]
    return CurrentFilingsPage(
        entries=len(entries), oldest=min(times, default=None), filings=filings
    )


def _filing(entry: LexborNode) -> CurrentFiling | None:
    """None for an entry without a filer, form, accession or time with its offset."""
    link = _first(entry, "link")
    category = _first(entry, "category")
    identifier = _first(entry, "id")
    cik = _FILER_CIK.search((link.attributes.get("href") or "") if link else "")
    accession = _ACCESSION.search(identifier.text() if identifier else "")
    form = (category.attributes.get("term") or "") if category else ""
    accepted = _updated(entry)
    if not (cik and accession and form and accepted):
        return None
    return CurrentFiling(
        cik=int(cik.group(1)), form=form, accession=accession.group(1), accepted=accepted
    )


def _updated(entry: LexborNode) -> datetime | None:
    updated = _first(entry, "updated")
    try:
        moment = datetime.fromisoformat(updated.text().strip() if updated else "")
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _first(entry: LexborNode, selector: str) -> LexborNode | None:
    return next(iter(entry.css(selector)), None)
