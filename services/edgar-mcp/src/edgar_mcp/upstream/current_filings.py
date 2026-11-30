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


def parse_current_filings(atom: bytes) -> list[CurrentFiling]:
    """The feed's filings, newest first. An entry without a filer, form, accession or time is
    skipped; a body that is no Atom feed is a ValueError.
    """
    tree = LexborHTMLParser(atom)
    if not tree.css("feed"):
        raise ValueError("not an Atom feed")
    filings: list[CurrentFiling] = []
    for entry in tree.css("entry"):
        link = _first(entry, "link")
        category = _first(entry, "category")
        identifier = _first(entry, "id")
        updated = _first(entry, "updated")
        cik = _FILER_CIK.search((link.attributes.get("href") or "") if link else "")
        accession = _ACCESSION.search(identifier.text() if identifier else "")
        form = (category.attributes.get("term") or "") if category else ""
        if not (cik and accession and form and updated):
            continue
        filings.append(
            CurrentFiling(
                cik=int(cik.group(1)),
                form=form,
                accession=accession.group(1),
                accepted=datetime.fromisoformat(updated.text().strip()),
            )
        )
    return filings


def _first(entry: LexborNode, selector: str) -> LexborNode | None:
    return next(iter(entry.css(selector)), None)
