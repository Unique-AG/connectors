from pydantic import BaseModel
from pydantic import Field

from architecture_demo_mcp.upstream import FundamentalsMeta
from architecture_demo_mcp.upstream import GET_FUNDAMENTALS_META
from architecture_demo_mcp.upstream import GetFundamentalsMetaQuery
from architecture_demo_mcp.upstream import GetFundamentalsMetaRequest
from architecture_demo_mcp.upstream import Upstream


async def get_fundamentals_meta(*, upstream: Upstream, tickers: list[str]) -> Companies:
    """What Tiingo's fundamentals know of each ticker's company, or of every company they cover
    when no ticker is given. The company's website and its SEC filings page are left out: neither
    is where this data comes from, yet a chat would cite either as its source.
    """
    metas = await upstream.call(
        GET_FUNDAMENTALS_META,
        GetFundamentalsMetaRequest(
            query=GetFundamentalsMetaQuery(tickers=",".join(tickers) if tickers else None)
        ),
    )
    return Companies(
        companies=[company for meta in metas if (company := _company(meta=meta)) is not None]
    )


def _company(*, meta: FundamentalsMeta) -> Company | None:
    """None for a company Tiingo sent without a ticker, which no one could tell apart."""
    if meta.ticker is None:
        return None
    return Company(
        ticker=meta.ticker.upper(),
        perma_ticker=meta.perma_ticker,
        name=meta.name,
        is_active=meta.is_active,
        is_adr=meta.is_adr,
        sector=meta.sector,
        industry=meta.industry,
        sic_code=meta.sic_code,
        sic_sector=meta.sic_sector,
        sic_industry=meta.sic_industry,
        reporting_currency=meta.reporting_currency,
        location=meta.location,
        statement_last_updated=meta.statement_last_updated,
        daily_last_updated=meta.daily_last_updated,
    )


class Company(BaseModel):
    """A company as Tiingo's fundamentals describe it."""

    ticker: str = Field(description="The ticker the company trades under.")
    perma_ticker: str | None = Field(
        description="Tiingo's permanent id of the security, which outlives a recycled ticker."
    )
    name: str | None = Field(description="The company's full name.")
    is_active: bool | None = Field(description="False once the ticker is delisted.")
    is_adr: bool | None = Field(description="True when the ticker is an ADR.")
    sector: str | None = Field(
        description="Sector, derived from the SIC sector to approximate GICS."
    )
    industry: str | None = Field(
        description="Industry, derived from the SIC industry to approximate GICS."
    )
    sic_code: int | None = Field(description="SIC code of the company's business.")
    sic_sector: str | None = Field(description="Sector of the SIC code.")
    sic_industry: str | None = Field(description="Industry of the SIC code.")
    reporting_currency: str | None = Field(
        description="Currency the company reports its SEC filings in."
    )
    location: str | None = Field(
        description="Domicile: the state for a U.S. company, otherwise the country."
    )
    statement_last_updated: str | None = Field(
        description="When Tiingo last updated the company's financial statements."
    )
    daily_last_updated: str | None = Field(
        description="When Tiingo last updated the company's daily metrics."
    )


class Companies(BaseModel):
    companies: list[Company] = Field(description="One company per ticker.")
