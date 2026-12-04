import logging

import httpx
import pytest
import respx

from backstop_mcp.backstop_client import (
    BackstopApiError,
    BackstopClient,
    BackstopResponseSchemaError,
)
from backstop_mcp.dependencies import get_elicitation
from backstop_mcp.features.accounts import (
    resolve_product,
    resolve_product_family,
)
from backstop_mcp.features.resolution import Ambiguous, NotFound, Resolved
from tests.features.party_resolver.helpers import ctx_decline, ctx_never_elicit, ctx_pick
from tests.helpers import BASE_URL, collection, resource

_PRODUCTS_URL = f"{BASE_URL}/products"
_PRODUCT_URL = f"{BASE_URL}/products/1292283"
_NEXT_PAGE = f"{BASE_URL}/products?page[offset]=200"


def _product(
    product_id: str,
    *,
    name: str | None = None,
    short_name: str | None = None,
) -> dict[str, object]:
    if short_name is None:
        return resource(product_id, "products", name=name)
    return resource(
        product_id,
        "products",
        name=name,
        configuration={"productShortName": short_name},
    )


def _document(product: dict[str, object]) -> httpx.Response:
    return httpx.Response(200, json={"data": product})


def _not_found(product_id: str) -> httpx.Response:
    return httpx.Response(
        404,
        json={
            "errors": [
                {
                    "code": "ResourceNotFoundException",
                    "title": f"Resource products not found by id {product_id}",
                }
            ]
        },
    )


def _index(*products: dict[str, object], next_url: str | None = None) -> httpx.Response:
    payload: dict[str, object] = collection(*products)
    if next_url is not None:
        payload["links"] = {"next": next_url}
    return httpx.Response(200, json=payload)


def _sample_index(*, next_url: str | None = None) -> httpx.Response:
    return _index(
        _product(
            "1292283",
            name="Northwind Global Unconstrained Portfolio",
            short_name="NGUP",
        ),
        _product("100", name="Blue Capital I", short_name="BLUC"),
        _product("101", name="Blue Capital II", short_name="BLUC"),
        next_url=next_url,
    )


class TestTheRequest:
    @pytest.mark.asyncio
    @respx.mock
    async def test_fetches_products_with_sparse_fieldset_and_page_limit_200(
        self, client: BackstopClient
    ) -> None:
        route = respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="NGUP"
        )

        assert isinstance(result, Resolved)
        params = route.calls.last.request.url.params
        assert params["fields"] == "name,configuration"
        assert params["page[limit]"] == "200"
        assert "filter[name][like]" not in params
        assert route.call_count == 1

    @pytest.mark.asyncio
    @respx.mock
    async def test_does_not_call_quick_search(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())
        quick = respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(200, json=collection())
        )

        await resolve_product(ctx_never_elicit(), get_elicitation(), client, product="NGUP")

        assert quick.call_count == 0

    @pytest.mark.asyncio
    @respx.mock
    async def test_walks_links_next_to_the_end_of_the_catalog(self, client: BackstopClient) -> None:
        route = respx.get(_PRODUCTS_URL).mock(
            side_effect=[
                _index(
                    _product("100", name="Blue Capital I", short_name="BLUC"), next_url=_NEXT_PAGE
                ),
                _index(_product("999", name="Page Two Fund", short_name="P2F")),
            ]
        )

        result = await resolve_product(ctx_never_elicit(), get_elicitation(), client, product="P2F")

        assert route.call_count == 2
        assert isinstance(result, Resolved)
        assert result.value.id == "999"

    @pytest.mark.asyncio
    @respx.mock
    async def test_a_trusted_id_does_not_read_the_catalog_at_all(
        self, client: BackstopClient
    ) -> None:
        """Catalog size cannot defeat an echoed id, because the catalog is never consulted."""
        catalog = respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())
        route = respx.get(_PRODUCT_URL).mock(
            return_value=_document(
                _product(
                    "1292283",
                    name="Northwind Global Unconstrained Portfolio",
                    short_name="NGUP",
                )
            )
        )

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product_id="1292283"
        )

        assert isinstance(result, Resolved)
        assert catalog.call_count == 0
        assert route.call_count == 1
        assert route.calls.last.request.url.params["fields"] == "name,configuration"

    @pytest.mark.asyncio
    @respx.mock
    async def test_a_small_catalog_does_not_warn(
        self, client: BackstopClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        with caplog.at_level(logging.WARNING):
            await resolve_product(ctx_never_elicit(), get_elicitation(), client, product="NGUP")

        assert caplog.records == []

    @pytest.mark.asyncio
    @respx.mock
    async def test_warns_when_the_catalog_is_large_enough_to_want_caching(
        self, client: BackstopClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        oversized = _index(
            # 401 exceeds the internal large-catalog warning threshold (400).
            *(
                _product(str(index), name=f"Fund {index}", short_name=f"F{index}")
                for index in range(401)
            )
        )
        respx.get(_PRODUCTS_URL).mock(return_value=oversized)

        with caplog.at_level(logging.WARNING):
            await resolve_product(ctx_never_elicit(), get_elicitation(), client, product="F1")

        assert [record.message for record in caplog.records] == ["Product catalog is large"]

    @pytest.mark.asyncio
    @respx.mock
    async def test_a_name_search_is_one_unfiltered_catalog_read(
        self, client: BackstopClient
    ) -> None:
        route = respx.get(_PRODUCTS_URL).mock(
            return_value=_index(
                _product("1653647", name="Northwind Dispersion Fund", short_name="NDSP")
            )
        )

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="Dispersion"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1653647"
        assert route.call_count == 1
        assert "filter[name][like]" not in route.calls.last.request.url.params


class TestResolveSearch:
    @pytest.mark.asyncio
    @respx.mock
    async def test_search_by_short_name_resolves(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="NGUP"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1292283"
        assert result.value.name == "Northwind Global Unconstrained Portfolio"
        assert result.value.short_name == "NGUP"

    @pytest.mark.asyncio
    @respx.mock
    async def test_search_by_id_resolves(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="1292283"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1292283"

    @pytest.mark.asyncio
    @respx.mock
    async def test_no_match_is_not_found(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="Unknown Fund"
        )

        assert isinstance(result, NotFound)
        assert result.query == "Unknown Fund"
        assert result.scope == "products"

    @pytest.mark.asyncio
    @respx.mock
    async def test_search_by_name_substring_resolves(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())
        quick = respx.get(f"{BASE_URL}/quick-search").mock(
            return_value=httpx.Response(200, json=collection())
        )

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="Unconstrained"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1292283"
        assert result.value.short_name == "NGUP"
        assert quick.call_count == 0

    @pytest.mark.asyncio
    @respx.mock
    async def test_blank_product_is_not_found(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(ctx_never_elicit(), get_elicitation(), client, product="")

        assert isinstance(result, NotFound)
        assert result.query == ""
        assert result.scope == "products"

    @pytest.mark.asyncio
    @respx.mock
    async def test_whitespace_only_product_is_not_found(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(ctx_never_elicit(), get_elicitation(), client, product="   ")

        assert isinstance(result, NotFound)
        assert result.query == ""
        assert result.scope == "products"


class TestResolveProductId:
    @pytest.mark.asyncio
    @respx.mock
    async def test_product_id_is_fetched_by_id_and_hydrates_the_name(
        self, client: BackstopClient
    ) -> None:
        respx.get(_PRODUCT_URL).mock(
            return_value=_document(
                _product(
                    "1292283",
                    name="Northwind Global Unconstrained Portfolio",
                    short_name="NGUP",
                )
            )
        )

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product_id="1292283"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1292283"
        assert result.value.name == "Northwind Global Unconstrained Portfolio"
        assert result.value.short_name == "NGUP"

    @pytest.mark.asyncio
    @respx.mock
    async def test_a_blank_product_id_is_not_found_without_a_request(
        self, client: BackstopClient
    ) -> None:
        route = respx.get(url__startswith=_PRODUCTS_URL).mock(return_value=_sample_index())

        outcome = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product_id="   "
        )

        assert isinstance(outcome, NotFound)
        assert route.call_count == 0

    @pytest.mark.asyncio
    @respx.mock
    async def test_a_404_is_not_found(self, client: BackstopClient) -> None:
        respx.get(f"{BASE_URL}/products/999").mock(return_value=_not_found("999"))

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product_id="999"
        )

        assert isinstance(result, NotFound)
        assert result.query == "999"
        assert result.scope == "products"

    @pytest.mark.asyncio
    @respx.mock
    async def test_a_non_404_error_stays_an_error(self, client: BackstopClient) -> None:
        """A 403 must not be reported to the model as "no such product"."""
        respx.get(_PRODUCT_URL).mock(
            return_value=httpx.Response(403, json={"errors": [{"title": "Forbidden"}]})
        )

        with pytest.raises(BackstopApiError) as exc_info:
            await resolve_product(
                ctx_never_elicit(), get_elicitation(), client, product_id="1292283"
            )

        assert exc_info.value.status_code == 403

    @pytest.mark.asyncio
    @respx.mock
    async def test_a_null_data_document_is_a_schema_error(self, client: BackstopClient) -> None:
        """`/products/{id}` 404s for a missing record; `200 {"data": null}` is not that shape."""
        respx.get(_PRODUCT_URL).mock(return_value=httpx.Response(200, json={"data": None}))

        with pytest.raises(BackstopResponseSchemaError):
            await resolve_product(
                ctx_never_elicit(), get_elicitation(), client, product_id="1292283"
            )


class TestElicit:
    @pytest.mark.asyncio
    @respx.mock
    async def test_elicit_accept_resolves_selected_candidate(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(
            ctx_pick("Blue Capital II (BLUC)"),
            get_elicitation(),
            client,
            product="BLUC",
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "101"
        assert result.value.name == "Blue Capital II"
        assert result.value.short_name == "BLUC"

    @pytest.mark.asyncio
    @respx.mock
    async def test_elicit_decline_returns_ambiguous(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(ctx_decline(), get_elicitation(), client, product="BLUC")

        assert isinstance(result, Ambiguous)
        assert [candidate.value.id for candidate in result.candidates] == ["100", "101"]
        assert result.query == "BLUC"
        assert result.scope == "products"


class TestInvalidArgs:
    @pytest.mark.asyncio
    async def test_rejects_both_product_id_and_product(self, client: BackstopClient) -> None:
        with pytest.raises(AssertionError, match="Exactly one of product_id or product"):
            await resolve_product(
                ctx_never_elicit(),
                get_elicitation(),
                client,
                product_id="1292283",
                product="NGUP",
            )

    @pytest.mark.asyncio
    async def test_rejects_neither_product_id_nor_product(self, client: BackstopClient) -> None:
        with pytest.raises(AssertionError, match="Exactly one of product_id or product"):
            await resolve_product(ctx_never_elicit(), get_elicitation(), client)


def _match_catalog() -> httpx.Response:
    """Wire page covering the match cases that a `/products` document can actually produce."""
    return _index(
        _product(
            "1292283",
            name="Northwind Global Unconstrained Portfolio",
            short_name="NGUP",
        ),
        _product("100", name="Blue Capital I", short_name="BLUC"),
        _product("101", name="Blue Capital II", short_name="BLUC"),
        _product("200", name="Alpha Growth Fund", short_name="AGRW"),
        _product("201", name="Alpha Value Fund", short_name="AVAL"),
        _product("600", name="No Short Name Fund"),
        _product("700", short_name="NONM"),
        _product("AbC", name="Other", short_name="OTHR"),
        _product("NGUP", name="Something Else", short_name="OTHER"),
        _product("801", name="Quiet Growth Vehicle"),
        _product("802", name="Quiet Value Vehicle"),
    )


class TestExactId:
    @pytest.mark.asyncio
    @respx.mock
    async def test_exact_id_resolves(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_match_catalog())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="1292283"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1292283"
        assert result.value.short_name == "NGUP"

    @pytest.mark.asyncio
    @respx.mock
    async def test_id_match_is_case_sensitive(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_match_catalog())

        result = await resolve_product(ctx_never_elicit(), get_elicitation(), client, product="abc")

        assert isinstance(result, NotFound)

    @pytest.mark.asyncio
    @respx.mock
    async def test_id_is_matched_before_short_name(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_match_catalog())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="NGUP"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "NGUP"
        assert result.value.name == "Something Else"


class TestExactShortName:
    @pytest.mark.asyncio
    @respx.mock
    async def test_short_name_match_is_case_insensitive(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="ngup"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1292283"

    @pytest.mark.asyncio
    @respx.mock
    async def test_nameless_product_resolves_by_short_name(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_match_catalog())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="NONM"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "700"
        assert result.value.name is None
        assert result.value.short_name == "NONM"


class TestShortNameInsideAnotherName:
    """`ARB` is one vehicle's short name and a substring of another vehicle's name only."""

    @staticmethod
    def _catalog() -> httpx.Response:
        return _index(
            _product("300", name="Convert Arb Fund", short_name="CVAF"),
            _product("301", name="Merger Opportunities Partners", short_name="ARB"),
        )

    @pytest.mark.asyncio
    @respx.mock
    async def test_resolve_product_picks_the_short_name(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=self._catalog())

        result = await resolve_product(ctx_never_elicit(), get_elicitation(), client, product="arb")

        assert isinstance(result, Resolved)
        assert result.value.id == "301"

    @pytest.mark.asyncio
    @respx.mock
    async def test_resolve_product_family_is_the_short_name_alone(
        self, client: BackstopClient
    ) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=self._catalog())

        result = await resolve_product_family(
            ctx_never_elicit(), get_elicitation(), client, product="ARB"
        )

        assert isinstance(result, tuple)
        assert [product.id for product in result] == ["301"]


class TestExactName:
    @pytest.mark.asyncio
    @respx.mock
    async def test_exact_name_resolves(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_match_catalog())

        result = await resolve_product(
            ctx_never_elicit(),
            get_elicitation(),
            client,
            product="Northwind Global Unconstrained Portfolio",
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1292283"

    @pytest.mark.asyncio
    @respx.mock
    async def test_name_match_is_case_insensitive(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_match_catalog())

        result = await resolve_product(
            ctx_never_elicit(),
            get_elicitation(),
            client,
            product="northwind global unconstrained portfolio",
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1292283"

    @pytest.mark.asyncio
    @respx.mock
    async def test_exact_name_is_matched_before_substring(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_match_catalog())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="Blue Capital I"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "100"


class TestSubstringName:
    @pytest.mark.asyncio
    @respx.mock
    async def test_shared_substring_is_ambiguous(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_match_catalog())

        result = await resolve_product(ctx_decline(), get_elicitation(), client, product="Alpha")

        assert isinstance(result, Ambiguous)
        assert [candidate.value.id for candidate in result.candidates] == ["200", "201"]

    @pytest.mark.asyncio
    @respx.mock
    async def test_substring_is_case_insensitive(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(
            ctx_never_elicit(), get_elicitation(), client, product="unconstrained"
        )

        assert isinstance(result, Resolved)
        assert result.value.id == "1292283"


class TestProductLabel:
    @pytest.mark.asyncio
    @respx.mock
    async def test_ambiguous_candidates_include_short_name_when_present(
        self, client: BackstopClient
    ) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())

        result = await resolve_product(ctx_decline(), get_elicitation(), client, product="BLUC")

        assert isinstance(result, Ambiguous)
        assert [candidate.key for candidate in result.candidates] == ["100", "101"]
        assert [candidate.label for candidate in result.candidates] == [
            "Blue Capital I (BLUC)",
            "Blue Capital II (BLUC)",
        ]

    @pytest.mark.asyncio
    @respx.mock
    async def test_ambiguous_candidates_use_name_alone_when_there_is_no_short_name(
        self, client: BackstopClient
    ) -> None:
        respx.get(_PRODUCTS_URL).mock(return_value=_match_catalog())

        result = await resolve_product(ctx_decline(), get_elicitation(), client, product="Quiet")

        assert isinstance(result, Ambiguous)
        assert [candidate.label for candidate in result.candidates] == [
            "Quiet Growth Vehicle",
            "Quiet Value Vehicle",
        ]


class TestProductFamily:
    @pytest.mark.asyncio
    @respx.mock
    async def test_substring_returns_every_vehicle_up_to_the_cap(
        self, client: BackstopClient
    ) -> None:
        respx.get(_PRODUCTS_URL).mock(
            return_value=_index(
                _product("1", name="Northwind Dispersion Fund (Onshore)", short_name="NWON"),
                _product("2", name="Northwind Dispersion Fund (Offshore)", short_name="NWOF"),
                _product("3", name="Northwind Global", short_name="NGUP"),
            )
        )

        result = await resolve_product_family(
            ctx_never_elicit(), get_elicitation(), client, product="Dispersion"
        )

        assert isinstance(result, tuple)
        assert [product.short_name for product in result] == ["NWON", "NWOF"]

    @pytest.mark.asyncio
    @respx.mock
    async def test_duplicate_short_name_stays_ambiguous(self, client: BackstopClient) -> None:
        respx.get(_PRODUCTS_URL).mock(
            return_value=_index(
                _product("1", name="Blue Capital I", short_name="BLUC"),
                _product("2", name="Blue Capital II", short_name="BLUC"),
            )
        )

        result = await resolve_product_family(
            ctx_decline(), get_elicitation(), client, product="BLUC"
        )

        assert isinstance(result, Ambiguous)
        assert [candidate.key for candidate in result.candidates] == ["1", "2"]

    @pytest.mark.asyncio
    @respx.mock
    async def test_more_substring_hits_than_the_cap_stays_ambiguous(
        self, client: BackstopClient
    ) -> None:
        respx.get(_PRODUCTS_URL).mock(
            return_value=_index(
                *(
                    _product(str(index), name=f"Northwind Vehicle {index}", short_name=f"C{index}")
                    for index in range(7)
                )
            )
        )

        result = await resolve_product_family(
            ctx_decline(), get_elicitation(), client, product="Northwind"
        )

        assert isinstance(result, Ambiguous)
        assert len(result.candidates) == 7


class TestResolveProductFamily:
    @pytest.mark.asyncio
    @respx.mock
    async def test_a_numeric_id_is_one_by_id_request(self, client: BackstopClient) -> None:
        catalog = respx.get(_PRODUCTS_URL).mock(return_value=_sample_index())
        by_id = respx.get(_PRODUCT_URL).mock(
            return_value=_document(_product("1292283", name="Northwind", short_name="NGUP"))
        )

        result = await resolve_product_family(
            ctx_never_elicit(), get_elicitation(), client, product=" 1292283 "
        )

        assert isinstance(result, tuple)
        assert [product.id for product in result] == ["1292283"]
        assert by_id.call_count == 1
        assert catalog.call_count == 0

    @pytest.mark.asyncio
    @respx.mock
    async def test_a_missing_numeric_id_falls_back_to_the_catalog(
        self, client: BackstopClient
    ) -> None:
        respx.get(f"{_PRODUCTS_URL}/2026").mock(return_value=_not_found("2026"))
        catalog = respx.get(_PRODUCTS_URL).mock(
            return_value=_index(_product("7", name="Vintage 2026 Fund", short_name="V26"))
        )

        result = await resolve_product_family(
            ctx_never_elicit(), get_elicitation(), client, product="2026"
        )

        assert isinstance(result, tuple)
        assert [product.id for product in result] == ["7"]
        assert catalog.call_count == 1
