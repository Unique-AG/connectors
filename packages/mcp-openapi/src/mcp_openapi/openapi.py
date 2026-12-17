import re
from collections.abc import Callable, Hashable
from typing import cast, override

import yaml
from fastmcp.server.providers.openapi import (
    MCPType,
    OpenAPIResource,
    OpenAPIResourceTemplate,
    OpenAPITool,
    RouteMapFn,
)
from fastmcp.utilities.openapi import HTTPRoute
from mcp_types import ToolAnnotations

# A query list in one of these styles that does not explode goes as one value, joined by its
# delimiter: `status=OPEN|CLOSED`.
DELIMITERS: dict[str, str] = {"pipeDelimited": "|", "spaceDelimited": " "}


TOOL_HINTS = ToolAnnotations(read_only_hint=True, open_world_hint=True)


def mcp_name(operation_id: str, *, remove_prefix: str = "") -> str:
    """camelCase or kebab-case operationId as snake_case, without `remove_prefix` at the start."""
    words = re.sub(r"[^A-Za-z0-9]+", "_", operation_id).strip("_")
    snake = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", words).lower()
    return snake.removeprefix(remove_prefix)


def load_spec(text: str) -> dict[str, object]:
    """An OpenAPI spec from its YAML or JSON text, with each mapping key the string written.

    `yaml.safe_load` reads an unquoted key such as a `200:` status code, a `01:` discriminator
    mapping or a `no:` property as an int or a bool, which OpenAPI does not allow, so the codegen
    and FastMCP reject the spec it returns. ValueError when the text is not YAML, is empty, is not
    a mapping, or has a mapping key that is not text or that the mapping gives twice, merge keys
    included.
    """
    try:
        spec = cast(object, yaml.load(text, Loader=_SpecLoader))
    except yaml.YAMLError as exc:
        raise ValueError(f"the spec is not valid YAML or JSON: {exc}") from exc
    if spec is None:
        raise ValueError("the spec is empty")
    if not isinstance(spec, dict):
        kind = "plain text" if isinstance(spec, str) else type(spec).__name__
        raise ValueError(f"the spec is not a mapping but {kind}: {text[:40]!r}")
    return cast(dict[str, object], spec)


class _SpecLoader(yaml.SafeLoader):
    @override
    def compose_mapping_node(self, anchor: dict[object, yaml.Node]) -> yaml.MappingNode:
        # Checked as composed: constructing a mapping that merges an anchor rewrites its node.
        node = super().compose_mapping_node(anchor)
        written: set[str] = set()
        merged = False
        for key_node, _ in cast(list[tuple[yaml.Node, yaml.Node]], node.value):
            if key_node.tag == "tag:yaml.org,2002:merge":
                # PyYAML keeps the last of two merge keys and drops the first without a word.
                if merged:
                    raise ValueError(f"the merge key '<<' repeats\n{key_node.start_mark}")
                merged = True
                continue
            if not isinstance(key_node, yaml.ScalarNode):
                raise ValueError(f"a mapping key is not text\n{key_node.start_mark}")
            key = cast(str, key_node.value)
            if key in written:
                raise ValueError(f"the key {key!r} repeats\n{key_node.start_mark}")
            written.add(key)
        return node

    @override
    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[Hashable, object]:
        # Puts the pairs `<<` merges in first, so the mapping's own keys override them.
        self.flatten_mapping(node)
        # PyYAML's stub leaves construct_object untyped.
        construct = cast(Callable[[yaml.Node, bool], object], self.construct_object)
        return {
            cast(str, key_node.value): construct(value_node, deep)
            for key_node, value_node in cast(list[tuple[yaml.Node, yaml.Node]], node.value)
        }


def route_map(exposed: dict[str, MCPType]) -> RouteMapFn:
    """A `route_map_fn` that exposes the listed operationIds as given and hides the rest."""

    def route_map_fn(route: HTTPRoute, _default: MCPType) -> MCPType:
        return exposed.get(route.operation_id or "", MCPType.EXCLUDE)

    return route_map_fn


def set_tool_hints(
    route: HTTPRoute, component: OpenAPITool | OpenAPIResource | OpenAPIResourceTemplate
) -> None:
    """Sets all four hints on a generated tool from its HTTP method: read-only for a GET,
    destructive for anything else, idempotent for the methods HTTP defines as such, and open-world.

    A write tool served from a spec keeps the protocol's own defaults, the cautious ones. Override
    them in an `mcp_component_fn` of your own for an operation they misdescribe, such as a POST
    that only posts a query.
    """
    if isinstance(component, OpenAPITool):
        method = route.method.upper()
        component.annotations = ToolAnnotations(
            read_only_hint=method == "GET",
            destructive_hint=method != "GET",
            idempotent_hint=method in {"GET", "HEAD", "PUT", "DELETE"},
            open_world_hint=True,
        )
