from pydantic import BaseModel
from pydantic import Field

from edgar_mcp.contexts.companies import CompanyRef
from edgar_mcp.contexts.filings import FilingRef


class SectionRef(BaseModel):
    section: str = Field(
        description="What `section` takes: an Item such as `1A`, `7` or `2.02`, `II-1A` for a "
        "10-Q's Part II, `document` for a document without Items, or a note to the financial "
        "statements such as `note:3`, the third in the SEC's list of them."
    )
    title: str = Field(description="The Item's or note's title, e.g. `Risk Factors`, `Leases`.")
    characters: int | None = Field(
        description="The length of its text; null for a note: its length is known only once it "
        "is read."
    )


class SectionText(BaseModel):
    """One page of a section or document."""

    title: str = Field(
        description="The filing, the part and the page read, e.g. `Apple Inc. 10-K, 2026-11-03, "
        "Item 1A Risk Factors, page 2 of 5`; cite the page by it."
    )
    section: str = Field(description="The section read.")
    text: str = Field(description="The page's text, up to 20,000 characters.")
    url: str = Field(description="The document on sec.gov, at the page's part when it links there.")


class DocumentRef(BaseModel):
    file: str = Field(description="The file name, which `document` takes, e.g. `ex99-1.htm`.")
    type: str = Field(
        description="The SEC's type: the form for the main document, `EX-99.1` for a press "
        "release, `EX-10.1` for a contract, `EX-21.1` for subsidiaries."
    )
    description: str | None = Field(description="The filer's description, when it gives one.")
    size_bytes: int | None = Field(description="Its size.")


class Match(BaseModel):
    title: str = Field(description="The page that holds the phrase, titled as in `pages`.")
    section: str = Field(description="The section the phrase is in.")
    excerpt: str = Field(description="About 300 characters around the phrase.")
    url: str = Field(description="The page's link, as in `pages`.")
    cursor: str = Field(description="Pass it as `cursor` to read the page that holds it.")


class GetFilingResult(BaseModel):
    company: CompanyRef = Field(description="The filer.")
    filing: FilingRef = Field(description="The filing.")
    sections: list[SectionRef] = Field(
        description="The parts of the document read: its Items in order, or `document`, then "
        "for a 10-K, 10-Q, 20-F or 40-F with XBRL its notes to the financial statements, "
        "`note:1` on."
    )
    documents: list[DocumentRef] = Field(
        description="The readable files: XBRL data, images and the full submission are left out."
    )
    pages: list[SectionText] = Field(
        description="The page asked for, alone in the list; empty when none was asked for or it "
        "was not found."
    )
    matches: list[Match] = Field(description="Where `find` occurs, up to 10.")
    next_cursor: str | None = Field(
        description="Set when the section continues: pass it as `cursor` for the next page."
    )
    reason: str | None = Field(
        description="`section_not_found` when the section asked for is not in the document; "
        "`sections` lists what is. Otherwise null."
    )
    notes: list[str] = Field(description="How to read the result.")
