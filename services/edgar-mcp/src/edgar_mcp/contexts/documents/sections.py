"""Splits a filing's main document into its Items: `1A` in a 10-K, `2` and `II-1A` in a 10-Q,
`2.02` in an 8-K. A filing names each Item at least twice, in its table of contents and in its
body, and some repeat it in every page header. An Item's section is the run of its headings with
the most text after it, which skips the table of contents and keeps the page headers inside.
"""

from itertools import accumulate
import re

from pydantic import BaseModel

from edgar_mcp.contexts.filings import EIGHT_K_ITEM_TITLES

_ITEM = re.compile(r"item\s+(\d{1,2}[a-c]?(?:\.\d{2})?)\s*[.:\-–—]?\s*(.{0,150})", re.IGNORECASE)
_PART = re.compile(r"part\s+(iv|iii|ii|i)\b", re.IGNORECASE)
_MAX_HEADING_CHARS = 200
WHOLE_DOCUMENT = "document"

TEN_K_ITEMS = {
    "1": "Business",
    "1A": "Risk Factors",
    "1B": "Unresolved Staff Comments",
    "1C": "Cybersecurity",
    "2": "Properties",
    "3": "Legal Proceedings",
    "4": "Mine Safety Disclosures",
    "5": "Market for Registrant's Common Equity, Related Stockholder Matters and Issuer "
    "Purchases of Equity Securities",
    "6": "[Reserved]",
    "7": "Management's Discussion and Analysis of Financial Condition and Results of Operations",
    "7A": "Quantitative and Qualitative Disclosures About Market Risk",
    "8": "Financial Statements and Supplementary Data",
    "9": "Changes in and Disagreements with Accountants on Accounting and Financial Disclosure",
    "9A": "Controls and Procedures",
    "9B": "Other Information",
    "9C": "Disclosure Regarding Foreign Jurisdictions that Prevent Inspections",
    "10": "Directors, Executive Officers and Corporate Governance",
    "11": "Executive Compensation",
    "12": "Security Ownership of Certain Beneficial Owners and Management and Related "
    "Stockholder Matters",
    "13": "Certain Relationships and Related Transactions, and Director Independence",
    "14": "Principal Accountant Fees and Services",
    "15": "Exhibits and Financial Statement Schedules",
    "16": "Form 10-K Summary",
}
TEN_Q_ITEMS = {
    "1": "Financial Statements",
    "2": "Management's Discussion and Analysis of Financial Condition and Results of Operations",
    "3": "Quantitative and Qualitative Disclosures About Market Risk",
    "4": "Controls and Procedures",
    "II-1": "Legal Proceedings",
    "II-1A": "Risk Factors",
    "II-2": "Unregistered Sales of Equity Securities and Use of Proceeds",
    "II-3": "Defaults Upon Senior Securities",
    "II-4": "Mine Safety Disclosures",
    "II-5": "Other Information",
    "II-6": "Exhibits",
}


class Section(BaseModel):
    section: str
    title: str
    text: str


def split_sections(lines: list[str], *, form: str) -> list[Section]:
    """The document's Items in order, or the whole document as one section, `document`, when
    it has none.
    """
    headings = _headings(lines, form=form)
    chosen = _longest_runs(headings, lines=lines)
    if not chosen:
        return [Section(section=WHOLE_DOCUMENT, title="Whole document", text="\n".join(lines))]
    sections: list[Section] = []
    for index, heading in enumerate(chosen):
        end = chosen[index + 1].line if index + 1 < len(chosen) else len(lines)
        sections.append(
            Section(
                section=heading.key,
                title=_title(heading, form=form),
                text="\n".join(lines[heading.line : end]),
            )
        )
    return sections


def find_section(sections: list[Section], requested: str) -> Section | None:
    """`requested` as the section's code, any case; in a 10-Q, `1A` also finds `II-1A`."""
    wanted = requested.strip().upper().removeprefix("ITEM").strip().rstrip(".")
    for section in sections:
        if section.section.upper() == wanted:
            return section
    matches = [section for section in sections if section.section.upper() == f"II-{wanted}"]
    return matches[0] if len(matches) == 1 else None


class _Heading(BaseModel):
    line: int
    key: str
    words: str


def _headings(lines: list[str], *, form: str) -> list[_Heading]:
    quarterly = form.removesuffix("/A") == "10-Q"
    part = ""
    headings: list[_Heading] = []
    for number, line in enumerate(lines):
        if len(line) > _MAX_HEADING_CHARS:
            continue
        if part_match := _PART.match(line):
            part = part_match.group(1).upper()
        if item := _ITEM.fullmatch(line):
            code = item.group(1).upper()
            key = f"II-{code}" if quarterly and part == "II" else code
            headings.append(_Heading(line=number, key=key, words=item.group(2).strip()))
    return headings


def _longest_runs(headings: list[_Heading], *, lines: list[str]) -> list[_Heading]:
    """Per Item, the first heading of its run of consecutive headings with the most text up to
    the next Item's heading. The body starts at the longest run of the first Item the document
    names, `1` in a 10-K, and nothing before it counts: a table-of-contents entry can be as
    long as its Item's body, such as "1B. None".
    """
    characters_before = list(accumulate((len(line) for line in lines), initial=0))
    runs: list[tuple[_Heading, int]] = []
    for index, heading in enumerate(headings):
        if runs and runs[-1][0].key == heading.key:
            continue
        following = next(
            (later.line for later in headings[index:] if later.key != heading.key), len(lines)
        )
        runs.append((heading, characters_before[following] - characters_before[heading.line]))
    first_key = runs[0][0].key if runs else ""
    body_start = max(
        ((heading.line, length) for heading, length in runs if heading.key == first_key),
        key=lambda run: run[1],
        default=(0, 0),
    )[0]
    best: dict[str, tuple[_Heading, int]] = {}
    for heading, length in runs:
        if heading.line < body_start:
            continue
        if heading.key not in best or length > best[heading.key][1]:
            best[heading.key] = (heading, length)
    return sorted((heading for heading, _ in best.values()), key=lambda heading: heading.line)


def _title(heading: _Heading, *, form: str) -> str:
    base = form.removesuffix("/A")
    table = {"10-K": TEN_K_ITEMS, "10-Q": TEN_Q_ITEMS, "8-K": EIGHT_K_ITEM_TITLES}.get(base, {})
    words = heading.words.rstrip(".").strip()
    return table.get(heading.key) or words or f"Item {heading.key}"
