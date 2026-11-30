from pydantic import BaseModel
from pydantic import Field


class CompanyRef(BaseModel):
    """A company, fund or other filer in EDGAR."""

    cik: int = Field(description="The SEC's Central Index Key, e.g. 320193 for Apple.")
    name: str = Field(description="The name the SEC has on file, e.g. `Apple Inc.`.")
    ticker: str | None = Field(
        description="Its main listed ticker, e.g. `AAPL`; null for a filer without one."
    )


class Filer(BaseModel):
    """An entity a filing lists: its filer, or an insider, holder or subject company."""

    cik: int = Field(description="Its CIK.")
    name: str = Field(description="Its name as the filing lists it.")
    role: str | None = Field(
        description="As the filing's index page names it, e.g. `Filer`, `Reporting`, `Subject`; "
        "null when the source does not say."
    )


class CompanyNotFoundError(Exception):
    """No company in EDGAR has the ticker or CIK the caller gave."""

    def __init__(self, company: str) -> None:
        super().__init__(
            f"No company with the ticker or CIK '{company}' in EDGAR. "
            "Use find_company to look it up by name."
        )
