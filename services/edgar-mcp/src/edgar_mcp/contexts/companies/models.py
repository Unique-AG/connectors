from pydantic import BaseModel
from pydantic import Field


class CompanyRef(BaseModel):
    """A company, fund or other filer in EDGAR."""

    cik: int = Field(description="The SEC's Central Index Key, e.g. 320193 for Apple.")
    name: str = Field(description="The name the SEC has on file, e.g. `Apple Inc.`.")
    ticker: str | None = Field(
        description="Its main listed ticker, e.g. `AAPL`; null for a filer without one."
    )


class CompanyNotFoundError(Exception):
    """No company in EDGAR has the ticker or CIK the caller gave."""

    def __init__(self, company: str) -> None:
        super().__init__(
            f"No company with the ticker or CIK '{company}' in EDGAR. "
            "Use find_company to look it up by name."
        )
