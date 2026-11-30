"""Funds' N-PORT-P reports in the SEC's shapes: a series of a large trust found through its own
filing feed, a trust that is one fund (as SPY's is), and a trust that files for two funds.
"""

from tests.fake_sec import filing_columns

VANGUARD_CIK = 36405
TOTAL_MARKET = "S000002848"
TOTAL_MARKET_Q3 = "0000036405-26-000700"
TOTAL_MARKET_Q2 = "0000036405-26-000500"
TOTAL_MARKET_Q1_AMENDED = "0000036405-26-000710"
INTERNATIONAL = "S000005555"
INTERNATIONAL_Q3 = "0000036405-26-000650"
BROKEN_REPORT_SERIES = "S000006666"
BROKEN_REPORT = "0000036405-26-000660"
SPY_CIK = 884394
SPY_Q3 = "0001410368-26-123764"
SPY_Q2 = "0001410368-26-089410"
TWO_FUND_TRUST_CIK = 1234600


def feed_url(series_id: str) -> str:
    return (
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK="
        f"{series_id}&type=NPORT-P&owner=include&count=40&output=atom"
    )


def _feed(cik: int, name: str, filings: list[tuple[str, str, str]]) -> bytes:
    """`filings`: accession, filing date and form, newest first."""
    entries = "".join(
        f'<entry><content type="text/xml"><accession-number>{accession}</accession-number>'
        f"<filing-date>{filed}</filing-date><filing-href>https://www.sec.gov/Archives/edgar/data/"
        f"{cik}/{accession.replace('-', '')}/{accession}-index.htm</filing-href>"
        f"<filing-type>{form}</filing-type></content></entry>"
        for accession, filed, form in filings
    )
    return (
        '<?xml version="1.0" encoding="ISO-8859-1" ?><feed xmlns="http://www.w3.org/2005/Atom">'
        f"<company-info><cik>{cik:010}</cik><conformed-name>{name}</conformed-name>"
        f"</company-info>{entries}</feed>"
    ).encode()


def _holding(name: str, cusip: str, *, value: float, percent: float) -> str:
    return (
        f"<invstOrSec><name>{name}</name><title>{name.upper()}</title><cusip>{cusip}</cusip>"
        f'<identifiers><isin value="US{cusip}0"/></identifiers><balance>1000.00</balance>'
        f"<units>NS</units><curCd>USD</curCd><valUSD>{value}</valUSD><pctVal>{percent}</pctVal>"
        "<payoffProfile>Long</payoffProfile><assetCat>EC</assetCat><issuerCat>CORP</issuerCat>"
        "<invCountry>US</invCountry></invstOrSec>"
    )


def nport(
    *, series: tuple[str, str] | None, period: str, net_assets: float, holdings: list[str]
) -> bytes:
    """`series`: its name and id; None for a trust that is one fund, which writes `N/A`."""
    name, series_id = series or ("N/A", "")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/nport"><formData><genInfo>'
        f"<regName>EXAMPLE TRUST</regName><seriesName>{name}</seriesName>"
        + (f"<seriesId>{series_id}</seriesId>" if series_id else "")
        + f"<repPdEnd>2026-12-31</repPdEnd><repPdDate>{period}</repPdDate></genInfo>"
        f"<fundInfo><totAssets>{net_assets + 10}</totAssets><netAssets>{net_assets}</netAssets>"
        f"</fundInfo><invstOrSecs>{''.join(holdings)}</invstOrSecs></formData></edgarSubmission>"
    ).encode()


def _document(cik: int, accession: str) -> str:
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
    return f"{folder}/primary_doc.xml"


# Rows as N-PORT writes them outside the plain equity case: a foreign share, a REIT, a future
# without an issuer, and a share without a value.
INTERNATIONAL_HOLDINGS = [
    "<invstOrSec><name>Contoso KK</name><title>CONTOSO KK</title><cusip>N/A</cusip>"
    '<identifiers><isin value="JP3000000001"/></identifiers><balance>5000</balance>'
    '<units>NS</units><currencyConditional curCd="JPY" exchangeRt="159.105"/>'
    "<valUSD>400.0</valUSD><pctVal>40.0</pctVal><assetCat>EC</assetCat>"
    "<issuerCat>CORP</issuerCat><invCountry>JP</invCountry></invstOrSec>",
    "<invstOrSec><name>Northwind Realty</name><title>NORTHWIND REALTY REIT</title>"
    '<cusip>222222222</cusip><identifiers><isin value="US2222222220"/></identifiers>'
    "<balance>100</balance><units>NS</units><curCd>USD</curCd><valUSD>300.0</valUSD>"
    '<pctVal>30.0</pctVal><assetConditional assetCat="OTHER" desc="UNITS"/>'
    '<issuerConditional desc="REIT" issuerCat="OTHER"/><invCountry>US</invCountry>'
    "</invstOrSec>",
    "<invstOrSec><name>N/A</name><title>S&amp;P500 EMINI FUT Dec26</title><cusip>N/A</cusip>"
    '<identifiers><isin value="N/A"/><ticker value="ESZ6"/></identifiers><balance>11</balance>'
    "<units>NC</units><curCd>USD</curCd><valUSD>-30.0</valUSD><pctVal>-3.0</pctVal>"
    '<assetCat>DE</assetCat><issuerConditional desc="N/A" issuerCat="OTHER"/>'
    "<invCountry>N/A</invCountry></invstOrSec>",
    _holding("Fabrikam Inc", "111111111", value=200.0, percent=20.0),
    _holding("Fabrikam Inc", "111111111", value=100.0, percent=10.0),
    "<invstOrSec><name>Litware Inc</name><title>LITWARE INC</title><cusip>333333333</cusip>"
    "<balance>10</balance><units>NS</units><curCd>USD</curCd><pctVal>0.0</pctVal>"
    "<assetCat>EC</assetCat><issuerCat>CORP</issuerCat><invCountry>US</invCountry>"
    "</invstOrSec>",
]


HOLDINGS = [
    _holding("Contoso Ltd", "987654321", value=300.0, percent=30.0),
    _holding("Northwind Traders", "123456789", value=500.0, percent=50.0),
    _holding("Fabrikam Inc", "111111111", value=200.0, percent=20.0),
]
TOTAL_MARKET_NAME = ("EXAMPLE TOTAL MARKET INDEX FUND", TOTAL_MARKET)


FUND_PAGES: dict[str, bytes] = {
    feed_url(TOTAL_MARKET): _feed(
        VANGUARD_CIK,
        "VANGUARD INDEX FUNDS",
        [
            (TOTAL_MARKET_Q1_AMENDED, "2026-11-30", "NPORT-P/A"),
            (TOTAL_MARKET_Q3, "2026-11-27", "NPORT-P"),
            (TOTAL_MARKET_Q2, "2026-08-28", "NPORT-P"),
        ],
    ),
    feed_url(INTERNATIONAL): _feed(
        VANGUARD_CIK, "VANGUARD INDEX FUNDS", [(INTERNATIONAL_Q3, "2026-11-20", "NPORT-P")]
    ),
    feed_url(BROKEN_REPORT_SERIES): _feed(
        VANGUARD_CIK, "VANGUARD INDEX FUNDS", [(BROKEN_REPORT, "2026-11-20", "NPORT-P")]
    ),
    feed_url("S000999999"): b"<!DOCTYPE HTML><html><title>Company Information:</title></html>",
    _document(VANGUARD_CIK, TOTAL_MARKET_Q3): nport(
        series=TOTAL_MARKET_NAME, period="2026-09-30", net_assets=1000.0, holdings=HOLDINGS
    ),
    _document(VANGUARD_CIK, TOTAL_MARKET_Q1_AMENDED): nport(
        series=TOTAL_MARKET_NAME, period="2026-03-31", net_assets=850.0, holdings=HOLDINGS[:1]
    ),
    _document(VANGUARD_CIK, TOTAL_MARKET_Q2): nport(
        series=TOTAL_MARKET_NAME, period="2026-06-30", net_assets=900.0, holdings=HOLDINGS[:1]
    ),
    _document(VANGUARD_CIK, INTERNATIONAL_Q3): nport(
        series=("EXAMPLE INTERNATIONAL INDEX FUND", INTERNATIONAL),
        period="2026-07-31",
        net_assets=1000.0,
        holdings=INTERNATIONAL_HOLDINGS,
    ),
    _document(VANGUARD_CIK, BROKEN_REPORT): (
        b"<!DOCTYPE HTML><html><title>Rate limited</title></html>"
    ),
    _document(SPY_CIK, SPY_Q3): nport(
        series=None, period="2026-09-30", net_assets=800.0, holdings=HOLDINGS[1:]
    ),
    _document(SPY_CIK, SPY_Q2): nport(
        series=None, period="2026-06-30", net_assets=700.0, holdings=HOLDINGS[:2]
    ),
}


def trust_submissions(
    cik: int, name: str, *, ticker: str | None, rows: list[tuple[str, str, str, str]]
) -> dict[str, object]:
    return {
        "cik": f"{cik:010}",
        "name": name,
        "tickers": [ticker] if ticker else [],
        "filings": {
            "recent": filing_columns(
                [
                    (
                        accession,
                        filed,
                        period,
                        form,
                        "",
                        "xslFormNPORT-P_X01/primary_doc.xml",
                        "",
                    )
                    for accession, filed, period, form in rows
                ]
            )
        },
    }


FUND_SUBMISSIONS = {
    f"https://data.sec.gov/submissions/CIK{SPY_CIK:010}.json": trust_submissions(
        SPY_CIK,
        "SPDR S&P 500 ETF TRUST",
        ticker="SPY",
        rows=[
            (SPY_Q3, "2026-11-25", "2026-09-30", "NPORT-P"),
            (SPY_Q2, "2026-08-28", "2026-06-30", "NPORT-P"),
        ],
    ),
    f"https://data.sec.gov/submissions/CIK{TWO_FUND_TRUST_CIK:010}.json": trust_submissions(
        TWO_FUND_TRUST_CIK,
        "EXAMPLE TWO FUND TRUST",
        ticker=None,
        rows=[
            ("0001234600-26-000003", "2026-11-28", "2026-09-30", "NPORT-P/A"),
            ("0001234600-26-000002", "2026-11-25", "2026-09-30", "NPORT-P"),
            ("0001234600-26-000001", "2026-11-25", "2026-09-30", "NPORT-P"),
        ],
    ),
}
