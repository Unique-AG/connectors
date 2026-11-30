"""Form N-PORT-P as the SEC stores it: `primary_doc.xml` holds the whole report, the fund's
assets and one `invstOrSec` per holding. And the SEC's feed of one series' filings, which finds a
fund's report among the dozens its trust files each quarter in one request.
"""

from datetime import date
from xml.etree.ElementTree import Element

from pydantic import BaseModel

from edgar_mcp.upstream.xml_document import child
from edgar_mcp.upstream.xml_document import local_name
from edgar_mcp.upstream.xml_document import text_of
from edgar_mcp.upstream.xml_document import xml_root


class NportHolding(BaseModel):
    name: str
    title: str | None
    cusip: str | None
    isin: str | None
    balance: float | None
    # `NS` shares, `PA` principal amount, `NC` contracts, `OU` other units.
    units: str | None
    currency: str | None
    value_usd: float
    # In percent of net assets: 0.0756 is 0.0756%.
    percent: float | None
    asset_category: str | None
    issuer_category: str | None
    country: str | None


class NportReport(BaseModel):
    registrant: str
    series_name: str | None
    series_id: str | None
    # The month-end the holdings are as of.
    period: date
    total_assets: float | None
    net_assets: float | None
    holdings: list[NportHolding]


class SeriesFiling(BaseModel):
    accession: str
    form: str
    filed: date
    index_url: str


class SeriesFilings(BaseModel):
    trust_cik: int
    trust_name: str
    # Newest first.
    filings: list[SeriesFiling]


def parse_nport(raw: bytes) -> NportReport:
    """Raises ValueError for a document that is not an N-PORT report."""
    root = xml_root(raw)
    form = child(root, "formData")
    info = child(form, "genInfo")
    period = text_of(info, "repPdDate")
    if info is None or period is None:
        raise ValueError("not an N-PORT report")
    fund = child(form, "fundInfo")
    series_name = text_of(info, "seriesName")
    return NportReport(
        registrant=text_of(info, "regName") or "",
        series_name=None if series_name in {None, "N/A"} else series_name,
        series_id=text_of(info, "seriesId"),
        period=date.fromisoformat(period),
        total_assets=_float(text_of(fund, "totAssets")),
        net_assets=_float(text_of(fund, "netAssets")),
        holdings=[_holding(row) for row in _children(child(form, "invstOrSecs"))],
    )


def parse_series_filings(raw: bytes) -> SeriesFilings:
    """The Atom feed of `browse-edgar?action=getcompany&CIK={series id}`. Raises ValueError for
    anything else, such as the HTML page the SEC answers for an unknown series.
    """
    root = xml_root(raw)
    company = child(root, "company-info")
    cik = text_of(company, "cik")
    if local_name(root.tag) != "feed" or cik is None:
        raise ValueError("not a filing feed")
    filings: list[SeriesFiling] = []
    for entry in root:
        content = child(entry, "content") if local_name(entry.tag) == "entry" else None
        accession = text_of(content, "accession-number")
        filed = text_of(content, "filing-date")
        if accession and filed:
            filings.append(
                SeriesFiling(
                    accession=accession,
                    form=text_of(content, "filing-type") or "",
                    filed=date.fromisoformat(filed),
                    index_url=text_of(content, "filing-href") or "",
                )
            )
    return SeriesFilings(
        trust_cik=int(cik), trust_name=text_of(company, "conformed-name") or "", filings=filings
    )


def _holding(row: Element) -> NportHolding:
    identifiers = child(row, "identifiers")
    isin = child(identifiers, "isin")
    return NportHolding(
        name=text_of(row, "name") or text_of(row, "title") or "",
        title=text_of(row, "title"),
        cusip=_present(text_of(row, "cusip")),
        isin=isin.get("value") if isin is not None else None,
        balance=_float(text_of(row, "balance")),
        units=text_of(row, "units"),
        currency=text_of(row, "curCd"),
        value_usd=_float(text_of(row, "valUSD")) or 0.0,
        percent=_float(text_of(row, "pctVal")),
        asset_category=text_of(row, "assetCat"),
        issuer_category=text_of(row, "issuerCat"),
        country=text_of(row, "invCountry"),
    )


def _children(parent: Element | None) -> list[Element]:
    return [] if parent is None else list(parent)


def _present(value: str | None) -> str | None:
    """N-PORT writes `N/A` or zeros for a security without the identifier."""
    return None if value is None or value.upper() == "N/A" or not value.strip("0") else value


def _float(text: str | None) -> float | None:
    try:
        return float(text) if text else None
    except ValueError:
        return None
