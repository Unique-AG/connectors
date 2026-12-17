from typing import cast

import httpx2
import pytest
from fastmcp import FastMCP
from fastmcp.server.providers.openapi import (
    MCPType,
    OpenAPIProvider,
    OpenAPIResource,
    OpenAPIResourceTemplate,
    OpenAPITool,
    RouteMap,
)
from fastmcp.utilities.openapi import HTTPRoute
from mcp_types import ToolAnnotations

from mcp_architecture.write_tools import write_tool_findings

SPEC: dict[str, object] = {
    "openapi": "3.0.3",
    "info": {"title": "Orders", "version": "1"},
    "paths": {
        "/orders": {
            "post": {
                "operationId": "create_order",
                "summary": "Create an order.",
                "responses": {"200": {"description": "The order."}},
            }
        }
    },
}


def hints(*, read_only: bool) -> ToolAnnotations:
    return ToolAnnotations(
        read_only_hint=read_only,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    )


def read_tool(server: FastMCP, name: str = "get_product") -> None:
    @server.tool(name=name, annotations=hints(read_only=True))
    def read() -> str:
        """Read."""
        return name


def write_tool(server: FastMCP, name: str = "place_order") -> None:
    @server.tool(name=name, annotations=hints(read_only=False))
    def write() -> str:
        """Write."""
        return name


def pyproject(**config: list[str]) -> dict[str, dict[str, object]]:
    return {"tool": {"mcp-architecture": cast(object, config)}}


async def test_a_server_with_every_hint_and_every_write_tool_listed_passes() -> None:
    server = FastMCP(name="Shop")
    read_tool(server)
    write_tool(server)

    assert await write_tool_findings(server, pyproject(**{"write-tools": ["place_order"]})) == []


async def test_a_server_without_a_write_tool_needs_no_table() -> None:
    server = FastMCP(name="Shop")
    read_tool(server)

    assert await write_tool_findings(server, {}) == []


async def test_a_tool_with_a_hint_left_to_the_default_is_a_finding() -> None:
    server = FastMCP(name="Shop")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True))
    def get_product() -> str:
        """Read."""
        return "x"

    @server.tool
    def get_stock() -> str:
        """Read."""
        return "x"

    [finding, *rest] = await write_tool_findings(
        server, pyproject(**{"write-tools": ["get_stock"]})
    )

    assert "get_product (destructiveHint, openWorldHint)" in finding
    assert "get_stock (readOnlyHint, destructiveHint, idempotentHint, openWorldHint)" in finding
    assert rest == []


async def test_a_write_tool_missing_from_the_list_is_a_finding() -> None:
    server = FastMCP(name="Shop")
    write_tool(server)

    [finding] = await write_tool_findings(server, pyproject())

    assert finding.endswith("['place_order']")
    assert "write-tools" in finding


async def test_a_listed_name_that_is_not_a_write_tool_is_a_finding() -> None:
    server = FastMCP(name="Shop")
    read_tool(server)

    [finding] = await write_tool_findings(
        server, pyproject(**{"write-tools": ["get_product", "gone"]})
    )

    assert finding.endswith("['get_product', 'gone']")


async def test_a_tool_that_sets_no_annotation_counts_as_a_write_tool() -> None:
    server = FastMCP(name="Shop")

    @server.tool
    def place_order() -> str:
        """Write."""
        return "x"

    findings = await write_tool_findings(server, pyproject(**{"write-tools": ["place_order"]}))

    assert len(findings) == 1
    assert "place_order (readOnlyHint," in findings[0]


async def test_a_tool_served_from_a_spec_is_checked_as_the_client_lists_it() -> None:
    server = FastMCP(name="Shop")
    server.add_provider(
        OpenAPIProvider(SPEC, httpx2.AsyncClient(), route_maps=[RouteMap(mcp_type=MCPType.TOOL)])
    )

    [unset, unlisted] = await write_tool_findings(server, pyproject())

    assert "create_order (readOnlyHint, destructiveHint, idempotentHint, openWorldHint)" in unset
    assert unlisted.endswith("['create_order']")


async def test_a_spec_tool_is_fixed_in_the_provider_hook() -> None:
    def hint(
        _route: HTTPRoute, component: OpenAPITool | OpenAPIResource | OpenAPIResourceTemplate
    ) -> None:
        if isinstance(component, OpenAPITool):
            component.annotations = hints(read_only=False)

    server = FastMCP(name="Shop")
    server.add_provider(
        OpenAPIProvider(
            SPEC,
            httpx2.AsyncClient(),
            route_maps=[RouteMap(mcp_type=MCPType.TOOL)],
            mcp_component_fn=hint,
        )
    )

    assert await write_tool_findings(server, pyproject(**{"write-tools": ["create_order"]})) == []


async def test_a_tool_in_unset_hints_is_allowed_until_it_sets_every_hint() -> None:
    server = FastMCP(name="Shop")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def get_product() -> str:
        """Read."""
        return "x"

    read_tool(server, "get_stock")
    allowed = pyproject(**{"unset-hints": ["get_product", "get_stock"]})

    [finding] = await write_tool_findings(server, allowed)

    assert finding.endswith("['get_stock']")
    assert "Remove these from `unset-hints`" in finding


@pytest.mark.parametrize("config", [{}, {"write-tools": []}])
async def test_an_empty_server_passes(config: dict[str, list[str]]) -> None:
    assert await write_tool_findings(FastMCP(name="Shop"), pyproject(**config)) == []
