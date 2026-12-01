"""Form N-PORT-P as the SEC stores it: `primary_doc.xml` holds the whole report, the fund's
assets and one `invstOrSec` per holding. And the SEC's feed of one series' filings.
"""

from datetime import date
import re
from xml.etree.ElementTree import Element

from pydantic import BaseModel

from edgar_mcp.upstream.xml_document import child
from edgar_mcp.upstream.xml_document import local_name
from edgar_mcp.upstream.xml_document import text_of
from edgar_mcp.upstream.xml_document import xml_root

SERIES_ID = re.compile(r"S\d{9}")
# The N-PORT namespace, declared on the root element at the start of the document.
_NPORT_NAMESPACE = re.compile(rb'xmlns(?::[\w.-]+)?="http://www\.sec\.gov/edgar/nport"')
_NPORT_NAMESPACE_WITHIN = 64 * 1024


class NportHolding(BaseModel):
    # A derivative often has no issuer: its title stands in.
    name: str | None
    title: str | None
    cusip: str | None
    isin: str | None
    # The first of its CUSIP, ISIN, ticker or the fund's own id that the report gives.
    identifier: str | None
    balance: float | None
    # `NS` shares, `PA` principal amount, `NC` contracts, `OU` other units.
    units: str | None
    currency: str | None
    # Units of `currency` per dollar, for a holding not in dollars.
    exchange_rate: float | None
    # For a future or a swap, its unrealized gain or loss.
    value_usd: float | None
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


class SeriesFilings(BaseModel):
    trust_cik: int
    trust_name: str
    # Newest first.
    filings: list[SeriesFiling]


def looks_like_nport(raw: bytes) -> bool:
    """Whether `raw` declares the N-PORT namespace, a check cheap enough for the event loop."""
    return _NPORT_NAMESPACE.search(raw, 0, _NPORT_NAMESPACE_WITHIN) is not None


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
    """A series' Atom feed of filings. Raises ValueError for anything else, such as HTML."""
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
                )
            )
    return SeriesFilings(
        trust_cik=int(cik), trust_name=text_of(company, "conformed-name") or "", filings=filings
    )


def _holding(row: Element) -> NportHolding:
    identifiers = child(row, "identifiers")
    cusip = _present(text_of(row, "cusip"))
    isin = _given(_value(child(identifiers, "isin")))
    title = _given(text_of(row, "title"))
    currency = child(row, "currencyConditional")
    return NportHolding(
        name=_given(text_of(row, "name")) or title,
        title=title,
        cusip=cusip,
        isin=isin,
        identifier=cusip
        or isin
        or _given(_value(child(identifiers, "ticker")))
        or _given(_value(child(identifiers, "other"))),
        balance=_float(text_of(row, "balance")),
        units=text_of(row, "units"),
        currency=text_of(row, "curCd") or (currency.get("curCd") if currency is not None else None),
        exchange_rate=_float(currency.get("exchangeRt")) if currency is not None else None,
        value_usd=_float(text_of(row, "valUSD")),
        percent=_float(text_of(row, "pctVal")),
        asset_category=text_of(row, "assetCat")
        or _conditional(row, "assetConditional", "assetCat"),
        issuer_category=text_of(row, "issuerCat")
        or _conditional(row, "issuerConditional", "issuerCat"),
        country=_given(text_of(row, "invCountry")),
    )


def _conditional(row: Element, name: str, code: str) -> str | None:
    """A category the report writes as an attribute, with its description: `OTHER: REIT`."""
    element = child(row, name)
    if element is None or not (category := element.get(code)):
        return None
    description = _given(element.get("desc"))
    return f"{category}: {description}" if description else category


def _value(element: Element | None) -> str | None:
    return element.get("value") if element is not None else None


def _children(parent: Element | None) -> list[Element]:
    return [] if parent is None else list(parent)


def _given(value: str | None) -> str | None:
    """N-PORT writes `N/A` for what a holding doesn't have."""
    return None if value is None or value.strip().upper() in {"", "N/A"} else value


def _present(value: str | None) -> str | None:
    """N-PORT writes `N/A` or zeros for a security without the identifier."""
    given = _given(value)
    return given if given and given.strip("0") else None


def _float(text: str | None) -> float | None:
    try:
        return float(text) if text else None
    except ValueError:
        return None
