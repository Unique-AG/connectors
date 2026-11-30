"""EDGAR full-text search and name lookup, as the SEC answers them, over a fixed list of
documents. Pages hold 100 documents, as the SEC's do.
"""

import json

import httpx2

SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"


def search_hit(
    number: int,
    *,
    file: str = "main.htm",
    form: str = "10-K",
    file_type: str | None = None,
    **source: object,
) -> dict[str, object]:
    """A document of a fictional filer's filing; `number` keeps each accession apart, and
    `source` replaces fields of its `_source`.
    """
    accession = f"0001234567-26-{number:06}"
    return {
        "_index": "edgar_file",
        "_id": f"{accession}:{file}",
        "_score": 10.0 - number / 1000,
        "_source": {
            "ciks": ["0001234567"],
            "display_names": ["Example Widgets Inc.  (EXWG)  (CIK 0001234567)"],
            "form": form,
            "root_forms": [form.removesuffix("/A")],
            "file_type": file_type or form,
            "file_description": None,
            "file_date": "2026-03-02",
            "period_ending": "2025-12-31",
            "items": [],
            "adsh": accession,
        }
        | source,
    }


APPLE_HITS: list[dict[str, object]] = [
    {
        "_id": "0000320193-26-000026:aapl-20260926.htm",
        "_source": {
            "ciks": ["0000320193"],
            "display_names": ["Apple Inc.  (AAPL)  (CIK 0000320193)"],
            "form": "10-K",
            "file_type": "10-K",
            "file_description": "10-K",
            "file_date": "2026-11-03",
            "period_ending": "2026-09-26",
            "items": [],
        },
    },
    {
        "_id": "0000320193-26-000024:a8-kex991q4202609262026.htm",
        "_source": {
            "ciks": ["0000320193"],
            "display_names": ["Apple Inc.  (AAPL)  (CIK 0000320193)"],
            "form": "8-K",
            "file_type": "EX-99.1",
            "file_description": "EX-99.1",
            "file_date": "2026-11-02",
            "period_ending": "2026-11-02",
            "items": ["2.02", "9.01"],
        },
    },
]

ENTITIES: dict[str, list[dict[str, object]]] = {
    "bridgewater associates": [
        {"_id": "1350694", "_source": {"entity": "Bridgewater Associates, LP"}},
        {"_id": "1856996", "_source": {"entity": "Bridgewater Associates Holdings, LLC"}},
    ],
    "bridgewater": [
        {
            "_id": "1341317",
            "_source": {
                "entity": "Bridgewater Bancshares Inc (BWB, BWBBP)",
                "tickers": "BWB, BWBBP",
            },
        },
        {"_id": "1013052", "_source": {"entity": "BRIDGEWATER B A JR"}},
    ],
}
ENTITY_TOTALS = {"bridgewater": 83}


class FakeSearch:
    """Full-text search over `hits`, whatever the query, and the name lookup over `entities`.
    `failure` replaces every search answer, `lookup_failure` every name lookup answer.
    """

    def __init__(self) -> None:
        self.hits: list[dict[str, object]] = APPLE_HITS
        self.total_is_exact: bool = True
        self.failure: httpx2.Response | None = None
        self.lookup_failure: httpx2.Response | None = None
        self.entities: dict[str, list[dict[str, object]]] = dict(ENTITIES)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        parameters: dict[str, str] = dict(request.url.params)
        if "keysTyped" in parameters:
            if self.lookup_failure is not None:
                return self.lookup_failure
            name = parameters["keysTyped"].lower()
            hits = self.entities.get(name, [])
            total = ENTITY_TOTALS.get(name, len(hits))
            return _json({"hits": {"total": {"value": total, "relation": "eq"}, "hits": hits}})
        if self.failure is not None:
            return self.failure
        start = int(parameters.get("from", "0"))
        total = (
            {"value": len(self.hits), "relation": "eq"}
            if self.total_is_exact
            else {"value": 10_000, "relation": "gte"}
        )
        page = self.hits[start : start + 100]
        return _json({"hits": {"total": total, "hits": page}, "query": {"from": start}})


def _json(body: object) -> httpx2.Response:
    return httpx2.Response(
        200, content=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
